"""Optional differential tests. Shapely is a test oracle, never a runtime backend."""

import math
import random
import unittest

try:
    from shapely.geometry import Polygon, LineString, Point, shape

    ORACLE = True
except ImportError:
    ORACLE = False

from geocoredb.spatial.gis_algorithms import sdo_buffer, geometry_distance, sdo_contains
from geocoredb.spatial.sdo_geometry import SDOGeometry as G
from geocoredb.spatial.topology import relate_matrix


@unittest.skipUnless(ORACLE, "Optional Shapely/GEOS differential oracle is not installed")
class DifferentialGeometryTests(unittest.TestCase):
    def test_random_buffers_against_independent_geos(self):
        rng = random.Random(12)
        tested = 0
        for i in range(160):
            if i % 2:
                source = LineString([(rng.uniform(-5, 5), rng.uniform(-5, 5)) for _ in range(4)])
            else:
                angles = sorted(rng.random() * 2 * math.pi for _ in range(8))
                source = Polygon(
                    [
                        (math.cos(a) * rng.uniform(3, 6), math.sin(a) * rng.uniform(3, 6))
                        for a in angles
                    ]
                )
                if not source.is_valid:
                    continue
            radius = rng.uniform(0.05, 0.6) * (1 if i % 3 else -1)
            if source.geom_type == "LineString":
                radius = abs(radius)
            expected = source.buffer(radius, quad_segs=16)
            if expected.is_empty or expected.geom_type != "Polygon":
                continue
            actual = shape(
                sdo_buffer(G.from_geojson(source.__geo_interface__, srid=3857), radius).to_geojson()
            )
            self.assertTrue(actual.is_valid)
            # Different polygonal discretizations of round joins have a small
            # bounded discrepancy; never assert bit-identical GEOS coordinates.
            error = actual.symmetric_difference(expected).area / max(1, expected.area)
            self.assertLess(error, 0.002, (i, error))
            tested += 1
        self.assertGreater(tested, 100)

    def test_nine_intersection_and_distance_random_pairs(self):
        rng = random.Random(13)
        shapes = []
        for i in range(100):
            angles = sorted(rng.random() * 2 * math.pi for _ in range(6))
            p = Polygon(
                [
                    (
                        math.cos(a) * rng.uniform(1, 3) + rng.randrange(3),
                        math.sin(a) * rng.uniform(1, 3),
                    )
                    for a in angles
                ]
            )
            if p.is_valid:
                shapes.append(p)
        shapes += [Point(rng.uniform(-3, 3), rng.uniform(-3, 3)) for _ in range(10)]
        shapes += [
            LineString([(rng.uniform(-3, 3), rng.uniform(-3, 3)) for _ in range(3)])
            for _ in range(10)
        ]
        shapes.append(
            Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], holes=[[(3, 3), (7, 3), (7, 7), (3, 7)]])
        )
        for _ in range(500):
            a, b = rng.choice(shapes), rng.choice(shapes)
            ga, gb = G.from_geojson(a.__geo_interface__), G.from_geojson(b.__geo_interface__)
            self.assertEqual(relate_matrix(ga, gb), a.relate(b))
            self.assertAlmostEqual(geometry_distance(ga, gb), a.distance(b), places=8)
            if ga.sdo_gtype == 2003:
                self.assertEqual(sdo_contains(ga, gb) == "TRUE", a.covers(b))
