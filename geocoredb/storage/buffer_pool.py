"""LRU 页面缓冲池：双向链表 + 哈希表，实时统计缓存命中率与磁盘读取次数。"""

from __future__ import annotations

from typing import Dict, Optional
from collections import OrderedDict, deque

from geocoredb.storage.pager import PAGE_SIZE, SlottedPage, SlottedPagePager


class _LRUNode:
    """双向链表节点，封装缓存页帧。"""

    __slots__ = ("page_id", "data", "is_dirty", "pin_count", "prev", "next", "referenced")

    def __init__(self, page_id: int, data: bytearray):
        self.page_id = page_id
        self.data = data
        self.is_dirty = False
        self.pin_count = 0
        self.referenced = True
        self.prev: Optional[_LRUNode] = None
        self.next: Optional[_LRUNode] = None


class LRUBufferPool:
    """默认容量 128 页的 LRU 页面缓冲池。"""

    def __init__(self, pager: SlottedPagePager, capacity: int = 128):
        if type(capacity) is not int or capacity < 4:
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
            self._record_access(page_id)
            return SlottedPage(page_id, node.data, init_empty=False)

        if len(self.page_table) >= self.capacity:
            self._evict_lru()

        raw = self.pager.read_page(page_id)
        SlottedPage(page_id, bytearray(raw), init_empty=False)
        self.disk_reads += 1
        node = _LRUNode(page_id, bytearray(raw))
        node.pin_count = 1
        self.page_table[page_id] = node
        self._add_to_head(node)
        self._record_access(page_id)
        return SlottedPage(page_id, node.data, init_empty=False)

    def new_page(self) -> SlottedPage:
        """分配新数据页并载入缓冲池。"""
        if len(self.page_table) >= self.capacity:
            self._evict_lru()
        page_id = self.pager.allocate_page()
        raw = self.pager.read_page(page_id)
        node = _LRUNode(page_id, bytearray(raw))
        node.pin_count = 1
        self.page_table[page_id] = node
        self._add_to_head(node)
        self._record_access(page_id)
        return SlottedPage(page_id, node.data, init_empty=False)

    def _record_access(self, page_id: int) -> None:
        """Replacement-policy hook; accesses are recorded only after success."""

    def unpin_page(
        self, page_id: int, is_dirty: bool = False, updated_page: Optional[SlottedPage] = None
    ) -> None:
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
        if any(n.pin_count for n in self.page_table.values()):
            raise RuntimeError("不能清除仍被 Pin 的缓冲页")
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
            "policy": "LRU",
        }


class ClockBufferPool(LRUBufferPool):
    """Second-chance clock; pinned frames are skipped without clearing their bits.

    The inherited circular sentinel list is the clock ring. Hits only set a
    reference bit, avoiding LRU list updates on every request.
    """

    def __init__(self, pager: SlottedPagePager, capacity: int = 128):
        super().__init__(pager, capacity)
        self._hand = self._tail
        self.sweep_steps = 0

    def _move_to_head(self, node: _LRUNode) -> None:
        node.referenced = True

    def _evict_lru(self) -> None:
        if not any(n.pin_count == 0 for n in self.page_table.values()):
            raise RuntimeError("缓冲池已满且所有页面均被 Pin，无法淘汰")
        # Two complete revolutions suffice: first clears bits, second evicts.
        for _ in range(2 * len(self.page_table) + 2):
            curr = self._hand.prev
            if curr is None or curr is self._head:
                curr = self._tail.prev
            self._hand = curr
            self.sweep_steps += 1
            if curr.pin_count:
                continue
            if curr.referenced:
                curr.referenced = False
                continue
            if curr.is_dirty:
                self.pager.write_page(curr.page_id, bytes(curr.data), use_wal=True)
                self.dirty_evictions += 1
            self._hand = curr.next
            self._remove_node(curr)
            del self.page_table[curr.page_id]
            return
        raise RuntimeError("Clock sweep failed to find an unpinned frame")

    def invalidate_all(self) -> None:
        super().invalidate_all()
        self._hand = self._tail

    def reset_stats(self) -> None:
        super().reset_stats()
        self.sweep_steps = 0

    def get_stats(self) -> dict:
        return {**super().get_stats(), "policy": "CLOCK", "sweep_steps": self.sweep_steps}


class LRUKBufferPool(LRUBufferPool):
    """Bounded-history LRU-K (default K=2), using a logical access clock.

    Evict the unpinned frame with largest backward K-distance. Frames with
    fewer than K references have infinite distance; ties use their oldest
    observed reference. Nonresident history survives eviction, bounded by
    history_capacity (default 4*capacity); resident histories are never lost.
    Selection is O(capacity), history maintenance O(1); no wall-clock ties.
    """

    def __init__(self, pager, capacity=128, k=2, history_capacity=None):
        super().__init__(pager, capacity)
        if type(k) is not int or not 1 <= k <= 64:
            raise ValueError("k must be an integer in 1..64")
        self.k = k
        self.history_capacity = 4 * capacity if history_capacity is None else history_capacity
        if type(self.history_capacity) is not int or self.history_capacity < capacity:
            raise ValueError("history_capacity must be at least capacity")
        self.history = OrderedDict()
        self.access_clock = 0

    def _move_to_head(self, node):
        pass

    def _record_access(self, page_id):
        self.access_clock += 1
        refs = self.history.setdefault(page_id, deque(maxlen=self.k))
        refs.append(self.access_clock)
        self.history.move_to_end(page_id)
        if len(self.history) > self.history_capacity:
            # At most capacity histories are resident; a ghost is available.
            for candidate in self.history:
                if candidate not in self.page_table:
                    del self.history[candidate]
                    break

    def _evict_lru(self):
        unpinned = [n for n in self.page_table.values() if not n.pin_count]
        if not unpinned:
            raise RuntimeError("缓冲池已满且所有页面均被 Pin，无法淘汰")

        def priority(node):
            refs = self.history[node.page_id]
            return (len(refs) >= self.k, refs[0], node.page_id)

        victim = min(unpinned, key=priority)
        if victim.is_dirty:
            self.pager.write_page(victim.page_id, bytes(victim.data), use_wal=True)
            self.dirty_evictions += 1
        self._remove_node(victim)
        del self.page_table[victim.page_id]

    def invalidate_all(self):
        super().invalidate_all()
        self.history.clear()
        self.access_clock = 0

    def get_stats(self):
        return {
            **super().get_stats(),
            "policy": "LRU-K",
            "k": self.k,
            "history_entries": len(self.history),
            "history_capacity": self.history_capacity,
        }


def create_buffer_pool(pager: SlottedPagePager, capacity: int = 128, policy: str = "LRU"):
    policies = {"LRU": LRUBufferPool, "CLOCK": ClockBufferPool, "LRU-K": LRUKBufferPool}
    try:
        cls = policies[policy.upper()]
    except (KeyError, AttributeError):
        raise ValueError("policy must be LRU, CLOCK or LRU-K") from None
    return cls(pager, capacity)
