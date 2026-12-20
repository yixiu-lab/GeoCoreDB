"""自主计算几何算法库：射线法、跨立排斥相交、欧氏距离、鞋带面积/质心、Andrew 单调链凸包。"""

from __future__ import annotations

import math
from typing import Any, List, Tuple

from geocoredb.spatial.sdo_geometry import SDOGeometry

Point2D = Tuple[float, float]
EPS = 1e-10


def _cross(o: Point2D, a: Point2D, b: Point2D) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _point_on_segment(p: Point2D, a: Point2D, b: Point2D) -> bool:
    if abs(_cross(a, b, p)) > EPS:
        return False
    return (
        min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
        and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS
    )


def point_in_polygon(pt: Point2D, ring: List[Point2D], include_boundary: bool = True) -> bool:
    """射线法 (Ray-Casting) 判断点是否在多边形内部或边界上。"""
    if len(ring) < 3:
        return False
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        a = ring[i]
        b = ring[(i + 1) % n]
        if include_boundary and _point_on_segment(pt, a, b):
            return True
        if (a[1] > y) != (b[1] > y):
            x_intersect = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < x_intersect:
                inside = not inside
    return inside


def segments_intersect(a1: Point2D, a2: Point2D, b1: Point2D, b2: Point2D) -> bool:
    """MBR 快速排斥实验 + 矢量跨立实验判断两线段是否相交。"""
    # Step 1: 快速排斥实验
    if (
        max(a1[0], a2[0]) < min(b1[0], b2[0]) - EPS
        or max(b1[0], b2[0]) < min(a1[0], a2[0]) - EPS
        or max(a1[1], a2[1]) < min(b1[1], b2[1]) - EPS
        or max(b1[1], b2[1]) < min(a1[1], a2[1]) - EPS
    ):
        return False

    # Step 2: 跨立实验
    c1 = _cross(a1, a2, b1)
    c2 = _cross(a1, a2, b2)
    c3 = _cross(b1, b2, a1)
    c4 = _cross(b1, b2, a2)

    if (c1 * c2 <= EPS) and (c3 * c4 <= EPS):
        return True
    return False


def point_to_segment_distance(p: Point2D, a: Point2D, b: Point2D) -> float:
    """计算点 p 到线段 ab 的最短欧氏距离。"""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    len_sq = dx * dx + dy * dy
    if len_sq <= EPS:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq
    t = max(0.0, min(1.0, t))
    proj_x = a[0] + t * dx
    proj_y = a[1] + t * dy
    return math.hypot(p[0] - proj_x, p[1] - proj_y)


def geometries_intersect(g1: SDOGeometry, g2: SDOGeometry) -> bool:
    """判断两个 SDOGeometry 是否相交（MBR 粗过滤 + 精确几何验算）。"""
    if not g1.mbr().intersects(g2.mbr()):
        return False

    pts1 = g1.get_points()
    pts2 = g2.get_points()
    if not pts1 or not pts2:
        return False

    t1, t2 = g1.sdo_gtype, g2.sdo_gtype

    if t1 == 2001 and t2 == 2001:
        return math.hypot(pts1[0][0] - pts2[0][0], pts1[0][1] - pts2[0][1]) <= EPS

    if t1 == 2001 and t2 == 2003:
        return point_in_polygon(pts1[0], pts2, include_boundary=True)
    if t1 == 2003 and t2 == 2001:
        return point_in_polygon(pts2[0], pts1, include_boundary=True)

    if t1 == 2001 and t2 == 2002:
        return any(_point_on_segment(pts1[0], pts2[i], pts2[i + 1]) for i in range(len(pts2) - 1))
    if t1 == 2002 and t2 == 2001:
        return any(_point_on_segment(pts2[0], pts1[i], pts1[i + 1]) for i in range(len(pts1) - 1))

    # 线段集相交判断
    edges1 = [(pts1[i], pts1[i + 1]) for i in range(len(pts1) - 1)]
    edges2 = [(pts2[i], pts2[i + 1]) for i in range(len(pts2) - 1)]
    for a1, a2 in edges1:
        for b1, b2 in edges2:
            if segments_intersect(a1, a2, b1, b2):
                return True

    # 包含情况（一方完全在另一方多边形内部）
    if t1 == 2003 and point_in_polygon(pts2[0], pts1, include_boundary=True):
        return True
    if t2 == 2003 and point_in_polygon(pts1[0], pts2, include_boundary=True):
        return True
    return False


def geometry_distance(g1: SDOGeometry, g2: SDOGeometry) -> float:
    """计算两几何体之间的最短欧氏距离（内部包含返回 0.0）。"""
    pts1 = g1.get_points()
    pts2 = g2.get_points()
    if not pts1 or not pts2:
        return float("inf")

    if geometries_intersect(g1, g2):
        return 0.0

    min_d = float("inf")
    if g1.sdo_gtype == 2001 and g2.sdo_gtype == 2001:
        return math.hypot(pts1[0][0] - pts2[0][0], pts1[0][1] - pts2[0][1])

    # 点到多边形/折线边最短距离
    if len(pts1) == 1 and len(pts2) >= 2:
        p = pts1[0]
        for i in range(len(pts2) - 1):
            min_d = min(min_d, point_to_segment_distance(p, pts2[i], pts2[i + 1]))
        return min_d
    if len(pts2) == 1 and len(pts1) >= 2:
        p = pts2[0]
        for i in range(len(pts1) - 1):
            min_d = min(min_d, point_to_segment_distance(p, pts1[i], pts1[i + 1]))
        return min_d

    # 一般折线/多边形边对边距离近似（端点到对边）
    for p in pts1:
        for i in range(len(pts2) - 1):
            min_d = min(min_d, point_to_segment_distance(p, pts2[i], pts2[i + 1]))
    for p in pts2:
        for i in range(len(pts1) - 1):
            min_d = min(min_d, point_to_segment_distance(p, pts1[i], pts1[i + 1]))
    return min_d


def shoelace_area(ring: List[Point2D]) -> float:
    """鞋带公式 (Shoelace Formula) 计算简单多边形有向面积的绝对值。"""
    if len(ring) < 3:
        return 0.0
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def polygon_centroid(ring: List[Point2D]) -> Point2D:
    """基于鞋带公式计算简单多边形的几何质心。"""
    pts = ring[:-1] if ring and ring[0] == ring[-1] else ring
    n = len(pts)
    if n == 0:
        return (0.0, 0.0)
    if n < 3:
        return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)

    signed_area2 = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        cross_term = x1 * y2 - x2 * y1
        signed_area2 += cross_term
        cx += (x1 + x2) * cross_term
        cy += (y1 + y2) * cross_term

    if abs(signed_area2) <= EPS:
        return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)
    factor = 1.0 / (3.0 * signed_area2)
    return (cx * factor, cy * factor)


def andrew_convex_hull(points: List[Point2D]) -> List[Point2D]:
    """Andrew 单调链算法生成平面点集的最小凸包（逆时针闭合环）。"""
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) <= 2:
        return pts

    lower: List[Point2D] = []
    for p in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)

    upper: List[Point2D] = []
    for p in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)

    hull = lower[:-1] + upper[:-1]
    if hull:
        hull.append(hull[0])
    return hull


# --- Oracle Spatial SDO_* 与 ST_* 统一函数接口 ---
def sdo_contains(poly_geom: Any, pt_geom: Any) -> str:
    """判断 poly_geom 是否包含 pt_geom，返回 'TRUE' 或 'FALSE'。"""
    g_poly = SDOGeometry.from_any(poly_geom)
    g_pt = SDOGeometry.from_any(pt_geom)
    if not g_poly.mbr().intersects(g_pt.mbr()):
        return "FALSE"
    pts_pt = g_pt.get_points()
    pts_poly = g_poly.get_points()
    if not pts_pt or not pts_poly:
        return "FALSE"
    ok = all(point_in_polygon(p, pts_poly, include_boundary=True) for p in pts_pt)
    return "TRUE" if ok else "FALSE"


def sdo_relate(geom1: Any, geom2: Any, mask: str = "mask=ANYINTERACT") -> str:
    """兼容 Oracle SDO_RELATE(g1, g2, 'mask=INSIDE+COVEREDBY')。"""
    g1 = SDOGeometry.from_any(geom1)
    g2 = SDOGeometry.from_any(geom2)
    m = mask.upper()
    if "INSIDE" in m or "COVEREDBY" in m:
        return sdo_contains(g2, g1)
    if "CONTAINS" in m or "COVERS" in m:
        return sdo_contains(g1, g2)
    return "TRUE" if geometries_intersect(g1, g2) else "FALSE"


def sdo_intersects(geom1: Any, geom2: Any) -> str:
    g1 = SDOGeometry.from_any(geom1)
    g2 = SDOGeometry.from_any(geom2)
    return "TRUE" if geometries_intersect(g1, g2) else "FALSE"


def sdo_distance(geom1: Any, geom2: Any) -> float:
    g1 = SDOGeometry.from_any(geom1)
    g2 = SDOGeometry.from_any(geom2)
    return geometry_distance(g1, g2)


def sdo_within_distance(geom1: Any, geom2: Any, radius: float) -> str:
    dist = sdo_distance(geom1, geom2)
    return "TRUE" if dist <= float(radius) + EPS else "FALSE"


def sdo_area(poly_geom: Any) -> float:
    g = SDOGeometry.from_any(poly_geom)
    return shoelace_area(g.get_points())


def sdo_centroid(poly_geom: Any) -> SDOGeometry:
    g = SDOGeometry.from_any(poly_geom)
    cx, cy = polygon_centroid(g.get_points())
    return SDOGeometry.point(cx, cy, srid=g.sdo_srid)


def sdo_convex_hull(points_or_geoms: List[Any]) -> SDOGeometry:
    pts: List[Point2D] = []
    for item in points_or_geoms:
        if isinstance(item, (tuple, list)) and len(item) >= 2 and isinstance(item[0], (int, float)):
            pts.append((float(item[0]), float(item[1])))
        else:
            g = SDOGeometry.from_any(item)
            pts.extend(g.get_points())
    hull = andrew_convex_hull(pts)
    return SDOGeometry.polygon(hull)
