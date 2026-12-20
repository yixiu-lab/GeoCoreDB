import os
import random
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from geocoredb.database import GeoCoreDB as LegacyDB
from geocoredb.storage.buffer_pool import ClockBufferPool, LRUBufferPool
from geocoredb.storage.catalog import SystemCatalog
from geocoredb.storage.kernel import GeoCoreDB
from geocoredb.storage.pager import SlottedPagePager
from geocoredb.storage.experiments import compare_buffers, compare_spatial


class StorageExtensions(unittest.TestCase):
    def test_pin_dirty_eviction_and_reopen(self):
        for cls in (LRUBufferPool, ClockBufferPool):
            with tempfile.TemporaryDirectory() as tmp:
                path = str(Path(tmp) / "buffer.gcdb")
                pager = SlottedPagePager(path)
                pool = cls(pager, 4)
                ids = []
                for _ in range(4):
                    page = pool.new_page()
                    page.insert_record(b"persist me")
                    pool.unpin_page(page.page_id, True, page)
                    ids.append(page.page_id)
                for pid in ids:
                    pool.fetch_page(pid)
                before = pager.page_count
                with self.assertRaises(RuntimeError):
                    pool.new_page()
                self.assertEqual(before, pager.page_count)
                with self.assertRaises(RuntimeError):
                    pool.invalidate_all()
                pool.unpin_page(ids[0])
                page = pool.new_page()
                pool.unpin_page(page.page_id)
                self.assertEqual(pool.dirty_evictions, 1)
                for pid in ids[1:]:
                    pool.unpin_page(pid)
                pool.flush_all()
                pager.close()
                pager = SlottedPagePager(path)
                pool = cls(pager, 4)
                for pid in ids:
                    self.assertEqual(pool.fetch_page(pid).read_record(0), b"persist me")
                    pool.unpin_page(pid)
                pager.close()

    def make_db(self, path):
        db = GeoCoreDB(path)
        db.execute("CREATE TABLE A_TEST (ID NUMBER PRIMARY KEY, VAL NUMBER, GEOM SDO_GEOMETRY)")
        db.execute("CREATE INDEX A_TEST_VAL ON A_TEST(VAL)")
        db.execute("CREATE INDEX A_TEST_GEO ON A_TEST(GEOM) INDEXTYPE IS MDSYS.SPATIAL_INDEX")
        for i in range(75):
            db.execute(
                f"INSERT INTO A_TEST VALUES ({i}, {i * 2}, SDO_GEOMETRY(2001,3857,SDO_POINT_TYPE({i},{i},NULL),NULL,NULL))"
            )
        return db

    def test_clean_restart_no_table_scan_and_crud(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "indexes.gcdb")
            db = self.make_db(path)
            db.close()
            with patch.object(
                SystemCatalog,
                "scan_table_with_rids",
                side_effect=AssertionError("startup scanned rows"),
            ):
                db = GeoCoreDB(path)
            self.assertEqual(db.startup["mode"], "restored")
            self.assertEqual(
                db.btree_indexes["A_TEST_VAL"].search_eq(10),
                [(db.catalog.tables["A_TEST"].page_ids[0], 5)],
            )
            db.update_row_by_pk("A_TEST", {"ID": 5}, {"VAL": 999})
            db.delete_row_by_pk("A_TEST", {"ID": 6})
            db.insert_row("A_TEST", {"ID": 900, "VAL": 1800})
            self.assertFalse(db.catalog.index_checkpoint["valid"])
            db.close()
            db = GeoCoreDB(path)
            self.assertEqual(db.startup["mode"], "restored")
            self.assertEqual(db.execute("SELECT ID FROM A_TEST WHERE VAL=999")["rows"], [{"ID": 5}])
            self.assertEqual(db.rtree_indexes["A_TEST_GEO"].size, 74)
            db.close()

    def test_unclean_and_legacy_writes_invalidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "crash.gcdb")
            db = self.make_db(path)
            db.close()
            db = GeoCoreDB(path)
            db.update_row_by_pk("A_TEST", {"ID": 5}, {"VAL": 123})
            db.buffer_pool.flush_all()
            db.pager._file.close()  # simulate unclean stop without an index checkpoint
            db = GeoCoreDB(path)
            self.assertEqual(db.startup["mode"], "rebuilt")
            self.assertEqual(len(db.btree_indexes["A_TEST_VAL"].search_eq(123)), 1)
            db.close()
            legacy = LegacyDB(path)
            legacy.update_row_by_pk("A_TEST", {"ID": 5}, {"VAL": 777})
            legacy.close()
            db = GeoCoreDB(path)
            self.assertEqual(db.startup["mode"], "rebuilt")
            self.assertEqual(len(db.btree_indexes["A_TEST_VAL"].search_eq(777)), 1)
            db.close()

    def test_corrupt_checkpoint_rebuilds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "corrupt.gcdb")
            db = self.make_db(path)
            manifest = db.checkpoint_indexes()
            pid = manifest["pages"][0]
            db.pager.close()
            with open(path, "r+b") as file:
                file.seek(pid * 4096 + 100)
                old = file.read(1)
                file.seek(-1, 1)
                file.write(bytes([old[0] ^ 1]))
            db = GeoCoreDB(path)
            self.assertEqual(db.startup["mode"], "rebuilt")
            self.assertEqual(db.btree_indexes["A_TEST_VAL"].size, 75)
            db.close()

    def test_experiments_are_reproducible(self):
        first, second = compare_buffers(8), compare_buffers(8)
        self.assertEqual(
            [(v["cache_hits"], v["disk_reads"]) for v in first["results"]],
            [(v["cache_hits"], v["disk_reads"]) for v in second["results"]],
        )
        self.assertEqual(len(compare_spatial(count=100)["results"]), 3)

    def test_multi_page_snapshot_and_untrusted_page_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "pages.gcdb")
            db = self.make_db(path)
            payload = {"sample": random.Random(98).randbytes(18000).hex()}
            manifest = db.index_store.save(payload)
            self.assertGreater(manifest["used_pages"], 1)
            self.assertEqual(db.index_store.load(), payload)
            # A corrupt checkpoint directory must not overwrite authoritative
            # data pages when the next snapshot is saved.
            table_page = db.catalog.tables["A_TEST"].page_ids[0]
            before = db.pager.read_page(table_page)
            db.catalog.index_checkpoint = {**manifest, "pages": [table_page]}
            db.index_store.save({"new": "safe"})
            self.assertEqual(db.pager.read_page(table_page), before)
            db.close()
