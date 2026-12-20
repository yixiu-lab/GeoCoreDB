"""自主 B+ 树索引：阶数 order=16，支持节点分裂、叶子双向链表范围扫描与归并批量建树。"""

from __future__ import annotations

import bisect
from typing import Any, List, Optional, Tuple


class _BPlusNode:
    def __init__(self, is_leaf: bool):
        self.is_leaf = is_leaf
        self.keys: List[Any] = []
        self.children: List[Any] = []  # 内部节点存子节点；叶子节点存 list[rid]
        self.next: Optional[_BPlusNode] = None
        self.prev: Optional[_BPlusNode] = None


class BPlusTreeIndex:
    """自主 B+ 树索引实现（默认阶数 order=16）。"""

    def __init__(self, order: int = 16):
        if order < 4:
            raise ValueError("B+ 树阶数至少为 4")
        self.order = order
        self.max_keys = order - 1
        self.root = _BPlusNode(is_leaf=True)
        self.size = 0
        self.split_count = 0

    def _find_leaf(self, key: Any) -> _BPlusNode:
        node = self.root
        while not node.is_leaf:
            idx = bisect.bisect_right(node.keys, key)
            node = node.children[idx]
        return node

    def search_eq(self, key: Any) -> List[Any]:
        """等值查询：返回匹配 key 的所有 RID。"""
        if key is None:
            return []
        leaf = self._find_leaf(key)
        idx = bisect.bisect_left(leaf.keys, key)
        if idx < len(leaf.keys) and leaf.keys[idx] == key:
            return list(leaf.children[idx])
        return []

    def search_range(
        self,
        low: Any = None,
        high: Any = None,
        include_low: bool = True,
        include_high: bool = True,
    ) -> List[Any]:
        """利用叶子双向链表进行有序范围扫描（支持 >, >=, <, <=, BETWEEN）。"""
        results: List[Any] = []
        if low is not None:
            node = self._find_leaf(low)
            start_idx = bisect.bisect_left(node.keys, low) if include_low else bisect.bisect_right(node.keys, low)
        else:
            node = self.root
            while not node.is_leaf:
                node = node.children[0]
            start_idx = 0

        idx = start_idx
        while node is not None:
            while idx < len(node.keys):
                k = node.keys[idx]
                if high is not None:
                    if include_high and k > high:
                        return results
                    if not include_high and k >= high:
                        return results
                results.extend(node.children[idx])
                idx += 1
            node = node.next
            idx = 0
        return results

    def insert(self, key: Any, rid: Any) -> None:
        """插入 (key, rid)，叶子满时自动分裂并向上传播。"""
        if key is None:
            return
        res = self._insert_recursive(self.root, key, rid)
        if res is not None:
            split_key, right_node = res
            new_root = _BPlusNode(is_leaf=False)
            new_root.keys = [split_key]
            new_root.children = [self.root, right_node]
            self.root = new_root

    def _insert_recursive(
        self, node: _BPlusNode, key: Any, rid: Any
    ) -> Optional[Tuple[Any, _BPlusNode]]:
        if node.is_leaf:
            idx = bisect.bisect_left(node.keys, key)
            if idx < len(node.keys) and node.keys[idx] == key:
                if rid not in node.children[idx]:
                    node.children[idx].append(rid)
                    self.size += 1
                return None
            node.keys.insert(idx, key)
            node.children.insert(idx, [rid])
            self.size += 1

            if len(node.keys) <= self.max_keys:
                return None

            # 叶子节点分裂
            self.split_count += 1
            mid = len(node.keys) // 2
            right = _BPlusNode(is_leaf=True)
            right.keys = node.keys[mid:]
            right.children = node.children[mid:]
            node.keys = node.keys[:mid]
            node.children = node.children[:mid]

            right.next = node.next
            right.prev = node
            if node.next is not None:
                node.next.prev = right
            node.next = right
            return (right.keys[0], right)

        # 内部节点递归下降
        idx = bisect.bisect_right(node.keys, key)
        res = self._insert_recursive(node.children[idx], key, rid)
        if res is None:
            return None

        push_key, new_child = res
        node.keys.insert(idx, push_key)
        node.children.insert(idx + 1, new_child)

        if len(node.keys) <= self.max_keys:
            return None

        # 内部节点分裂
        self.split_count += 1
        mid = len(node.keys) // 2
        up_key = node.keys[mid]
        right = _BPlusNode(is_leaf=False)
        right.keys = node.keys[mid + 1 :]
        right.children = node.children[mid + 1 :]
        node.keys = node.keys[:mid]
        node.children = node.children[: mid + 1]
        return (up_key, right)

    def delete(self, key: Any, rid: Any) -> bool:
        """从叶子中移除指定 (key, rid)。"""
        if key is None:
            return False
        leaf = self._find_leaf(key)
        idx = bisect.bisect_left(leaf.keys, key)
        if idx < len(leaf.keys) and leaf.keys[idx] == key:
            rids = leaf.children[idx]
            if rid in rids:
                rids.remove(rid)
                self.size -= 1
                if not rids:
                    leaf.keys.pop(idx)
                    leaf.children.pop(idx)
                return True
        return False

    def bulk_load(self, items: List[Tuple[Any, Any]]) -> None:
        """归并排序后自底向上批量建树。"""
        self.root = _BPlusNode(is_leaf=True)
        self.size = 0
        self.split_count = 0
        valid = [(k, r) for k, r in items if k is not None]
        if not valid:
            return
        valid.sort(key=lambda x: x[0])

        # 按键归并去重聚合 RID
        grouped_keys: List[Any] = []
        grouped_rids: List[List[Any]] = []
        for k, r in valid:
            if grouped_keys and grouped_keys[-1] == k:
                grouped_rids[-1].append(r)
            else:
                grouped_keys.append(k)
                grouped_rids.append([r])
            self.size += 1

        # 切分叶子页
        leaf_cap = max(2, self.max_keys)
        leaves: List[_BPlusNode] = []
        for i in range(0, len(grouped_keys), leaf_cap):
            lf = _BPlusNode(is_leaf=True)
            lf.keys = grouped_keys[i : i + leaf_cap]
            lf.children = grouped_rids[i : i + leaf_cap]
            if leaves:
                leaves[-1].next = lf
                lf.prev = leaves[-1]
            leaves.append(lf)

        if len(leaves) == 1:
            self.root = leaves[0]
            return

        # 自底向上构建内部层
        level: List[_BPlusNode] = leaves
        while len(level) > 1:
            next_level: List[_BPlusNode] = []
            fanout = self.order
            for i in range(0, len(level), fanout):
                chunk = level[i : i + fanout]
                parent = _BPlusNode(is_leaf=False)
                parent.children = chunk
                parent.keys = [self._min_key(c) for c in chunk[1:]]
                next_level.append(parent)
            level = next_level
        self.root = level[0]

    def _min_key(self, node: _BPlusNode) -> Any:
        while not node.is_leaf:
            node = node.children[0]
        return node.keys[0]

    def clear(self) -> None:
        self.root = _BPlusNode(is_leaf=True)
        self.size = 0
        self.split_count = 0
