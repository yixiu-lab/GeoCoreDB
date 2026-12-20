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
        if type(order) is not int or not 4 <= order <= 4096:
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
            start_idx = (
                bisect.bisect_left(node.keys, low)
                if include_low
                else bisect.bisect_right(node.keys, low)
            )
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
        from geocoredb.index.snapshot_codec import encode

        encode(key)
        encode(rid)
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
        """Delete with sibling redistribution, merge and root contraction."""
        if key is None:
            return False
        path = []
        leaf = self.root
        while not leaf.is_leaf:
            index = bisect.bisect_right(leaf.keys, key)
            path.append((leaf, index))
            leaf = leaf.children[index]
        idx = bisect.bisect_left(leaf.keys, key)
        if idx < len(leaf.keys) and leaf.keys[idx] == key:
            rids = leaf.children[idx]
            if rid in rids:
                rids.remove(rid)
                self.size -= 1
                if not rids:
                    leaf.keys.pop(idx)
                    leaf.children.pop(idx)
                    self._rebalance_delete(leaf, path)
                return True
        return False

    def _refresh(self, node):
        if not node.is_leaf:
            node.keys = [self._min_key(child) for child in node.children[1:]]

    def _rebalance_delete(self, node, path):
        while path:
            parent, index = path.pop()
            minimum = self.order // 2 if node.is_leaf else (self.order + 1) // 2
            count = len(node.keys) if node.is_leaf else len(node.children)
            if count < minimum:
                left = parent.children[index - 1] if index else None
                right = parent.children[index + 1] if index + 1 < len(parent.children) else None

                def spare(sibling):
                    return (
                        sibling is not None
                        and (len(sibling.keys) if sibling.is_leaf else len(sibling.children))
                        > minimum
                    )

                if spare(left):
                    if node.is_leaf:
                        node.keys.insert(0, left.keys.pop())
                        node.children.insert(0, left.children.pop())
                    else:
                        node.children.insert(0, left.children.pop())
                        self._refresh(left)
                        self._refresh(node)
                elif spare(right):
                    if node.is_leaf:
                        node.keys.append(right.keys.pop(0))
                        node.children.append(right.children.pop(0))
                    else:
                        node.children.append(right.children.pop(0))
                        self._refresh(right)
                        self._refresh(node)
                else:
                    target, source = (left, node) if left is not None else (node, right)
                    if source is None:
                        raise RuntimeError("Nonroot B+ node has no sibling")
                    target.children.extend(source.children)
                    if node.is_leaf:
                        target.keys.extend(source.keys)
                        target.next = source.next
                        if source.next is not None:
                            source.next.prev = target
                    else:
                        self._refresh(target)
                    parent.children.pop(index if left is not None else index + 1)
            self._refresh(parent)
            node = parent
        if not self.root.is_leaf and len(self.root.children) == 1:
            self.root = self.root.children[0]

    def validate(self):
        """Raise on occupancy, separator, leaf-chain or cardinality violations."""
        leaves, depths = [], set()

        def visit(node, depth=0, root=True):
            if node.keys != sorted(set(node.keys)) or len(node.keys) > self.max_keys:
                raise ValueError("Invalid B+ key ordering/capacity")
            if node.is_leaf:
                if not root and len(node.keys) < self.order // 2:
                    raise ValueError("Underfull B+ leaf")
                if len(node.children) != len(node.keys) or any(not v for v in node.children):
                    raise ValueError("Invalid B+ leaf records")
                leaves.append(node)
                depths.add(depth)
            else:
                minimum = 2 if root else (self.order + 1) // 2
                if not minimum <= len(node.children) <= self.order:
                    raise ValueError("Underfull B+ internal node")
                if node.keys != [self._min_key(c) for c in node.children[1:]]:
                    raise ValueError("B+ separator is not right subtree minimum")
                for child in node.children:
                    visit(child, depth + 1, False)

        visit(self.root)
        if len(depths) != 1 or self.size != sum(len(v) for n in leaves for v in n.children):
            raise ValueError("B+ depth/cardinality mismatch")
        for i, leaf in enumerate(leaves):
            if leaf.prev is not (leaves[i - 1] if i else None) or leaf.next is not (
                leaves[i + 1] if i + 1 < len(leaves) else None
            ):
                raise ValueError("Broken B+ leaf links")
        return True

    def bulk_load(self, items: List[Tuple[Any, Any]]) -> None:
        """归并排序后自底向上批量建树。"""
        from geocoredb.index.snapshot_codec import encode

        items = list(items)
        for key, rid in items:
            encode(key)
            encode(rid)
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
                if r in grouped_rids[-1]:
                    continue
                grouped_rids[-1].append(r)
            else:
                grouped_keys.append(k)
                grouped_rids.append([r])
            self.size += 1

        # 切分叶子页
        leaf_cap = max(2, self.max_keys)
        leaves: List[_BPlusNode] = []

        def balanced_slices(length, capacity):
            groups = (length + capacity - 1) // capacity
            base, extra = divmod(length, groups)
            start = 0
            for i in range(groups):
                end = start + base + (i < extra)
                yield start, end
                start = end

        for i, end in balanced_slices(len(grouped_keys), leaf_cap):
            lf = _BPlusNode(is_leaf=True)
            lf.keys = grouped_keys[i:end]
            lf.children = grouped_rids[i:end]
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
            for i, end in balanced_slices(len(level), fanout):
                chunk = level[i:end]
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

    def to_snapshot(self):
        from geocoredb.index.snapshot_codec import encode

        def pack(node):
            return {
                "leaf": node.is_leaf,
                "keys": [encode(k) for k in node.keys],
                "children": (
                    [[encode(r) for r in rows] for rows in node.children]
                    if node.is_leaf
                    else [pack(c) for c in node.children]
                ),
            }

        return {
            "version": 1,
            "type": "bplus",
            "order": self.order,
            "size": self.size,
            "split_count": self.split_count,
            "root": pack(self.root),
        }

    @classmethod
    def from_snapshot(cls, data):
        from geocoredb.index.snapshot_codec import decode

        try:
            if data["version"] != 1 or data["type"] != "bplus":
                raise ValueError("Unsupported B+ snapshot")
            if type(data["order"]) is not int or not 4 <= data["order"] <= 4096:
                raise ValueError("Invalid B+ order")
            if type(data["size"]) is not int or data["size"] < 0:
                raise ValueError("Invalid B+ size")
            tree = cls(data["order"])
            leaves = []
            depths = set()
            count = 0

            def unpack(raw, depth=0, lower=None, upper=None):
                nonlocal count
                if depth > 64 or type(raw["leaf"]) is not bool:
                    raise ValueError("Invalid B+ node")
                node = _BPlusNode(raw["leaf"])
                node.keys = [decode(k) for k in raw["keys"]]
                if len(node.keys) > tree.max_keys or any(k is None for k in node.keys):
                    raise ValueError("Invalid B+ keys")
                if any(a >= b for a, b in zip(node.keys, node.keys[1:])):
                    raise ValueError("Unsorted B+ keys")
                if any(
                    (lower is not None and k < lower) or (upper is not None and k >= upper)
                    for k in node.keys
                ):
                    raise ValueError("B+ keys violate separator bounds")
                if node.is_leaf:
                    node.children = [[decode(r) for r in rows] for rows in raw["children"]]
                    if len(node.children) != len(node.keys) or any(
                        not rows for rows in node.children
                    ):
                        raise ValueError("Invalid leaf values")
                    if any(len(set(rows)) != len(rows) for rows in node.children):
                        raise ValueError("Duplicate B+ record identifiers")
                    count += sum(map(len, node.children))
                    leaves.append(node)
                    depths.add(depth)
                else:
                    if len(raw["children"]) != len(node.keys) + 1:
                        raise ValueError("Invalid internal fanout")
                    bounds = [lower] + node.keys + [upper]
                    node.children = [
                        unpack(c, depth + 1, bounds[i], bounds[i + 1])
                        for i, c in enumerate(raw["children"])
                    ]
                return node

            tree.root = unpack(data["root"])
            if count != data["size"] or len(depths) != 1:
                raise ValueError("Invalid B+ size or depth")
            for left, right in zip(leaves, leaves[1:]):
                if left.keys and right.keys and left.keys[-1] >= right.keys[0]:
                    raise ValueError("Overlapping leaves")
                left.next = right
                right.prev = left
            tree.size = count
            if type(data["split_count"]) is not int or data["split_count"] < 0:
                raise ValueError("Invalid B+ split count")
            tree.split_count = data["split_count"]
            tree.validate()
            return tree
        except (KeyError, TypeError, IndexError, RecursionError) as exc:
            raise ValueError("Malformed B+ snapshot") from exc
