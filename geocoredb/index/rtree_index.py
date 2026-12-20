"""空间 R-Tree 索引：Guttman 二次分裂 (Quadratic Split)、MBR 粗过滤与 KNN 分支限界搜索。"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.spatial.gis_algorithms import geometry_distance
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry


@dataclass
class _RTreeEntry:
    mbr: BoundingBox
    rid: Optional[Any] = None
    geom: Optional[SDOGeometry] = None
    child: Optional[_RTreeNode] = None


@dataclass
class _RTreeNode:
    is_leaf: bool
    entries: List[_RTreeEntry] = field(default_factory=list)
    parent: Optional[_RTreeNode] = None

    def compute_mbr(self) -> BoundingBox:
        if not self.entries:
            return BoundingBox(0.0, 0.0, 0.0, 0.0)
        box = self.entries[0].mbr
        for e in self.entries[1:]:
            box = box.union(e.mbr)
        return box


class RTreeIndex:
    """自主空间 R-Tree 索引（Quadratic Split + MBR Filter + KNN Branch & Bound）。"""

    def __init__(self, max_entries: int = 8, min_entries: int = 3, strategy: str = "quadratic"):
        if (
            type(max_entries) is not int
            or not 4 <= max_entries <= 4096
            or type(min_entries) is not int
            or min_entries < 2
        ):
            raise ValueError(
                "R-tree capacities must be integers; max_entries in 4..4096, min_entries >=2"
            )
        if strategy not in ("quadratic", "rstar"):
            raise ValueError("strategy must be quadratic or rstar; STR uses bulk_load")
        self.strategy = strategy
        self.max_entries = max(4, max_entries)
        self.min_entries = max(2, min(min_entries, self.max_entries // 2))
        self.root = _RTreeNode(is_leaf=True)
        self.size = 0
        self.split_count = 0
        self.reinsert_count = 0
        self.reinsert_events = 0
        self.reinsertions_by_level = {}
        self._reinserted_levels = set()

    def insert(self, geom_obj: Any, rid: Any) -> None:
        geom = SDOGeometry.from_any(geom_obj)
        if (
            geom.sdo_gtype not in (2001, 2002, 2003)
            or not geom.get_points()
            or not all(math.isfinite(v) for p in geom.get_points() for v in p)
        ):
            raise ValueError("R-tree geometry must have finite, nonempty coordinates")
        mbr = geom.mbr()
        entry = _RTreeEntry(mbr=mbr, rid=rid, geom=geom)
        self._reinserted_levels = set()
        self._insert_entry(entry, 0)
        self.size += 1

    def _level(self, node):
        level = 0
        while not node.is_leaf:
            node = node.entries[0].child
            level += 1
        return level

    def _insert_entry(self, entry, level):
        node = self.root
        height = self._level(node)
        while height > level:

            def cost(e):
                enlarged = e.mbr.union(entry.mbr)
                area_cost = enlarged.area() - e.mbr.area()
                if self.strategy == "rstar" and height == 1:
                    overlap = sum(
                        self._overlap(enlarged, other.mbr) - self._overlap(e.mbr, other.mbr)
                        for other in node.entries
                        if other is not e
                    )
                    return overlap, area_cost, e.mbr.area()
                return 0, area_cost, e.mbr.area()

            node = min(node.entries, key=cost).child
            height -= 1
        node.entries.append(entry)
        if entry.child is not None:
            entry.child.parent = node
        self._adjust_ancestors(node)
        self._overflow(node)

    def _overflow(self, node):
        if len(node.entries) <= self.max_entries:
            return
        level = self._level(node)
        if (
            self.strategy == "rstar"
            and node is not self.root
            and level not in self._reinserted_levels
        ):
            self._reinserted_levels.add(level)
            box = node.compute_mbr()
            cx, cy = (box.min_x + box.max_x) / 2, (box.min_y + box.max_y) / 2
            ordered = sorted(
                node.entries,
                key=lambda e: ((e.mbr.min_x + e.mbr.max_x) / 2 - cx) ** 2
                + ((e.mbr.min_y + e.mbr.max_y) / 2 - cy) ** 2,
                reverse=True,
            )
            count = min(math.ceil(0.3 * len(ordered)), len(ordered) - self.min_entries)
            removed, node.entries = ordered[:count], ordered[count:]
            self.reinsert_count += count
            self.reinsert_events += 1
            self.reinsertions_by_level[level] = self.reinsertions_by_level.get(level, 0) + 1
            self._adjust_ancestors(node)
            # Closest of the removed entries is reinserted first (close reinsertion).
            for entry in reversed(removed):
                self._insert_entry(entry, level)
        else:
            self._split_and_adjust(node)

    @staticmethod
    def _overlap(a, b):
        return max(0, min(a.max_x, b.max_x) - max(a.min_x, b.min_x)) * max(
            0, min(a.max_y, b.max_y) - max(a.min_y, b.min_y)
        )

    def _rstar_split(self, entries):
        """R*: minimum summed margins axis, then minimum overlap/area distribution."""

        def box(group):
            result = group[0].mbr
            for e in group[1:]:
                result = result.union(e.mbr)
            return result

        axes = []
        for low, high in (("min_x", "max_x"), ("min_y", "max_y")):
            distributions, margin = [], 0
            for attr in (low, high):
                ordered = sorted(entries, key=lambda e: getattr(e.mbr, attr))
                for split in range(self.min_entries, len(entries) - self.min_entries + 1):
                    a, b = box(ordered[:split]), box(ordered[split:])
                    margin += 2 * (
                        (a.max_x - a.min_x)
                        + (a.max_y - a.min_y)
                        + (b.max_x - b.min_x)
                        + (b.max_y - b.min_y)
                    )
                    distributions.append(
                        (self._overlap(a, b), a.area() + b.area(), ordered[:split], ordered[split:])
                    )
            axes.append((margin, distributions))
        _, options = min(axes, key=lambda a: a[0])
        _, _, left, right = min(options, key=lambda v: v[:2])
        return left, right

    def _choose_leaf(self, node: _RTreeNode, mbr: BoundingBox) -> _RTreeNode:
        if node.is_leaf:
            return node
        best_entry = min(
            node.entries,
            key=lambda e: (
                e.mbr.union(mbr).area() - e.mbr.area(),
                e.mbr.area(),
            ),
        )
        assert best_entry.child is not None
        return self._choose_leaf(best_entry.child, mbr)

    def _split_and_adjust(self, node: _RTreeNode) -> None:
        g1, g2 = (
            self._rstar_split(node.entries)
            if self.strategy == "rstar"
            else self._quadratic_split(node.entries)
        )
        self.split_count += 1
        node.entries = g1
        for entry in g1:
            if entry.child is not None:
                entry.child.parent = node
        new_node = _RTreeNode(is_leaf=node.is_leaf, entries=g2, parent=node.parent)
        if not new_node.is_leaf:
            for e in new_node.entries:
                if e.child is not None:
                    e.child.parent = new_node

        if node.parent is None:
            new_root = _RTreeNode(is_leaf=False)
            e1 = _RTreeEntry(mbr=node.compute_mbr(), child=node)
            e2 = _RTreeEntry(mbr=new_node.compute_mbr(), child=new_node)
            new_root.entries = [e1, e2]
            node.parent = new_root
            new_node.parent = new_root
            self.root = new_root
            return

        parent = node.parent
        for e in parent.entries:
            if e.child is node:
                e.mbr = node.compute_mbr()
                break
        parent.entries.append(_RTreeEntry(mbr=new_node.compute_mbr(), child=new_node))

        if len(parent.entries) > self.max_entries:
            self._overflow(parent)
        else:
            self._adjust_ancestors(parent)

    def _adjust_ancestors(self, node: _RTreeNode) -> None:
        curr = node
        while curr.parent is not None:
            p = curr.parent
            for e in p.entries:
                if e.child is curr:
                    e.mbr = curr.compute_mbr()
                    break
            curr = p

    def _quadratic_split(
        self, entries: List[_RTreeEntry]
    ) -> Tuple[List[_RTreeEntry], List[_RTreeEntry]]:
        """Guttman 二次分裂算法：PickSeeds + PickNext。"""
        n = len(entries)
        seed1, seed2 = 0, 1
        max_waste = -1.0
        for i in range(n):
            for j in range(i + 1, n):
                union_area = entries[i].mbr.union(entries[j].mbr).area()
                waste = union_area - entries[i].mbr.area() - entries[j].mbr.area()
                if waste > max_waste:
                    max_waste = waste
                    seed1, seed2 = i, j

        g1 = [entries[seed1]]
        g2 = [entries[seed2]]
        mbr1 = entries[seed1].mbr
        mbr2 = entries[seed2].mbr

        remaining = [entries[i] for i in range(n) if i not in (seed1, seed2)]
        while remaining:
            if len(g1) + len(remaining) == self.min_entries:
                g1.extend(remaining)
                break
            if len(g2) + len(remaining) == self.min_entries:
                g2.extend(remaining)
                break

            # PickNext: 选择对两组扩张面积差值最大的条目
            best_idx = 0
            max_diff = -1.0
            best_group = 1
            for idx, e in enumerate(remaining):
                d1 = mbr1.union(e.mbr).area() - mbr1.area()
                d2 = mbr2.union(e.mbr).area() - mbr2.area()
                diff = abs(d1 - d2)
                if diff > max_diff:
                    max_diff = diff
                    best_idx = idx
                    if d1 < d2:
                        best_group = 1
                    elif d2 < d1:
                        best_group = 2
                    else:
                        best_group = 1 if mbr1.area() <= mbr2.area() else 2

            chosen = remaining.pop(best_idx)
            if best_group == 1:
                g1.append(chosen)
                mbr1 = mbr1.union(chosen.mbr)
            else:
                g2.append(chosen)
                mbr2 = mbr2.union(chosen.mbr)

        return g1, g2

    def range_query(self, query_geom: Any) -> Tuple[List[Any], Dict[str, Any]]:
        """Step 1 Filter: MBR 剪枝检索，返回候选 RID 列表及剪枝率遥测。"""
        q_mbr = (
            query_geom
            if isinstance(query_geom, BoundingBox)
            else SDOGeometry.from_any(query_geom).mbr()
        )
        if (
            not all(math.isfinite(v) for v in (q_mbr.min_x, q_mbr.min_y, q_mbr.max_x, q_mbr.max_y))
            or q_mbr.min_x > q_mbr.max_x
            or q_mbr.min_y > q_mbr.max_y
        ):
            raise ValueError("Invalid query MBR")
        candidates: List[Any] = []
        visited_nodes = 0
        pruned_entries = 0
        tested_entries = tested_leaf_entries = 0
        pruned_internal = 0

        stack = [self.root]
        while stack:
            node = stack.pop()
            visited_nodes += 1
            for e in node.entries:
                tested_entries += 1
                tested_leaf_entries += int(node.is_leaf)
                if e.mbr.intersects(q_mbr):
                    if node.is_leaf:
                        candidates.append(e.rid)
                    elif e.child is not None:
                        stack.append(e.child)
                else:
                    pruned_entries += 1
                    pruned_internal += int(not node.is_leaf)

        total = max(1, self.size)
        pruning_ratio = round(max(0.0, 1.0 - len(candidates) / total), 4)
        return candidates, {
            "tested_entries": tested_entries,
            "tested_internal_entries": tested_entries - tested_leaf_entries,
            "pruned_internal_entries": pruned_internal,
            "branch_pruning_rate": pruned_internal / max(1, tested_entries - tested_leaf_entries),
            "tested_leaf_entries": tested_leaf_entries,
            "leaf_scan_avoidance": 1.0 - tested_leaf_entries / max(1, self.size),
            "total_indexed": self.size,
            "candidates": len(candidates),
            "pruned_branches": pruned_entries,
            "visited_nodes": visited_nodes,
            "pruning_ratio": pruning_ratio,
            "pruning_ratio_pct": round(pruning_ratio * 100, 2),
        }

    def knn_search(self, target_pt: Tuple[float, float], k: int = 3) -> List[Dict[str, Any]]:
        """基于 Mindist 优先队列的 R-Tree 分支限界 KNN 最近邻检索。"""
        if type(k) is not int or k < 0:
            raise ValueError("k must be a nonnegative integer")
        if len(target_pt) != 2 or not all(math.isfinite(float(v)) for v in target_pt):
            raise ValueError("KNN target must be a finite 2D point")
        if self.size == 0 or k == 0:
            return []
        px, py = float(target_pt[0]), float(target_pt[1])
        target_geom = SDOGeometry.point(px, py)

        # 优先队列元素: (mindist, seq_id, is_leaf_entry, obj)
        pq: List[Tuple[float, int, bool, Any]] = []
        seq = 0
        root_mbr = self.root.compute_mbr()
        heapq.heappush(pq, (root_mbr.mindist_to_point(px, py), seq, False, self.root))

        results: List[Dict[str, Any]] = []
        while pq and len(results) < k:
            dist, _, is_entry, obj = heapq.heappop(pq)
            if is_entry:
                entry: _RTreeEntry = obj
                results.append(
                    {
                        "rid": entry.rid,
                        "distance": round(dist, 6),
                        "geom": entry.geom.to_dict() if entry.geom else None,
                    }
                )
            else:
                node: _RTreeNode = obj
                if node.is_leaf:
                    for e in node.entries:
                        seq += 1
                        exact_d = (
                            geometry_distance(target_geom, e.geom)
                            if e.geom is not None
                            else e.mbr.mindist_to_point(px, py)
                        )
                        heapq.heappush(pq, (exact_d, seq, True, e))
                else:
                    for e in node.entries:
                        if e.child is not None:
                            seq += 1
                            md = e.mbr.mindist_to_point(px, py)
                            heapq.heappush(pq, (md, seq, False, e.child))
        return results

    def delete(self, rid: Any) -> bool:
        """从叶子中移除指定 RID（简化删除）。"""
        stack = [self.root]
        while stack:
            node = stack.pop()
            if node.is_leaf:
                for i, e in enumerate(node.entries):
                    if e.rid == rid:
                        node.entries.pop(i)
                        self.size -= 1
                        self._condense(node)
                        return True
            else:
                for e in node.entries:
                    if e.child is not None:
                        stack.append(e.child)
        return False

    def clear(self) -> None:
        self.root = _RTreeNode(is_leaf=True)
        self.size = 0
        self.split_count = 0
        self.reinsert_count = 0
        self.reinsert_events = 0
        self.reinsertions_by_level = {}
        self._reinserted_levels = set()

    def _condense(self, node):
        """CondenseTree: eliminate underfull nodes, reinsert entries at original level."""
        orphaned = []
        while node.parent is not None:
            parent = node.parent
            if len(node.entries) < self.min_entries:
                orphaned.extend((e, self._level(node)) for e in node.entries)
                parent.entries = [e for e in parent.entries if e.child is not node]
            else:
                for entry in parent.entries:
                    if entry.child is node:
                        entry.mbr = node.compute_mbr()
            node = parent
        # Keep root height until level-preserving reinsertion is complete.
        if not self.root.entries:
            if orphaned:
                highest = max(level for _, level in orphaned)
                self.root = _RTreeNode(is_leaf=(highest == 0))
                first = next(i for i, (_, level) in enumerate(orphaned) if level == highest)
                entry, _ = orphaned.pop(first)
                self.root.entries = [entry]
                if entry.child is not None:
                    entry.child.parent = self.root
            else:
                self.root = _RTreeNode(is_leaf=True)
        for entry, level in sorted(orphaned, key=lambda pair: pair[1], reverse=True):
            self._reinserted_levels = set()
            self._insert_entry(entry, level)
        while not self.root.is_leaf and len(self.root.entries) == 1:
            self.root = self.root.entries[0].child
            self.root.parent = None
        if not self.root.entries:
            self.root = _RTreeNode(is_leaf=True)

    def validate(self):
        """Check occupancy, parent links, exact MBRs, equal leaf depth and size."""
        depths, count = set(), 0

        def visit(node, parent=None, depth=0):
            nonlocal count
            if node.parent is not parent:
                raise ValueError("R-tree parent mismatch")
            minimum = (
                0
                if parent is None and node.is_leaf
                else (2 if parent is None else self.min_entries)
            )
            if not minimum <= len(node.entries) <= self.max_entries:
                raise ValueError("R-tree node occupancy violation")
            if node.is_leaf:
                depths.add(depth)
                count += len(node.entries)
            for entry in node.entries:
                expected = entry.geom.mbr() if node.is_leaf else entry.child.compute_mbr()
                if expected != entry.mbr:
                    raise ValueError("R-tree MBR is stale")
                if not node.is_leaf:
                    visit(entry.child, node, depth + 1)

        visit(self.root)
        if len(depths) != 1 or count != self.size:
            raise ValueError("R-tree depth/cardinality mismatch")
        return True

    def bulk_load(self, items):
        """STR packed build from (geometry, RID); dynamic insert uses quadratic split."""
        entries = []
        for geom, rid in items:
            g = SDOGeometry.from_any(geom)
            if (
                g.sdo_gtype not in (2001, 2002, 2003)
                or not g.get_points()
                or not all(math.isfinite(v) for p in g.get_points() for v in p)
            ):
                raise ValueError("STR requires finite nonempty geometries")
            entries.append(_RTreeEntry(g.mbr(), rid=rid, geom=g))
        self.clear()
        self.size = len(entries)
        if not entries:
            return
        leaf = True
        while True:
            groups = max(1, math.ceil(len(entries) / self.max_entries))
            slices = math.ceil(math.sqrt(groups))
            entries.sort(key=lambda e: (e.mbr.min_x + e.mbr.max_x) / 2)
            # Whole node groups per slice avoid tiny underfull trailing nodes.
            group_sizes = [
                len(entries) // groups + (i < len(entries) % groups) for i in range(groups)
            ]
            groups_per_slice = math.ceil(groups / slices)
            slice_counts = [
                group_sizes[i : i + groups_per_slice] for i in range(0, groups, groups_per_slice)
            ]
            nodes = []
            offset = 0
            for sizes in slice_counts:
                strip = sorted(
                    entries[offset : offset + sum(sizes)],
                    key=lambda e: (e.mbr.min_y + e.mbr.max_y) / 2,
                )
                offset += sum(sizes)
                start = 0
                for count in sizes:
                    end = start + count
                    node = _RTreeNode(is_leaf=leaf, entries=strip[start:end])
                    for e in node.entries:
                        if e.child is not None:
                            e.child.parent = node
                    nodes.append(node)
                    start = end
            if len(nodes) == 1:
                self.root = nodes[0]
                return
            entries = [_RTreeEntry(n.compute_mbr(), child=n) for n in nodes]
            leaf = False

    def to_snapshot(self):
        from geocoredb.index.snapshot_codec import encode

        def pack(node):
            return {
                "leaf": node.is_leaf,
                "entries": [
                    (
                        {"rid": encode(e.rid), "geom": e.geom.to_dict()}
                        if node.is_leaf
                        else {"child": pack(e.child)}
                    )
                    for e in node.entries
                ],
            }

        return {
            "version": 1,
            "type": "rtree",
            "max_entries": self.max_entries,
            "strategy": self.strategy,
            "reinsert_count": self.reinsert_count,
            "reinsert_events": self.reinsert_events,
            "reinsertions_by_level": self.reinsertions_by_level,
            "min_entries": self.min_entries,
            "size": self.size,
            "split_count": self.split_count,
            "root": pack(self.root),
        }

    @classmethod
    def from_snapshot(cls, data):
        from geocoredb.index.snapshot_codec import decode

        try:
            if data["version"] != 1 or data["type"] != "rtree":
                raise ValueError("Unsupported R-tree snapshot")
            if (
                type(data["max_entries"]) is not int
                or not 4 <= data["max_entries"] <= 4096
                or type(data["min_entries"]) is not int
                or not 2 <= data["min_entries"] <= data["max_entries"] // 2
            ):
                raise ValueError("Invalid R-tree capacities")
            if type(data["size"]) is not int or data["size"] < 0:
                raise ValueError("Invalid R-tree size")
            tree = cls(data["max_entries"], data["min_entries"], data.get("strategy", "quadratic"))
            count = 0
            depths = set()

            def unpack(raw, parent=None, depth=0):
                nonlocal count
                if depth > 64 or type(raw["leaf"]) is not bool:
                    raise ValueError("Invalid R-tree node")
                node = _RTreeNode(raw["leaf"], parent=parent)
                if len(raw["entries"]) > tree.max_entries:
                    raise ValueError("Overfull R-tree node")
                if node.is_leaf:
                    depths.add(depth)
                    for e in raw["entries"]:
                        geom = SDOGeometry.from_any(e["geom"])
                        if (
                            geom.sdo_gtype not in (2001, 2002, 2003)
                            or not geom.get_points()
                            or not all(math.isfinite(x) for p in geom.get_points() for x in p)
                        ):
                            raise ValueError("Invalid geometry")
                        node.entries.append(
                            _RTreeEntry(geom.mbr(), rid=decode(e["rid"]), geom=geom)
                        )
                        count += 1
                else:
                    if not raw["entries"]:
                        raise ValueError("Empty internal node")
                    for e in raw["entries"]:
                        child = unpack(e["child"], node, depth + 1)
                        node.entries.append(_RTreeEntry(child.compute_mbr(), child=child))
                return node

            tree.root = unpack(data["root"])
            if count != data["size"] or len(depths) != 1:
                raise ValueError("Invalid R-tree size or depth")
            tree.size = count
            if type(data["split_count"]) is not int or data["split_count"] < 0:
                raise ValueError("Invalid R-tree split count")
            tree.split_count = data["split_count"]
            tree.reinsert_count = data.get("reinsert_count", 0)
            tree.reinsert_events = data.get("reinsert_events", 0)
            tree.reinsertions_by_level = {
                int(k): v for k, v in data.get("reinsertions_by_level", {}).items()
            }
            if any(
                type(v) is not int or v < 0 for v in (tree.reinsert_count, tree.reinsert_events)
            ) or any(
                k < 0 or type(v) is not int or v < 0 for k, v in tree.reinsertions_by_level.items()
            ):
                raise ValueError("Invalid R* reinsertion counters")
            tree.validate()
            return tree
        except (KeyError, TypeError, IndexError, RecursionError) as exc:
            raise ValueError("Malformed R-tree snapshot") from exc
