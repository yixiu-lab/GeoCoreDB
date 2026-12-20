"""LRU 页面缓冲池：双向链表 + 哈希表，实时统计缓存命中率与磁盘读取次数。"""

from __future__ import annotations

from typing import Dict, Optional

from geocoredb.storage.pager import PAGE_SIZE, SlottedPage, SlottedPagePager


class _LRUNode:
    """双向链表节点，封装缓存页帧。"""

    __slots__ = ("page_id", "data", "is_dirty", "pin_count", "prev", "next")

    def __init__(self, page_id: int, data: bytearray):
        self.page_id = page_id
        self.data = data
        self.is_dirty = False
        self.pin_count = 0
        self.prev: Optional[_LRUNode] = None
        self.next: Optional[_LRUNode] = None


class LRUBufferPool:
    """默认容量 128 页的 LRU 页面缓冲池。"""

    def __init__(self, pager: SlottedPagePager, capacity: int = 128):
        if capacity < 4:
            raise ValueError("缓冲池容量至少为 4 页")
        self.pager = pager
        self.capacity = capacity
        self.page_table: Dict[int, _LRUNode] = {}

        # 哨兵头尾节点：head.next 为最近使用(MRU)，tail.prev 为最久未使用(LRU)
        self._head = _LRUNode(-1, bytearray())
        self._tail = _LRUNode(-1, bytearray())
        self._head.next = self._tail
        self._tail.prev = self._head

        # 实时遥测计数器
        self.cache_hits = 0
        self.disk_reads = 0
        self.dirty_evictions = 0

    def _remove_node(self, node: _LRUNode) -> None:
        assert node.prev is not None and node.next is not None
        node.prev.next = node.next
        node.next.prev = node.prev

    def _add_to_head(self, node: _LRUNode) -> None:
        node.prev = self._head
        node.next = self._head.next
        assert self._head.next is not None
        self._head.next.prev = node
        self._head.next = node

    def _move_to_head(self, node: _LRUNode) -> None:
        self._remove_node(node)
        self._add_to_head(node)

    def _evict_lru(self) -> None:
        """从尾部扫描淘汰最久未使用的未固定(unpinned)页面。"""
        curr = self._tail.prev
        while curr is not None and curr is not self._head:
            if curr.pin_count == 0:
                if curr.is_dirty:
                    self.pager.write_page(curr.page_id, bytes(curr.data), use_wal=True)
                    self.dirty_evictions += 1
                self._remove_node(curr)
                del self.page_table[curr.page_id]
                return
            curr = curr.prev
        raise RuntimeError("缓冲池已满且所有页面均被 Pin，无法淘汰")

    def fetch_page(self, page_id: int) -> SlottedPage:
        """获取指定页，命中则提升至 MRU，未命中则从磁盘加载。"""
        node = self.page_table.get(page_id)
        if node is not None:
            self.cache_hits += 1
            node.pin_count += 1
            self._move_to_head(node)
            return SlottedPage(page_id, node.data, init_empty=False)

        self.disk_reads += 1
        if len(self.page_table) >= self.capacity:
            self._evict_lru()

        raw = self.pager.read_page(page_id)
        node = _LRUNode(page_id, bytearray(raw))
        node.pin_count = 1
        self.page_table[page_id] = node
        self._add_to_head(node)
        return SlottedPage(page_id, node.data, init_empty=False)

    def new_page(self) -> SlottedPage:
        """分配新数据页并载入缓冲池。"""
        page_id = self.pager.allocate_page()
        if len(self.page_table) >= self.capacity:
            self._evict_lru()
        raw = self.pager.read_page(page_id)
        node = _LRUNode(page_id, bytearray(raw))
        node.pin_count = 1
        self.page_table[page_id] = node
        self._add_to_head(node)
        return SlottedPage(page_id, node.data, init_empty=False)

    def unpin_page(self, page_id: int, is_dirty: bool = False, updated_page: Optional[SlottedPage] = None) -> None:
        """释放页面引用；若被修改则同步缓冲区与 FSM。"""
        node = self.page_table.get(page_id)
        if node is None:
            return
        if updated_page is not None:
            node.data[:] = updated_page.data
            self.pager.update_fsm(page_id, updated_page.free_space())
        if is_dirty:
            node.is_dirty = True
        if node.pin_count > 0:
            node.pin_count -= 1

    def flush_page(self, page_id: int) -> None:
        """将单个脏页刷回磁盘。"""
        node = self.page_table.get(page_id)
        if node is not None and node.is_dirty:
            self.pager.write_page(page_id, bytes(node.data), use_wal=True)
            node.is_dirty = False

    def flush_all(self) -> None:
        """将缓冲池中所有脏页刷回磁盘并做 WAL 检查点。"""
        for pid, node in list(self.page_table.items()):
            if node.is_dirty:
                self.pager.write_page(pid, bytes(node.data), use_wal=True)
                node.is_dirty = False
        self.pager.checkpoint()

    def invalidate_all(self) -> None:
        """清空缓冲池（用于基准测试冷启动对比）。"""
        self.flush_all()
        self.page_table.clear()
        self._head.next = self._tail
        self._tail.prev = self._head

    def reset_stats(self) -> None:
        """重置缓冲池统计指标。"""
        self.cache_hits = 0
        self.disk_reads = 0
        self.dirty_evictions = 0

    @property
    def hit_rate(self) -> float:
        total = self.cache_hits + self.disk_reads
        if total == 0:
            return 1.0
        return round(self.cache_hits / total, 4)

    def get_stats(self) -> Dict[str, float]:
        total = self.cache_hits + self.disk_reads
        return {
            "capacity": self.capacity,
            "cached_pages": len(self.page_table),
            "cache_hits": self.cache_hits,
            "disk_reads": self.disk_reads,
            "total_requests": total,
            "hit_rate": self.hit_rate,
            "hit_rate_pct": round(self.hit_rate * 100, 2),
            "dirty_evictions": self.dirty_evictions,
            "page_size_bytes": PAGE_SIZE,
        }
