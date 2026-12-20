import math
import unittest
from geocoredb.spatial.gis_algorithms import (
    haversine_distance,
    douglas_peucker,
    voronoi_cells,
    sdo_buffer,
    sdo_area,
    sdo_contains,
    sdo_distance,
)
from geocoredb.spatial.sdo_geometry import SDOGeometry as G


class SpatialExtensionTests(unittest.TestCase):
    def test_haversine(self):
        self.assertAlmostEqual(haversine_distance((0, 0), (1, 0)), 111195.0802, places=3)
        self.assertEqual(haversine_distance((1, 2), (1, 2)), 0)
        self.assertAlmostEqual(haversine_distance((179, 0), (-179, 0)), 222390.1605, places=3)
        self.assertAlmostEqual(haversine_distance((0, 90), (123, 90)), 0, places=6)
        self.assertAlmostEqual(haversine_distance((0, 0), (180, 0)), math.pi * 6371008.8)
        for a in [(181, 0), (0, 91), (float("nan"), 0)]:
            with self.assertRaises(ValueError):
                haversine_distance(a, (0, 0))

    def test_simplify(self):
        pts = [(0, 0), (1, 0.1), (2, 0), (3, 3)]
        self.assertEqual(douglas_peucker(pts, 0.2), [(0.0, 0.0), (2.0, 0.0), (3.0, 3.0)])
        self.assertEqual(douglas_peucker([], 0), [])
        for tol in [-1, float("inf")]:
            with self.assertRaises(ValueError):
                douglas_peucker(pts, tol)
        line = [(i, i % 2 * 0.01) for i in range(5000)]
        self.assertEqual(len(douglas_peucker(line, 0.1)), 2)

    def test_voronoi(self):
        sites = [(2, 5), (8, 5), (5, 8)]
        cells = voronoi_cells(sites, (0, 0, 10, 10))
        self.assertAlmostEqual(sum(sdo_area(c) for c in cells), 100)
        for site, cell in zip(sites, cells):
            self.assertEqual(sdo_contains(cell, G.point(*site)), "TRUE")
        for site, cell in zip(sites, cells):
            for vertex in cell.get_points():
                own = math.dist(vertex, site)
                self.assertTrue(all(own <= math.dist(vertex, other) + 1e-9 for other in sites))
        self.assertEqual(voronoi_cells([], (0, 0, 1, 1)), [])
        for sites in [[(1, 1), (1, 1)], [(-1, 0)]]:
            with self.assertRaises(ValueError):
                voronoi_cells(sites, (0, 0, 2, 2))

    def test_buffer(self):
        circle = sdo_buffer(G.point(0, 0, srid=3857), 10, 64)
        self.assertEqual(circle.sdo_gtype, 2003)
        self.assertAlmostEqual(sdo_area(circle), math.pi * 100, delta=0.04)
        self.assertEqual(circle.sdo_srid, 3857)
        capsule = sdo_buffer(G.linestring([(0, 0), (10, 0)], srid=3857), 1, 64)
        self.assertAlmostEqual(sdo_area(capsule), 20 + math.pi, delta=0.001)
        concave = G.polygon([(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)], srid=3857)
        self.assertGreater(sdo_area(sdo_buffer(concave, 0.2)), sdo_area(concave))
        donut = G.from_geojson(
            {
                "type": "Polygon",
                "coordinates": [
                    [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)],
                    [(3, 3), (3, 7), (7, 7), (7, 3), (3, 3)],
                ],
            },
            srid=3857,
        )
        result = sdo_buffer(donut, 0.5)
        self.assertEqual(len(result.get_rings()), 2)
        self.assertEqual(sdo_contains(result, G.point(5, 5, srid=3857)), "FALSE")
        self.assertAlmostEqual(sdo_distance(result, G.point(5, 5, srid=3857)), 1.5)
        self.assertEqual(G.from_bytes(result.to_bytes()).to_geojson(), result.to_geojson())
        self.assertEqual(G.from_wkt(result.to_wkt(), srid=3857).to_geojson(), result.to_geojson())
        dumbbell = G.polygon(
            [
                (0, 0),
                (2, 0),
                (2, 0.9),
                (4, 0.9),
                (4, 0),
                (6, 0),
                (6, 2),
                (4, 2),
                (4, 1.1),
                (2, 1.1),
                (2, 2),
                (0, 2),
            ],
            srid=3857,
        )
        with self.assertRaisesRegex(ValueError, "Multipart"):
            sdo_buffer(dumbbell, -0.2)
        self.assertLess(sdo_area(sdo_buffer(donut, -0.1)), sdo_area(donut))
        for geom, d in [(G.point(0, 0), 1), (G.point(0, 0, srid=3857), -1), (donut, float("nan"))]:
            with self.assertRaises(ValueError):
                sdo_buffer(geom, d)


if __name__ == "__main__":
    unittest.main()
