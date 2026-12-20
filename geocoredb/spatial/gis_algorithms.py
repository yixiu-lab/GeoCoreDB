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
        if _point_on_segment(pt, a, b):
            return include_boundary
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
    if len_sq == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq
    t = max(0.0, min(1.0, t))
    proj_x = a[0] + t * dx
    proj_y = a[1] + t * dy
    return math.hypot(p[0] - proj_x, p[1] - proj_y)


def _edges(g):
    paths = g.get_rings() if g.sdo_gtype == 2003 else [g.get_points()]
    return [(a, b) for path in paths for a, b in zip(path, path[1:])]


def _surface_covers_point(g, p):
    rings = g.get_rings()
    if any(_point_on_segment(p, a, b) for ring in rings for a, b in zip(ring, ring[1:])):
        return True
    return point_in_polygon(p, rings[0], False) and not any(
        point_in_polygon(p, h, False) for h in rings[1:]
    )


def geometries_intersect(g1: SDOGeometry, g2: SDOGeometry) -> bool:
    """MBR reject, separate ring boundary tests, then containment (including holes)."""
    if not g1.mbr().intersects(g2.mbr()):
        return False
    p1, p2 = g1.get_points(), g2.get_points()
    if not p1 or not p2:
        return False
    e1, e2 = _edges(g1), _edges(g2)
    if g1.sdo_gtype == 2001 and g2.sdo_gtype == 2001:
        return math.dist(p1[0], p2[0]) <= EPS
    if g1.sdo_gtype == 2001 and any(_point_on_segment(p1[0], a, b) for a, b in e2):
        return True
    if g2.sdo_gtype == 2001 and any(_point_on_segment(p2[0], a, b) for a, b in e1):
        return True
    if any(segments_intersect(a, b, c, d) for a, b in e1 for c, d in e2):
        return True
    return (g1.sdo_gtype == 2003 and _surface_covers_point(g1, p2[0])) or (
        g2.sdo_gtype == 2003 and _surface_covers_point(g2, p1[0])
    )


def geometry_distance(g1: SDOGeometry, g2: SDOGeometry) -> float:
    """Exact planar point/segment minimum, after intersection/containment tests."""
    p1, p2 = g1.get_points(), g2.get_points()
    if not p1 or not p2:
        return float("inf")
    if geometries_intersect(g1, g2):
        return 0.0
    e1, e2 = _edges(g1), _edges(g2)
    distances = [point_to_segment_distance(p, a, b) for p in p1 for a, b in e2]
    distances.extend(point_to_segment_distance(p, a, b) for p in p2 for a, b in e1)
    return min(distances) if distances else math.dist(p1[0], p2[0])


def shoelace_area(ring: List[Point2D]) -> float:
    """鞋带公式 (Shoelace Formula) 计算简单多边形有向面积的绝对值。"""
    if len(ring) < 3:
        return 0.0
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    n = len(pts)
    if n < 3:
        return 0.0
    # Translate to a nearby origin before products to limit cancellation.
    ox, oy = pts[0]
    pts = [(x - ox, y - oy) for x, y in pts]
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

    ox, oy = pts[0]
    pts = [(x - ox, y - oy) for x, y in pts]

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
        return (ox + sum(p[0] for p in pts) / n, oy + sum(p[1] for p in pts) / n)
    factor = 1.0 / (3.0 * signed_area2)
    return (ox + cx * factor, oy + cy * factor)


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
    if g_poly.sdo_gtype != 2003 or not g_pt.get_points():
        return "FALSE"
    if not all(_surface_covers_point(g_poly, p) for p in g_pt.get_points()):
        return "FALSE"
    # Vertices alone are insufficient for concave polygons or polygon holes.
    from geocoredb.spatial.offset import _cuts

    for a, b in _edges(g_pt):
        params = {0.0, 1.0}
        for c, d in _edges(g_poly):
            params.update(_cuts(a, b, c, d))
        values = sorted(params)
        for lo, hi in zip(values, values[1:]):
            t = (lo + hi) / 2
            if not _surface_covers_point(
                g_poly, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            ):
                return "FALSE"
    if g_pt.sdo_gtype == 2003:
        for hole in g_poly.get_rings()[1:]:
            p = _ring_interior_point(hole)
            if _surface_covers_point(g_pt, p):
                return "FALSE"
    return "TRUE"


def sdo_relate(geom1: Any, geom2: Any, mask: str = "mask=ANYINTERACT") -> str:
    """兼容 Oracle SDO_RELATE(g1, g2, 'mask=INSIDE+COVEREDBY')。"""
    from geocoredb.spatial.topology import relate

    return relate(geom1, geom2, mask)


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
    if g.sdo_gtype == 2003 and len(g.sdo_elem_info or []) > 3:
        rings = g.get_rings()
        return shoelace_area(rings[0]) - sum(shoelace_area(r) for r in rings[1:])
    return shoelace_area(g.get_points())


def sdo_centroid(poly_geom: Any) -> SDOGeometry:
    g = SDOGeometry.from_any(poly_geom)
    if g.sdo_gtype == 2003:
        rings = g.get_rings()
        weights = [shoelace_area(r) * (1 if i == 0 else -1) for i, r in enumerate(rings)]
        area = math.fsum(weights)
        if area <= 0:
            raise ValueError("Polygon has no positive area")
        centers = [polygon_centroid(r) for r in rings]
        cx, cy = (
            math.fsum(p[axis] * w for p, w in zip(centers, weights)) / area for axis in (0, 1)
        )
    else:
        cx, cy = polygon_centroid(g.get_points())
    return SDOGeometry.point(cx, cy, srid=g.sdo_srid)


def _ring_interior_point(ring):
    ys = sorted(set(p[1] for p in ring))
    for low, high in zip(ys, ys[1:]):
        y = (low + high) / 2
        xs = sorted(
            a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            for a, b in zip(ring, ring[1:])
            if (a[1] > y) != (b[1] > y)
        )
        for left, right in zip(xs[::2], xs[1::2]):
            if right > left:
                return ((left + right) / 2, y)
    raise ValueError("Degenerate polygon ring")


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


# Extension algorithms use explicit coordinate conventions. Planar operations do
# not silently interpret longitude/latitude degrees as metres.
def _finite_points(points):
    result = []
    for point in points:
        if len(point) != 2:
            raise ValueError("Expected two-dimensional coordinates")
        p = (float(point[0]), float(point[1]))
        if not all(math.isfinite(v) for v in p):
            raise ValueError("Coordinates must be finite")
        result.append(p)
    return result


def haversine_distance(start, end, radius=6371008.8):
    """Great-circle distance in metres; inputs are (longitude, latitude) degrees.

    Uses the IUGG mean Earth radius by default. This is a spherical model,
    not an ellipsoidal geodesic. A custom positive radius changes output units.
    """
    a, b = _finite_points([start, end])
    radius = float(radius)
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("Sphere radius must be positive and finite")
    if any(abs(lon) > 180 or abs(lat) > 90 for lon, lat in (a, b)):
        raise ValueError("Longitude/latitude outside [-180,180]/[-90,90]")
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    if h > 0.99:
        # Haversine loses the small antipodal offset in 1-h. The equivalent
        # atan2 of spherical vector cross/dot products retains that offset.
        dl = lon2 - lon1
        sine = math.hypot(
            math.cos(lat2) * math.sin(dl),
            math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dl),
        )
        cosine = math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(dl)
        return radius * math.atan2(sine, cosine)
    return 2 * radius * math.atan2(math.sqrt(min(1, max(0, h))), math.sqrt(max(0, 1 - h)))


def douglas_peucker(points, tolerance):
    """Iterative planar Douglas-Peucker, preserving endpoints and input order.

    Tolerance has the same units as coordinates. This simplifies open lines;
    closed rings require topology-preserving polygon simplification instead.
    """
    pts = _finite_points(points)
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Tolerance must be finite and nonnegative")
    if len(pts) < 3:
        return pts
    if pts[0] == pts[-1]:
        raise ValueError("Douglas-Peucker accepts open lines, not polygon rings")
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        first, last = stack.pop()
        if last - first <= 1:
            continue
        farthest = max(
            range(first + 1, last),
            key=lambda i: point_to_segment_distance(pts[i], pts[first], pts[last]),
        )
        if point_to_segment_distance(pts[farthest], pts[first], pts[last]) > tolerance:
            keep.add(farthest)
            stack.extend([(first, farthest), (farthest, last)])
    return [pts[i] for i in sorted(keep)]


def voronoi_cells(sites, bounds, srid=4326):
    """Bounded planar Voronoi cells, in site order, clipped to an axis-aligned box.

    Half-plane intersection of perpendicular bisectors; O(n^2) clipping stages.
    Duplicate sites and sites outside the bounds are rejected (unambiguous owner).
    Returns real SDOGeometry(2003) cells, not an unbounded-edge approximation.
    """
    from geocoredb.spatial.sdo_geometry import BoundingBox

    pts = _finite_points(sites)
    box = bounds if isinstance(bounds, BoundingBox) else BoundingBox(*bounds)
    low, high = _finite_points([(box.min_x, box.min_y), (box.max_x, box.max_y)])
    if low[0] >= high[0] or low[1] >= high[1]:
        raise ValueError("Bounds must have positive width and height")
    if len(set(pts)) != len(pts):
        raise ValueError("Duplicate Voronoi sites")
    if any(not box.contains_point(*p) for p in pts):
        raise ValueError("Sites must lie inside clipping bounds")
    cells = []
    for p in pts:
        ring = [low, (high[0], low[1]), high, (low[0], high[1])]
        for q in pts:
            if q == p:
                continue
            # Translate origin to p to reduce cancellation for large coordinates.
            nx, ny = q[0] - p[0], q[1] - p[1]
            rhs = (nx * nx + ny * ny) / 2

            def signed(v):
                return nx * (v[0] - p[0]) + ny * (v[1] - p[1]) - rhs

            clipped = []
            for a, b in zip(ring, ring[1:] + ring[:1]):
                da, db = signed(a), signed(b)
                if da <= 0:
                    clipped.append(a)
                if (da <= 0) != (db <= 0):
                    t = da / (da - db)
                    clipped.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            ring = clipped
            if not ring:
                break
        cells.append(SDOGeometry.polygon(ring, srid=srid))
    return cells


def sdo_haversine_distance(geom1, geom2):
    """Point-to-point great-circle distance in metres for SRID 4326 only."""
    a, b = SDOGeometry.from_any(geom1), SDOGeometry.from_any(geom2)
    if any(g.sdo_gtype != 2001 or g.sdo_srid != 4326 for g in (a, b)):
        raise ValueError("Haversine requires SRID 4326 point geometries")
    return haversine_distance(a.get_points()[0], b.get_points()[0])


def sdo_simplify(geom, tolerance):
    """Simplify a planar line with Douglas-Peucker, preserving SRID."""
    g = SDOGeometry.from_any(geom)
    if g.sdo_gtype != 2002:
        raise ValueError("SDO_SIMPLIFY supports line strings only")
    return SDOGeometry.linestring(douglas_peucker(g.get_points(), tolerance), srid=g.sdo_srid)


def sdo_buffer(geom, distance, quad_segs=16):
    """Self-implemented planar Minkowski buffer; see spatial/offset.py."""
    from geocoredb.spatial.offset import round_buffer

    return round_buffer(geom, distance, quad_segs)
