"""自主四叉树 (QuadTree) 空间索引：与 R-Tree 形成空间划分 vs 数据划分对照实验。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry


@dataclass
class _QuadNode:
    bounds: BoundingBox
    depth: int
    entries: List[Tuple[BoundingBox, Any]] = field(default_factory=list)
    children: Optional[List[_QuadNode]] = None  # [SW, SE, NW, NE]


class QuadTreeIndex:
    """二维点/矩形四叉树空间索引，支持自适应四分分裂与窗口剪枝检索。"""

    def __init__(
        self,
        bounds: BoundingBox = BoundingBox(73.0, 3.0, 135.0, 54.0),
        capacity: int = 4,
        max_depth: int = 12,
    ):
        self.bounds = bounds
        self.capacity = max(1, capacity)
        self.max_depth = max_depth
        self.root = _QuadNode(bounds=bounds, depth=0)
        self.size = 0
        self.split_count = 0

    def _subdivide(self, node: _QuadNode) -> None:
        b = node.bounds
        mx = (b.min_x + b.max_x) * 0.5
        my = (b.min_y + b.max_y) * 0.5
        d = node.depth + 1
        node.children = [
            _QuadNode(BoundingBox(b.min_x, b.min_y, mx, my), d),  # SW
            _QuadNode(BoundingBox(mx, b.min_y, b.max_x, my), d),  # SE
            _QuadNode(BoundingBox(b.min_x, my, mx, b.max_y), d),  # NW
            _QuadNode(BoundingBox(mx, my, b.max_x, b.max_y), d),  # NE
        ]
        self.split_count += 1

        # 将完全落入单个子象限的条目下推，跨边界条目保留在父节点
        stay: List[Tuple[BoundingBox, Any]] = []
        for mbr, rid in node.entries:
            placed = False
            for ch in node.children:
                if (
                    ch.bounds.min_x <= mbr.min_x
                    and mbr.max_x <= ch.bounds.max_x
                    and ch.bounds.min_y <= mbr.min_y
                    and mbr.max_y <= ch.bounds.max_y
                ):
                    ch.entries.append((mbr, rid))
                    placed = True
                    break
            if not placed:
                stay.append((mbr, rid))
        node.entries = stay

    def insert(self, geom_obj: Any, rid: Any) -> None:
        mbr = geom_obj if isinstance(geom_obj, BoundingBox) else SDOGeometry.from_any(geom_obj).mbr()
        self._insert_node(self.root, mbr, rid)
        self.size += 1

    def _insert_node(self, node: _QuadNode, mbr: BoundingBox, rid: Any) -> None:
        if node.children is not None:
            for ch in node.children:
                if (
                    ch.bounds.min_x <= mbr.min_x
                    and mbr.max_x <= ch.bounds.max_x
                    and ch.bounds.min_y <= mbr.min_y
                    and mbr.max_y <= ch.bounds.max_y
                ):
                    self._insert_node(ch, mbr, rid)
                    return
            node.entries.append((mbr, rid))
            return

        node.entries.append((mbr, rid))
        if len(node.entries) > self.capacity and node.depth < self.max_depth:
            self._subdivide(node)

    def range_query(self, query_geom: Any) -> Tuple[List[Any], Dict[str, Any]]:
        q_mbr = query_geom if isinstance(query_geom, BoundingBox) else SDOGeometry.from_any(query_geom).mbr()
        candidates: List[Any] = []
        visited_nodes = 0
        pruned_quads = 0

        stack = [self.root]
        while stack:
            node = stack.pop()
            visited_nodes += 1
            for mbr, rid in node.entries:
                if mbr.intersects(q_mbr):
                    candidates.append(rid)
            if node.children is not None:
                for ch in node.children:
                    if ch.bounds.intersects(q_mbr):
                        stack.append(ch)
                    else:
                        pruned_quads += 1

        total = max(1, self.size)
        pruning_ratio = round(max(0.0, 1.0 - len(candidates) / total), 4)
        return candidates, {
            "index_type": "QUADTREE",
            "total_indexed": self.size,
            "candidates": len(candidates),
            "visited_nodes": visited_nodes,
            "pruned_quads": pruned_quads,
            "pruning_ratio": pruning_ratio,
            "pruning_ratio_pct": round(pruning_ratio * 100, 2),
        }
