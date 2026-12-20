"""Educational planar round buffer by Minkowski primitives + boundary arrangement.

No GEOS/Shapely call is used. Segment rectangles and regular vertex discs form
the boundary tube. Splitting all intersecting edges and classifying both sides
extracts its union with a polygon (dilation), or subtraction (erosion). The
result is stitched into oriented exterior/hole rings. Complexity is O(E^2)
worst case; a sweep on edge bounding boxes avoids disjoint pairs. Coordinates
are normalized before predicates. Ambiguous/unrepresentable results raise,
rather than being returned as malformed SDO_GEOMETRY(2003).
"""

import math
from collections import defaultdict

from geocoredb.spatial.sdo_geometry import SDOGeometry

EPS = 1e-11
GRID = 1e-10


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _area(ring):
    return sum(_cross(a, b) for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def _inside(p, ring):
    result = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                result = not result
    return result


def _box(ring):
    return (
        min(p[0] for p in ring),
        min(p[1] for p in ring),
        max(p[0] for p in ring),
        max(p[1] for p in ring),
    )


def _cuts(a, b, c, d):
    """Parameters along AB at proper intersections, endpoint touches and overlaps."""
    r, s = _sub(b, a), _sub(d, c)
    den = _cross(r, s)
    ca = _sub(c, a)
    if abs(den) > EPS * max(math.hypot(*r) * math.hypot(*s), EPS):
        t, u = _cross(ca, s) / den, _cross(ca, r) / den
        return [max(0.0, min(1.0, t))] if -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS else []
    if abs(_cross(ca, r)) > EPS * max(math.hypot(*r), EPS):
        return []
    length = r[0] * r[0] + r[1] * r[1]
    if length <= EPS * EPS:
        return []
    values = [sum(x * y for x, y in zip(_sub(p, a), r)) / length for p in (c, d)]
    return [max(0.0, min(1.0, t)) for t in values if -EPS <= t <= 1 + EPS]


def _simple(rings):
    """Validate simple rings and nonintersecting, properly contained holes."""
    edges = [
        (a, b, i, j, len(r))
        for i, r in enumerate(rings)
        for j, (a, b) in enumerate(zip(r, r[1:] + r[:1]))
    ]
    for a, b, i, j, n in edges:
        if math.dist(a, b) <= GRID or abs(_area(rings[i])) <= GRID * GRID:
            raise ValueError("Degenerate polygon boundary")
        for c, d, k, l, m in edges:
            if (k, l) <= (i, j) or (i == k and ((j - l) % n in (1, n - 1))):
                continue
            if _cuts(a, b, c, d):
                raise ValueError("Self-intersecting or touching polygon rings")
    for i, hole in enumerate(rings[1:], 1):
        if not _inside(hole[0], rings[0]) or any(
            _inside(hole[0], r) or _inside(r[0], hole) for r in rings[1:i]
        ):
            raise ValueError("Polygon holes must be disjoint and inside the exterior")


def round_buffer(geometry, distance, quad_segs=16):
    """Return one polygon, with holes; reject empty/multipart/unstable outputs.

    Circular discs use 4*quad_segs chords. Their radial deficit is at most
    abs(distance)*(1-cos(pi/(4*quad_segs))). This is a finite-precision planar
    algorithm, not an arbitrary-precision overlay or a spherical buffer.
    """
    g = SDOGeometry.from_any(geometry)
    distance = float(distance)
    if not math.isfinite(distance):
        raise ValueError("Buffer distance must be finite")
    if type(quad_segs) is not int or not 1 <= quad_segs <= 256:
        raise ValueError("quad_segs must be an integer from 1 to 256")
    if g.sdo_srid == 4326:
        raise ValueError("Planar SDO_BUFFER requires projected coordinates; SRID 4326 uses degrees")
    points = g.get_points()
    if (
        g.sdo_gtype not in (2001, 2002, 2003)
        or not points
        or not all(math.isfinite(v) for p in points for v in p)
    ):
        raise ValueError("Buffer requires a nonempty finite point, line or polygon")
    if (g.sdo_gtype == 2001 and len(points) != 1) or (g.sdo_gtype == 2002 and len(points) < 2):
        raise ValueError("Invalid point/line vertex count")
    if g.sdo_gtype != 2003 and distance <= 0:
        raise ValueError("Buffer is empty for nonpositive point/line distance")
    if len(points) > 256:
        raise ValueError("Educational arrangement buffer supports at most 256 source vertices")
    bounds = _box(points)
    origin = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    scale = max(bounds[2] - bounds[0], bounds[3] - bounds[1], abs(distance))
    if not scale:
        raise ValueError("Degenerate buffer source")

    def normalize(p):
        return (p[0] - origin[0]) / scale, (p[1] - origin[1]) / scale

    def restore(p):
        return p[0] * scale + origin[0], p[1] * scale + origin[1]

    radius = abs(distance) / scale
    if distance and radius < GRID * 100:
        raise ValueError("Buffer distance is below the source's numerical resolution")
    rings = (
        [[normalize(p) for p in ring[:-1]] for ring in g.get_rings()] if g.sdo_gtype == 2003 else []
    )
    if rings:
        _simple(rings)
    if not distance:
        return SDOGeometry.from_geojson(g.to_geojson(), srid=g.sdo_srid)
    line = []
    for p in points:
        p = normalize(p)
        if not line or p != line[-1]:
            line.append(p)
    paths = rings if rings else [line]
    primitives = []
    for path in paths:
        for x, y in path:
            primitives.append(
                [
                    (
                        x + radius * math.cos(2 * math.pi * i / (4 * quad_segs)),
                        y + radius * math.sin(2 * math.pi * i / (4 * quad_segs)),
                    )
                    for i in range(4 * quad_segs)
                ]
            )
        pairs = list(zip(path, path[1:] + path[:1])) if rings else list(zip(path, path[1:]))
        for a, b in pairs:
            dx, dy = _sub(b, a)
            length = math.hypot(dx, dy)
            nx, ny = -dy / length * radius, dx / length * radius
            primitives.append(
                [
                    (a[0] + nx, a[1] + ny),
                    (a[0] - nx, a[1] - ny),
                    (b[0] - nx, b[1] - ny),
                    (b[0] + nx, b[1] + ny),
                ]
            )
    boxes = [_box(p) for p in primitives]

    def covered(p):
        tube = any(
            box[0] - EPS <= p[0] <= box[2] + EPS
            and box[1] - EPS <= p[1] <= box[3] + EPS
            and _inside(p, ring)
            for box, ring in zip(boxes, primitives)
        )
        source = bool(rings) and _inside(p, rings[0]) and not any(_inside(p, h) for h in rings[1:])
        return (source or tube) if distance > 0 else (source and not tube)

    candidates = primitives + rings
    edges = [(a, b) for ring in candidates for a, b in zip(ring, ring[1:] + ring[:1])]
    if len(edges) > 18000:
        raise ValueError("Buffer arrangement exceeds the 18000-edge work limit")
    cuts = [{0.0, 1.0} for _ in edges]
    edge_boxes = [_box(e) for e in edges]
    active = []
    for i in sorted(range(len(edges)), key=lambda i: edge_boxes[i][0]):
        box = edge_boxes[i]
        active = [j for j in active if edge_boxes[j][2] + EPS >= box[0]]
        for j in active:
            other = edge_boxes[j]
            if other[3] + EPS < box[1] or box[3] + EPS < other[1]:
                continue
            a, b = edges[i]
            c, d = edges[j]
            cuts[i].update(_cuts(a, b, c, d))
            cuts[j].update(_cuts(c, d, a, b))
        active.append(i)
    boundary = set()

    def snap(p):
        return round(p[0] / GRID), round(p[1] / GRID)

    for (a, b), parameters in zip(edges, cuts):
        values = sorted(parameters)
        for t, u in zip(values, values[1:]):
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            q = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
            length = math.dist(p, q)
            if length < GRID * 2:
                continue
            delta = min(1e-7, length * 1e-4, radius * 1e-4)
            dx, dy = (q[0] - p[0]) / length * delta, (q[1] - p[1]) / length * delta
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            left, right = covered((mid[0] - dy, mid[1] + dx)), covered((mid[0] + dy, mid[1] - dx))
            if left != right:
                start, end = (snap(p), snap(q)) if left else (snap(q), snap(p))
                if start != end:
                    boundary.add((start, end))
    outgoing = defaultdict(set)
    for a, b in boundary:
        outgoing[a].add(b)
    output = []
    while boundary:
        start, end = min(boundary)
        ring = [start]
        a, b = start, end
        while True:
            boundary.remove((a, b))
            outgoing[a].remove(b)
            if b == start:
                break
            ring.append(b)
            options = outgoing[b]
            if not options:
                raise ValueError(
                    "Buffer boundary is numerically unstable; increase source separation"
                )
            reverse = math.atan2(a[1] - b[1], a[0] - b[0])
            c = min(
                options,
                key=lambda p: (reverse - math.atan2(p[1] - b[1], p[0] - b[0])) % (2 * math.pi),
            )
            a, b = b, c
        coordinates = [(x * GRID, y * GRID) for x, y in ring]
        if abs(_area(coordinates)) > GRID * GRID:
            output.append(coordinates)
    exteriors = [r for r in output if _area(r) > 0]
    holes = [r for r in output if _area(r) < 0]
    if not exteriors:
        raise ValueError("Buffer is empty (distance may erode the whole geometry)")
    if len(exteriors) != 1:
        raise ValueError("Multipart buffer cannot be represented as SDO_GEOMETRY(2003)")
    ordered = [exteriors[0]] + holes
    for hole in holes:
        if not _inside(hole[0], ordered[0]):
            raise ValueError("Buffer hole is not inside the exterior")
    coords = [[restore(p) for p in ring + [ring[0]]] for ring in ordered]
    return SDOGeometry.from_geojson({"type": "Polygon", "coordinates": coords}, srid=g.sdo_srid)
