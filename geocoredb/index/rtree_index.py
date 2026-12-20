"""空间 R-Tree 索引：Guttman 二次分裂 (Quadratic Split)、MBR 粗过滤与 KNN 分支限界搜索。"""

from __future__ import annotations

import heapq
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

    def __init__(self, max_entries: int = 8, min_entries: int = 3):
        self.max_entries = max(4, max_entries)
        self.min_entries = max(2, min(min_entries, self.max_entries // 2))
        self.root = _RTreeNode(is_leaf=True)
        self.size = 0
        self.split_count = 0

    def insert(self, geom_obj: Any, rid: Any) -> None:
        geom = SDOGeometry.from_any(geom_obj)
        mbr = geom.mbr()
        entry = _RTreeEntry(mbr=mbr, rid=rid, geom=geom)
        leaf = self._choose_leaf(self.root, mbr)
        leaf.entries.append(entry)
        self.size += 1

        if len(leaf.entries) > self.max_entries:
            self._split_and_adjust(leaf)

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
        g1, g2 = self._quadratic_split(node.entries)
        self.split_count += 1
        node.entries = g1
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
            self._split_and_adjust(parent)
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
        candidates: List[Any] = []
        visited_nodes = 0
        pruned_entries = 0

        stack = [self.root]
        while stack:
            node = stack.pop()
            visited_nodes += 1
            for e in node.entries:
                if e.mbr.intersects(q_mbr):
                    if node.is_leaf:
                        candidates.append(e.rid)
                    elif e.child is not None:
                        stack.append(e.child)
                else:
                    pruned_entries += 1

        total = max(1, self.size)
        pruning_ratio = round(max(0.0, 1.0 - len(candidates) / total), 4)
        return candidates, {
            "total_indexed": self.size,
            "candidates": len(candidates),
            "pruned_branches": pruned_entries,
            "visited_nodes": visited_nodes,
            "pruning_ratio": pruning_ratio,
            "pruning_ratio_pct": round(pruning_ratio * 100, 2),
        }

    def knn_search(self, target_pt: Tuple[float, float], k: int = 3) -> List[Dict[str, Any]]:
        """基于 Mindist 优先队列的 R-Tree 分支限界 KNN 最近邻检索。"""
        if self.size == 0 or k <= 0:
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
