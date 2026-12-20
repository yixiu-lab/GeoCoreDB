"""Planar nine-intersection matrix by boundary arrangement sampling.

Each input is one finite simple point/line/polygon (with disjoint holes).
Split segments at intersections, classify vertices and open subsegments,
then sample the two adjacent faces. This records 0/1/2 dimensional cells of
I/B/E x I/B/E. Floating-point predicates use normalized coordinates and the
existing EPS convention; this is a teaching kernel, not an exact CAD overlay.
"""

import math
import re

from geocoredb.spatial.sdo_geometry import SDOGeometry


def relate_matrix(first, second):
    from geocoredb.spatial.gis_algorithms import (
        _edges,
        _surface_covers_point,
        _point_on_segment,
        point_to_segment_distance,
    )
    from geocoredb.spatial.offset import _cuts

    inputs = [SDOGeometry.from_any(g) for g in (first, second)]
    points = [p for g in inputs for p in g.get_points()]
    if not points or any(
        not g.get_points() or g.sdo_gtype not in (2001, 2002, 2003) for g in inputs
    ):
        raise ValueError("Topology requires nonempty point, line or polygon geometries")
    if any(not math.isfinite(v) for p in points for v in p):
        raise ValueError("Topology coordinates must be finite")
    low = [min(p[i] for p in points) for i in (0, 1)]
    scale = max(max(p[i] for p in points) - low[i] for i in (0, 1)) or 1.0

    def convert(g):
        def p(v):
            return ((v[0] - low[0]) / scale, (v[1] - low[1]) / scale)

        if g.sdo_gtype == 2001:
            return SDOGeometry.point(*p(g.get_points()[0]))
        if g.sdo_gtype == 2002:
            return SDOGeometry.linestring([p(v) for v in g.get_points()])
        return SDOGeometry.from_geojson(
            {"type": "Polygon", "coordinates": [[p(v) for v in r] for r in g.get_rings()]}
        )

    a, b = map(convert, inputs)
    edges = _edges(a) + _edges(b)
    if len(edges) > 2048:
        raise ValueError("Nine-intersection arrangement supports at most 2048 segments")

    def location(g, p):
        pts = g.get_points()
        if g.sdo_gtype == 2001:
            return 0 if math.dist(pts[0], p) <= 1e-10 else 2
        if g.sdo_gtype == 2002:
            if pts[0] != pts[-1] and (
                math.dist(p, pts[0]) <= 1e-10 or math.dist(p, pts[-1]) <= 1e-10
            ):
                return 1
            return 0 if any(_point_on_segment(p, x, y) for x, y in _edges(g)) else 2
        if any(_point_on_segment(p, x, y) for x, y in _edges(g)):
            return 1
        return 0 if _surface_covers_point(g, p) else 2

    matrix = [-1] * 9
    matrix[8] = 2

    def update(p, dimension):
        i, j = location(a, p), location(b, p)
        if dimension == 2 and (i == 1 or j == 1):
            return
        matrix[3 * i + j] = max(matrix[3 * i + j], dimension)

    for p in a.get_points() + b.get_points():
        update(p, 0)
    for start, end in edges:
        values = {0.0, 1.0}
        for c, d in edges:
            values.update(_cuts(start, end, c, d))
        for g in (a, b):
            if g.sdo_gtype == 2001 and _point_on_segment(g.get_points()[0], start, end):
                dx, dy = end[0] - start[0], end[1] - start[1]
                if dx or dy:
                    p = g.get_points()[0]
                    values.add(
                        ((p[0] - start[0]) * dx + (p[1] - start[1]) * dy) / (dx * dx + dy * dy)
                    )
        values = sorted(values)

        def point(t):
            return (start[0] + t * (end[0] - start[0]), start[1] + t * (end[1] - start[1]))

        for t in values:
            update(point(t), 0)
        for lo, hi in zip(values, values[1:]):
            p, q = point(lo), point(hi)
            length = math.dist(p, q)
            if length <= 1e-10:
                continue
            mid = point((lo + hi) / 2)
            update(mid, 1)
            delta = min(1e-7, length * 1e-5)
            for c, d in edges:
                gap = point_to_segment_distance(mid, c, d)
                if gap > 1e-10:
                    delta = min(delta, gap / 4)
            nx, ny = -(q[1] - p[1]) / length * delta, (q[0] - p[0]) / length * delta
            for sign in (-1, 1):
                update((mid[0] + sign * nx, mid[1] + sign * ny), 2)
    return "".join("F" if v < 0 else str(v) for v in matrix)


def relate(first, second, mask="mask=ANYINTERACT"):
    matrix = relate_matrix(first, second)
    m = [-1 if v == "F" else int(v) for v in matrix]
    interact = any(m[i] >= 0 for i in (0, 1, 3, 4))
    covers = m[6] < 0 and m[7] < 0 and interact
    covered = m[2] < 0 and m[5] < 0 and interact
    equal = covers and covered
    contains = covers and m[3] < 0 and m[4] < 0 and not equal
    inside = covered and m[1] < 0 and m[4] < 0 and not equal
    flags = {
        "ANYINTERACT": interact,
        "DISJOINT": not interact,
        "EQUAL": equal,
        "CONTAINS": contains,
        "INSIDE": inside,
        "COVERS": covers and not contains and not equal,
        "COVEREDBY": covered and not inside and not equal,
        "TOUCH": m[0] < 0 and any(m[i] >= 0 for i in (1, 3, 4)),
        "ON": m[0] < 0 and m[2] < 0 and m[3] < 0 and m[5] < 0 and any(m[i] >= 0 for i in (1, 4)),
        "OVERLAPBDYINTERSECT": m[0] >= 0 and m[4] >= 0 and not covers and not covered,
        "OVERLAPBDYDISJOINT": m[0] >= 0 and m[4] < 0 and not covers and not covered,
    }
    match = re.search(r"MASK\s*=\s*([A-Z_+]+)", mask.upper())
    tokens = (match.group(1) if match else mask.upper()).split("+")
    if not tokens or any(token not in flags for token in tokens):
        raise ValueError("Unsupported SDO_RELATE mask")
    return "TRUE" if any(flags[token] for token in tokens) else "FALSE"
