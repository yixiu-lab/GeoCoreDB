"""Versioned index snapshots in CRC-checked dedicated slotted pages (flag 4).

Snapshot pages are cache data: corrupt/incomplete snapshots must be rebuilt,
never mistaken for authoritative table rows. No pickle or executable payloads.
"""

from __future__ import annotations

import json
import os
import struct
import zlib

from geocoredb.storage.pager import SlottedPage

FLAG_INDEX_PAGE = 4
CHUNK_SIZE = 4000
MAX_SNAPSHOT_BYTES = 128 * 1024 * 1024


class IndexPageStore:
    def __init__(self, catalog):
        self.catalog = catalog
        self.pager = catalog.bp.pager

    def sync(self):
        self.pager._file.flush()
        os.fsync(self.pager._file.fileno())

    def invalidate(self):
        manifest = self.catalog.index_checkpoint
        if manifest and manifest.get("valid"):
            self.catalog.index_checkpoint = {**manifest, "valid": False}
            self.catalog.save()
            # This durable invalidation MUST precede any table mutation.
            self.sync()

    def save(self, snapshot):
        self.invalidate()
        raw = json.dumps(
            snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        if len(raw) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Index snapshot exceeds configured 128 MiB limit")
        packed = zlib.compress(raw)
        chunks = [packed[i : i + CHUNK_SIZE] for i in range(0, len(packed), CHUNK_SIZE)]
        previous = self.catalog.index_checkpoint or {}
        # A malformed manifest is never allowed to redirect a snapshot write
        # into table or catalog pages. Reuse only verified dedicated pages.
        pages = []
        candidates = previous.get("pages", [])
        data_pages = {pid for table in self.catalog.tables.values() for pid in table.page_ids}
        if isinstance(candidates, list):
            for pid in candidates:
                if type(pid) is not int or pid <= 0 or pid in data_pages or pid in pages:
                    continue
                try:
                    page = SlottedPage(pid, bytearray(self.pager.read_page(pid)))
                    if page.page_id == pid and page.flags == FLAG_INDEX_PAGE:
                        pages.append(pid)
                except (IndexError, ValueError, RuntimeError):
                    continue
        while len(pages) < len(chunks):
            pages.append(self.pager.allocate_page(flags=FLAG_INDEX_PAGE))
        for i, chunk in enumerate(chunks):
            page = SlottedPage(pages[i], init_empty=True)
            page.flags = FLAG_INDEX_PAGE
            following = pages[i + 1] if i + 1 < len(chunks) else 0
            assert page.insert_record(struct.pack("<II", following, len(chunk)) + chunk) == 0
            self.pager.write_page(pages[i], bytes(page.data), use_wal=True)
        self.sync()
        self.catalog.index_checkpoint = {
            "version": 1,
            "valid": True,
            "pages": pages,
            "used_pages": len(chunks),
            "compressed_bytes": len(packed),
            "raw_bytes": len(raw),
        }
        self.catalog.save(preserve_index_checkpoint=True)
        self.sync()
        return self.catalog.index_checkpoint

    def load(self):
        m = self.catalog.index_checkpoint
        if not m or not m.get("valid"):
            return None
        if m.get("version") != 1:
            raise ValueError("Unsupported index page format")
        size = m["raw_bytes"]
        if (
            type(size) is not int
            or type(m["used_pages"]) is not int
            or not isinstance(m["pages"], list)
            or not 0 < m["used_pages"] <= len(m["pages"])
        ):
            raise ValueError("Invalid index manifest types")
        pages = m["pages"][: m["used_pages"]]
        if not pages or len(set(pages)) != len(pages) or not 0 < size <= MAX_SNAPSHOT_BYTES:
            raise ValueError("Invalid index manifest")
        packed = bytearray()
        for i, pid in enumerate(pages):
            page = SlottedPage(pid, bytearray(self.pager.read_page(pid)))
            if page.page_id != pid or page.flags != FLAG_INDEX_PAGE:
                raise ValueError("Not a dedicated index page")
            record = page.read_record(0)
            if record is None or len(record) < 8:
                raise ValueError("Truncated index page")
            following, length = struct.unpack_from("<II", record)
            if length != len(record) - 8 or length > CHUNK_SIZE:
                raise ValueError("Invalid index page chunk")
            if following != (pages[i + 1] if i + 1 < len(pages) else 0):
                raise ValueError("Broken index page chain")
            packed.extend(record[8:])
        if len(packed) != m["compressed_bytes"]:
            raise ValueError("Incomplete snapshot")
        decoder = zlib.decompressobj()
        raw = decoder.decompress(bytes(packed), size + 1)
        if len(raw) != size or not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid compressed snapshot")
        return json.loads(raw)
