"""4KB Slotted-Page 槽页存储引擎、FSM 空闲空间映射、WAL 预写日志与 CRC32 校验。"""

from __future__ import annotations

import os
import struct
import zlib
from typing import Dict, List, Optional, Tuple

PAGE_SIZE = 4096
PAGE_HEADER_FMT = (
    "<IHHHHI"  # page_id(4), slot_count(2), free_space_offset(2), free_ptr(2), flags(2), crc32(4)
)
PAGE_HEADER_SIZE = struct.calcsize(PAGE_HEADER_FMT)  # 16 Bytes
SLOT_FMT = "<HH"  # offset(2), length(2)
SLOT_SIZE = struct.calcsize(SLOT_FMT)  # 4 Bytes

FILE_MAGIC = b"GCDB0001"
FILE_HEADER_FMT = "<8sIIIIQ"  # magic(8), page_size(4), page_count(4), catalog_page_id(4), catalog_size(4), wal_lsn(8)
FILE_HEADER_SIZE = struct.calcsize(FILE_HEADER_FMT)  # 32 Bytes

FLAG_DATA_PAGE = 1
FLAG_OVERFLOW_PAGE = 2


class PageCorruptedError(RuntimeError):
    """页面 CRC32 校验失败异常。"""


class SlottedPage:
    """4096B 槽页内存视图，支持顺向槽目录、逆向记录体、页内碎片整理与 CRC32 校验。"""

    def __init__(self, page_id: int, raw: Optional[bytearray] = None, init_empty: bool = False):
        if raw is None:
            self.data = bytearray(PAGE_SIZE)
            init_empty = True
        else:
            if len(raw) != PAGE_SIZE:
                raise ValueError(f"页面长度必须为 {PAGE_SIZE} 字节，实际为 {len(raw)}")
            self.data = bytearray(raw)

        if init_empty:
            self.page_id = page_id
            self.slot_count = 0
            self.free_space_offset = PAGE_HEADER_SIZE
            self.free_ptr = PAGE_SIZE
            self.flags = FLAG_DATA_PAGE
            self.write_header(update_crc=True)
        else:
            pid, sc, fso, fp, flg, stored_crc = struct.unpack_from(PAGE_HEADER_FMT, self.data, 0)
            self.page_id = pid
            self.slot_count = sc
            self.free_space_offset = fso
            self.free_ptr = fp
            self.flags = flg
            if pid != 0:
                calc_crc = self._compute_crc()
                if stored_crc != calc_crc:
                    raise PageCorruptedError(
                        f"Page {pid} CRC32 校验失败: stored={stored_crc:#x}, calc={calc_crc:#x}"
                    )

    def _compute_crc(self) -> int:
        # 计算除 crc32 字段(offset 12..16)外的整页 CRC32
        buf = bytearray(self.data)
        buf[12:16] = b"\x00\x00\x00\x00"
        return zlib.crc32(buf) & 0xFFFFFFFF

    def write_header(self, update_crc: bool = True) -> None:
        """将页头字段写入缓冲区并刷新 CRC32。"""
        struct.pack_into(
            PAGE_HEADER_FMT,
            self.data,
            0,
            self.page_id,
            self.slot_count,
            self.free_space_offset,
            self.free_ptr,
            self.flags,
            0,
        )
        if update_crc:
            crc = self._compute_crc()
            struct.pack_into("<I", self.data, 12, crc)

    def free_space(self) -> int:
        """返回当前连续可用空闲字节数（不含已删除槽位的碎片）。"""
        return max(0, self.free_ptr - self.free_space_offset)

    def _get_slot(self, slot_id: int) -> Tuple[int, int]:
        pos = PAGE_HEADER_SIZE + slot_id * SLOT_SIZE
        return struct.unpack_from(SLOT_FMT, self.data, pos)

    def _set_slot(self, slot_id: int, offset: int, length: int) -> None:
        pos = PAGE_HEADER_SIZE + slot_id * SLOT_SIZE
        struct.pack_into(SLOT_FMT, self.data, pos, offset, length)

    def can_fit(self, record_len: int) -> bool:
        """判断当前页（含必要时的碎片整理）是否能容纳 record_len 字节记录。"""
        reusable_slot = self._find_deleted_slot() is not None
        needed = record_len if reusable_slot else record_len + SLOT_SIZE
        if self.free_space() >= needed:
            return True
        return self.total_reclaimable_space() >= needed

    def _find_deleted_slot(self) -> Optional[int]:
        for sid in range(self.slot_count):
            off, length = self._get_slot(sid)
            if off == 0 and length == 0:
                return sid
        return None

    def total_reclaimable_space(self) -> int:
        """统计整理碎片后的总可用空间。"""
        used_record_bytes = 0
        for sid in range(self.slot_count):
            _, length = self._get_slot(sid)
            used_record_bytes += length
        return PAGE_SIZE - self.free_space_offset - used_record_bytes

    def compact(self) -> None:
        """页内碎片整理（Compaction）：将所有有效记录紧致移动到页尾。"""
        records: List[Tuple[int, bytes]] = []
        for sid in range(self.slot_count):
            off, length = self._get_slot(sid)
            if off > 0 and length > 0:
                records.append((sid, bytes(self.data[off : off + length])))

        # 清空数据区
        self.data[self.free_space_offset : PAGE_SIZE] = b"\x00" * (
            PAGE_SIZE - self.free_space_offset
        )
        cursor = PAGE_SIZE
        for sid, payload in records:
            cursor -= len(payload)
            self.data[cursor : cursor + len(payload)] = payload
            self._set_slot(sid, cursor, len(payload))

        self.free_ptr = cursor
        self.write_header(update_crc=True)

    def insert_record(self, payload: bytes) -> Optional[int]:
        """插入一条变长二进制记录，返回 slot_id；空间不足返回 None。"""
        rec_len = len(payload)
        if rec_len == 0:
            raise ValueError("记录长度不能为 0")

        reusable_sid = self._find_deleted_slot()
        needed = rec_len if reusable_sid is not None else rec_len + SLOT_SIZE

        if self.free_space() < needed:
            if self.total_reclaimable_space() < needed:
                return None
            self.compact()

        if reusable_sid is not None:
            sid = reusable_sid
        else:
            sid = self.slot_count
            self.slot_count += 1
            self.free_space_offset += SLOT_SIZE

        self.free_ptr -= rec_len
        self.data[self.free_ptr : self.free_ptr + rec_len] = payload
        self._set_slot(sid, self.free_ptr, rec_len)
        self.write_header(update_crc=True)
        return sid

    def read_record(self, slot_id: int) -> Optional[bytes]:
        """读取指定槽位的记录，若已删除则返回 None。"""
        if slot_id < 0 or slot_id >= self.slot_count:
            return None
        off, length = self._get_slot(slot_id)
        if off == 0 or length == 0:
            return None
        return bytes(self.data[off : off + length])

    def update_record(self, slot_id: int, payload: bytes) -> bool:
        """原地或同页更新记录；若空间不足返回 False（由上层迁移到新页）。"""
        if slot_id < 0 or slot_id >= self.slot_count:
            return False
        off, old_len = self._get_slot(slot_id)
        if off == 0 and old_len == 0:
            return False

        new_len = len(payload)
        if new_len <= old_len:
            self.data[off : off + new_len] = payload
            if new_len < old_len:
                self.data[off + new_len : off + old_len] = b"\x00" * (old_len - new_len)
            self._set_slot(slot_id, off, new_len)
            self.write_header(update_crc=True)
            return True

        # 需要更多空间：先清空旧槽引用，检查整理后是否足够
        self._set_slot(slot_id, 0, 0)
        if self.free_space() < new_len:
            if self.total_reclaimable_space() < new_len:
                # 回滚旧槽
                self._set_slot(slot_id, off, old_len)
                return False
            self.compact()

        self.free_ptr -= new_len
        self.data[self.free_ptr : self.free_ptr + new_len] = payload
        self._set_slot(slot_id, self.free_ptr, new_len)
        self.write_header(update_crc=True)
        return True

    def delete_record(self, slot_id: int) -> bool:
        """逻辑删除指定槽位记录并更新页头 CRC32。"""
        if slot_id < 0 or slot_id >= self.slot_count:
            return False
        off, length = self._get_slot(slot_id)
        if off == 0 and length == 0:
            return False
        self.data[off : off + length] = b"\x00" * length
        self._set_slot(slot_id, 0, 0)
        self.write_header(update_crc=True)
        return True

    def iter_active_slots(self) -> List[Tuple[int, bytes]]:
        """遍历本页所有有效记录 (slot_id, payload)。"""
        out: List[Tuple[int, bytes]] = []
        for sid in range(self.slot_count):
            rec = self.read_record(sid)
            if rec is not None:
                out.append((sid, rec))
        return out

    def stats(self) -> Dict[str, int]:
        """返回本页物理统计信息。"""
        active = 0
        used_bytes = 0
        for sid in range(self.slot_count):
            off, length = self._get_slot(sid)
            if off > 0 and length > 0:
                active += 1
                used_bytes += length
        return {
            "page_id": self.page_id,
            "slot_count": self.slot_count,
            "active_slots": active,
            "used_bytes": used_bytes,
            "free_bytes": self.free_space(),
            "reclaimable_bytes": self.total_reclaimable_space(),
        }


class WriteAheadLog:
    """WAL 预写日志管理器，保证页写入前的崩溃恢复能力。"""

    # 日志记录格式: lsn(Q), page_id(I), crc32(I), payload(4096B)
    RECORD_HEADER_FMT = "<QII"
    RECORD_HEADER_SIZE = struct.calcsize(RECORD_HEADER_FMT)
    RECORD_SIZE = RECORD_HEADER_SIZE + PAGE_SIZE

    def __init__(self, wal_path: str):
        self.wal_path = wal_path
        self.lsn = 0

    def append(self, page_id: int, page_bytes: bytes) -> int:
        """在写回数据文件之前将整页镜像追加到 WAL 并刷盘。"""
        if len(page_bytes) != PAGE_SIZE:
            raise ValueError("WAL 记录必须为完整 4096 字节页")
        self.lsn += 1
        crc = zlib.crc32(page_bytes) & 0xFFFFFFFF
        header = struct.pack(self.RECORD_HEADER_FMT, self.lsn, page_id, crc)
        with open(self.wal_path, "ab") as f:
            f.write(header + page_bytes)
            f.flush()
            os.fsync(f.fileno())
        return self.lsn

    def recover(self, db_file) -> int:
        """启动时重放未检查点的 WAL 日志页。"""
        if not os.path.exists(self.wal_path):
            return 0
        file_size = os.path.getsize(self.wal_path)
        if file_size < self.RECORD_SIZE:
            return 0
        replayed = 0
        with open(self.wal_path, "rb") as f:
            while True:
                chunk = f.read(self.RECORD_SIZE)
                if len(chunk) < self.RECORD_SIZE:
                    break
                lsn, page_id, crc = struct.unpack_from(self.RECORD_HEADER_FMT, chunk, 0)
                page_bytes = chunk[self.RECORD_HEADER_SIZE :]
                if (zlib.crc32(page_bytes) & 0xFFFFFFFF) != crc:
                    break
                db_file.seek(page_id * PAGE_SIZE)
                db_file.write(page_bytes)
                self.lsn = max(self.lsn, lsn)
                replayed += 1
        if replayed > 0:
            db_file.flush()
            os.fsync(db_file.fileno())
        return replayed

    def checkpoint(self) -> None:
        """检查点截断：数据页安全落盘后清空 WAL。"""
        if os.path.exists(self.wal_path):
            with open(self.wal_path, "wb") as f:
                f.flush()


class SlottedPagePager:
    """单文件页管理器：管理 Page 0 文件头、数据页读写、FSM 空闲空间映射与 WAL。"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.wal = WriteAheadLog(db_path + ".wal")
        self.page_count = 1
        self.catalog_page_id = 0
        self.catalog_size = 0
        self.fsm: Dict[int, int] = {}

        parent = os.path.dirname(os.path.abspath(db_path))
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

        is_new = not os.path.exists(db_path) or os.path.getsize(db_path) == 0
        mode = "w+b" if is_new else "r+b"
        self._file = open(db_path, mode)

        if is_new:
            self._write_file_header()
        else:
            self.wal.recover(self._file)
            self._read_file_header()
            self.wal.checkpoint()

    def _read_file_header(self) -> None:
        self._file.seek(0)
        raw = self._file.read(PAGE_SIZE)
        if len(raw) < FILE_HEADER_SIZE:
            raise PageCorruptedError("数据库文件头损坏")
        magic, page_size, page_count, cat_pid, cat_size, wal_lsn = struct.unpack_from(
            FILE_HEADER_FMT, raw, 0
        )
        if magic != FILE_MAGIC or page_size != PAGE_SIZE:
            raise PageCorruptedError("非法 GeoCoreDB 文件魔数或页大小")
        self.page_count = page_count
        self.catalog_page_id = cat_pid
        self.catalog_size = cat_size
        self.wal.lsn = max(self.wal.lsn, wal_lsn)

    def _write_file_header(self) -> None:
        buf = bytearray(PAGE_SIZE)
        struct.pack_into(
            FILE_HEADER_FMT,
            buf,
            0,
            FILE_MAGIC,
            PAGE_SIZE,
            self.page_count,
            self.catalog_page_id,
            self.catalog_size,
            self.wal.lsn,
        )
        self._file.seek(0)
        self._file.write(buf)
        self._file.flush()

    def set_catalog_location(self, start_page_id: int, size_bytes: int) -> None:
        """更新 Page 0 中保存的系统目录起始页和总字节数。"""
        self.catalog_page_id = start_page_id
        self.catalog_size = size_bytes
        self._write_file_header()

    def allocate_page(self, flags: int = FLAG_DATA_PAGE) -> int:
        """分配一个新页并初始化写入磁盘。"""
        page_id = self.page_count
        self.page_count += 1
        sp = SlottedPage(page_id, init_empty=True)
        sp.flags = flags
        sp.write_header(update_crc=True)
        self.write_page(page_id, bytes(sp.data), use_wal=False)
        if flags == FLAG_DATA_PAGE:
            self.fsm[page_id] = sp.free_space()
        self._write_file_header()
        return page_id

    def read_page(self, page_id: int) -> bytes:
        """从磁盘读取指定页（4096B）。"""
        if page_id < 0 or page_id >= self.page_count:
            raise IndexError(f"页号越界: {page_id} (total={self.page_count})")
        self._file.seek(page_id * PAGE_SIZE)
        data = self._file.read(PAGE_SIZE)
        if len(data) != PAGE_SIZE:
            raise PageCorruptedError(f"读取 Page {page_id} 不完整")
        return data

    def write_page(self, page_id: int, data: bytes, use_wal: bool = True) -> None:
        """将 4096B 数据写回磁盘，默认先写 WAL 预写日志。"""
        if len(data) != PAGE_SIZE:
            raise ValueError("写入数据必须为 4096B")
        if use_wal and page_id > 0:
            self.wal.append(page_id, data)
        self._file.seek(page_id * PAGE_SIZE)
        self._file.write(data)
        self._file.flush()

    def update_fsm(self, page_id: int, free_bytes: int) -> None:
        """更新空闲空间映射表。"""
        self.fsm[page_id] = free_bytes

    def find_page_with_space(self, needed_bytes: int, candidate_pages: List[int]) -> Optional[int]:
        """在指定表的候选页中通过 FSM 查找可容纳记录的页面。"""
        for pid in candidate_pages:
            if self.fsm.get(pid, 0) >= needed_bytes + SLOT_SIZE:
                return pid
        return None

    def write_overflow_blob(self, payload: bytes) -> int:
        """将系统目录等大对象写入连续溢出页链（每页前 8B 为 next_page_id + chunk_len）。"""
        chunk_cap = PAGE_SIZE - 8
        chunks = [payload[i : i + chunk_cap] for i in range(0, len(payload), chunk_cap)] or [b""]
        page_ids = [self.allocate_page(flags=FLAG_OVERFLOW_PAGE) for _ in chunks]
        for idx, pid in enumerate(page_ids):
            next_pid = page_ids[idx + 1] if idx + 1 < len(page_ids) else 0
            chunk = chunks[idx]
            buf = bytearray(PAGE_SIZE)
            struct.pack_into("<II", buf, 0, next_pid, len(chunk))
            buf[8 : 8 + len(chunk)] = chunk
            self.write_page(pid, bytes(buf), use_wal=False)
        return page_ids[0]

    def read_overflow_blob(self, start_page_id: int, total_size: int) -> bytes:
        """从溢出页链读取系统目录等大对象。"""
        if start_page_id == 0 or total_size == 0:
            return b""
        parts: List[bytes] = []
        pid = start_page_id
        visited = set()
        while pid != 0 and pid not in visited:
            visited.add(pid)
            raw = self.read_page(pid)
            next_pid, chunk_len = struct.unpack_from("<II", raw, 0)
            parts.append(raw[8 : 8 + chunk_len])
            pid = next_pid
        return b"".join(parts)[:total_size]

    def checkpoint(self) -> None:
        """刷盘并清空 WAL。"""
        self._write_file_header()
        # flush() only reaches the OS cache. Never discard recovery records
        # until both data pages and the current file header are durable.
        self._file.flush()
        os.fsync(self._file.fileno())
        self.wal.checkpoint()

    def close(self) -> None:
        if not self._file.closed:
            self.checkpoint()
            self._file.close()
