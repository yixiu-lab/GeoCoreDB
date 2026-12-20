"""Adversarial and randomized properties independent of implementation examples."""

import json
import math
import random
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.spatial.gis_algorithms import (
    sdo_buffer,
    sdo_area,
    sdo_centroid,
    sdo_contains,
    sdo_relate,
    douglas_peucker,
    point_to_segment_distance,
    voronoi_cells,
    shoelace_area,
)
from geocoredb.spatial.space_filling import (
    morton_encode,
    morton_decode,
    hilbert_encode,
    hilbert_decode,
)
from geocoredb.spatial.sdo_geometry import SDOGeometry as G, BoundingBox
from geocoredb.storage.buffer_pool import LRUKBufferPool, LRUBufferPool
from geocoredb.storage.pager import SlottedPagePager
from geocoredb.storage.kernel import GeoCoreDB


class BufferPolicyProperties(unittest.TestCase):
    def test_lruk_victim_ghost_history_and_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            pager = SlottedPagePager(str(Path(tmp) / "buffer.gcdb"))
            ids = [pager.allocate_page() for _ in range(30)]
            pool = LRUKBufferPool(pager, 4, k=2, history_capacity=6)

            def touch(i):
                pool.fetch_page(ids[i])
                pool.unpin_page(ids[i])

            for i in [0, 1, 2, 3, 0, 4]:
                touch(i)
            self.assertEqual(set(pool.page_table), {ids[i] for i in (0, 2, 3, 4)})
            touch(1)  # Prior nonresident reference makes this page K-qualified.
            self.assertEqual(set(pool.page_table), {ids[i] for i in (0, 1, 3, 4)})
            pool.fetch_page(ids[3])  # Pin protects even a cold candidate.
            for i in range(5, 30):
                touch(i)
            self.assertIn(ids[3], pool.page_table)
            self.assertLessEqual(len(pool.history), 6)
            self.assertTrue(set(pool.page_table) <= set(pool.history))
            pool.unpin_page(ids[3])
            pool.invalidate_all()
            self.assertEqual(len(pool.history), 0)
            pager.close()

    def test_lruk_k1_matches_lru_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            pager = SlottedPagePager(str(Path(tmp) / "buffer.gcdb"))
            ids = [pager.allocate_page() for _ in range(40)]
            pools = [LRUBufferPool(pager, 8), LRUKBufferPool(pager, 8, k=1)]
            rng = random.Random(400)
            for i in [rng.randrange(40) for _ in range(3000)]:
                for pool in pools:
                    pool.fetch_page(ids[i])
                    pool.unpin_page(ids[i])
                self.assertEqual(set(pools[0].page_table), set(pools[1].page_table))
            self.assertEqual(pools[0].cache_hits, pools[1].cache_hits)
            pager.close()


class DynamicTreeProperties(unittest.TestCase):
    def test_bplus_mixed_mutations_all_orders(self):
        for order in range(4, 13):
            for seed in range(5):
                rng = random.Random(seed)
                tree = BPlusTreeIndex(order)
                records = {}
                for step in range(1200):
                    if records and rng.random() < 0.49:
                        rid = rng.choice(list(records))
                        self.assertTrue(tree.delete(records.pop(rid), rid))
                    else:
                        key = rng.randrange(300)
                        tree.insert(key, step)
                        records[step] = key
                    if step % 23 == 0:
                        tree.validate()
                        self.assertEqual(
                            set(tree.search_range(75, 150)),
                            {rid for rid, key in records.items() if 75 <= key <= 150},
                        )
                for rid, key in list(records.items()):
                    tree.delete(key, rid)
                tree.validate()
                self.assertTrue(tree.root.is_leaf)
                self.assertEqual(tree.size, 0)
                tree.insert(500, 500)
                tree.validate()

    def test_bplus_bulk_occupancy_boundaries(self):
        for order in range(4, 11):
            for count in range(1, 130):
                tree = BPlusTreeIndex(order)
                tree.bulk_load([(i, i) for i in range(count)])
                tree.validate()
                restored = BPlusTreeIndex.from_snapshot(json.loads(json.dumps(tree.to_snapshot())))
                self.assertEqual(restored.search_range(), list(range(count)))

    def test_rtree_mixed_mutations_and_reinsertion_levels(self):
        for strategy in ("quadratic", "rstar"):
            for seed in range(8):
                rng = random.Random(seed)
                tree = RTreeIndex(8, 3, strategy)
                records = {}
                for step in range(1400):
                    if records and rng.random() < 0.45:
                        rid = rng.choice(list(records))
                        self.assertTrue(tree.delete(rid))
                        del records[rid]
                    else:
                        x, y = rng.uniform(-100, 100), rng.uniform(-100, 100)
                        tree.insert(G.point(x, y), step)
                        records[step] = (x, y)
                    if step % 31 == 0:
                        tree.validate()
                        window = BoundingBox(-20, -20, 35, 35)
                        self.assertEqual(
                            set(tree.range_query(window)[0]),
                            {i for i, p in records.items() if window.contains_point(*p)},
                        )
                tree.validate()
                if strategy == "rstar":
                    self.assertGreater(tree.reinsert_count, 0)
                    self.assertIn(0, tree.reinsertions_by_level)
                    self.assertTrue(any(level > 0 for level in tree.reinsertions_by_level))
                for rid in list(records):
                    tree.delete(rid)
                tree.validate()
                self.assertTrue(tree.root.is_leaf)

    def test_str_occupancy_small_sizes_and_overlapping_mbr_knn(self):
        for capacity in (4, 8, 16):
            for count in range(1, 100):
                tree = RTreeIndex(capacity, capacity // 2)
                tree.bulk_load([(G.point(i % 7, i // 7), i) for i in range(count)])
                tree.validate()
        shapes = [
            G.polygon([(0, 0), (20, 0), (20, 20), (0, 20)]),
            G.linestring([(-20, 1), (20, 1)]),
            G.point(0.5, 0.5),
            G.point(100, 100),
        ]
        for strategy in ("quadratic", "rstar"):
            tree = RTreeIndex(strategy=strategy)
            for rid, g in enumerate(shapes):
                tree.insert(g, rid)
            hits = tree.knn_search((10, 10), 3)
            self.assertEqual(hits[0]["rid"], 0)
            self.assertEqual(hits[0]["distance"], 0)
            self.assertEqual(hits[1]["rid"], 1)


class SpatialProperties(unittest.TestCase):
    def test_dp_tolerance_against_every_original_vertex(self):
        for seed in range(12):
            rng = random.Random(seed)
            points = [(i, rng.uniform(-2, 2)) for i in range(250)]
            for tolerance in (0, 0.05, 0.5, 2):
                simplified = douglas_peucker(points, tolerance)
                for p in points:
                    error = min(
                        point_to_segment_distance(p, a, b)
                        for a, b in zip(simplified, simplified[1:])
                    )
                    self.assertLessEqual(error, tolerance + 1e-12)
                self.assertEqual(simplified[0], points[0])
                self.assertEqual(simplified[-1], points[-1])

    def test_voronoi_partition_and_nearest_site_certificate(self):
        cases = [[(0, 0), (100, 0), (100, 100), (0, 100)], [(i * 10, 50) for i in range(11)]]
        cases += [
            [
                (
                    random.Random(seed * 100 + i).uniform(1, 99),
                    random.Random(seed * 100 + i + 1).uniform(1, 99),
                )
                for i in range(18)
            ]
            for seed in range(8)
        ]
        for sites in cases:
            cells = voronoi_cells(sites, (0, 0, 100, 100))
            self.assertAlmostEqual(sum(sdo_area(c) for c in cells), 10000, places=6)
            for site, cell in zip(sites, cells):
                for vertex in cell.get_points():
                    self.assertTrue(
                        all(
                            math.dist(vertex, site) <= math.dist(vertex, other) + 1e-7
                            for other in sites
                        )
                    )

    def test_morton_hilbert_exhaustive_reversibility_and_locality(self):
        for bits in range(1, 6):
            n = 1 << bits
            for encode, decode in (
                (morton_encode, morton_decode),
                (hilbert_encode, hilbert_decode),
            ):
                keys = {encode(x, y, bits) for x in range(n) for y in range(n)}
                self.assertEqual(keys, set(range(n * n)))
                for x in range(n):
                    for y in range(n):
                        self.assertEqual(decode(encode(x, y, bits), bits), (x, y))
            for key in range(n * n - 1):
                a, b = hilbert_decode(key, bits), hilbert_decode(key + 1, bits)
                self.assertEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), 1)

    def test_topology_masks_boundary_interior_and_holes(self):
        outer = G.polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        inside = G.polygon([(2, 2), (3, 2), (3, 3), (2, 3)])
        touching = G.polygon([(10, 2), (12, 2), (12, 3), (10, 3)])
        for mask, second in [("CONTAINS", inside), ("TOUCH", touching), ("EQUAL", outer)]:
            self.assertEqual(sdo_relate(outer, second, "mask=" + mask), "TRUE")
        self.assertEqual(sdo_relate(outer, G.point(0, 5), "mask=CONTAINS"), "FALSE")
        self.assertEqual(sdo_relate(outer, G.point(0, 5), "mask=COVERS"), "TRUE")
        self.assertEqual(sdo_relate(G.linestring([(0, 2), (0, 5)]), outer, "mask=ON"), "TRUE")
        hole = G.from_geojson(
            {
                "type": "Polygon",
                "coordinates": [outer.get_points(), [(4, 4), (6, 4), (6, 6), (4, 6), (4, 4)]],
            }
        )
        self.assertEqual(sdo_contains(hole, G.linestring([(3, 5), (7, 5)])), "FALSE")
        self.assertEqual(sdo_contains(hole, G.polygon([(3, 3), (7, 3), (7, 7), (3, 7)])), "FALSE")
        with self.assertRaises(ValueError):
            sdo_relate(outer, inside, "mask=UNKNOWN")

    def test_buffer_translation_scale_and_rejected_degeneracy(self):
        for offset, scale in ((0, 1), (1e8, 1), (10, 0.001)):
            g = G.linestring([(offset, offset), (offset + 10 * scale, offset)], srid=3857)
            result = sdo_buffer(g, scale, 64)
            self.assertAlmostEqual(sdo_area(result) / (scale * scale), 20 + math.pi, delta=0.001)
        with self.assertRaises(ValueError):
            sdo_buffer(G.polygon([(0, 0), (1, 1), (0, 1), (1, 0)], 3857), 0.1)
        with self.assertRaisesRegex(ValueError, "resolution"):
            sdo_buffer(G.linestring([(0, 0), (1e10, 0)], 3857), 1e-10)
        ring = [(1e9, 1e9), (1e9 + 2, 1e9), (1e9 + 2, 1e9 + 2), (1e9, 1e9 + 2)]
        self.assertAlmostEqual(shoelace_area(ring), 4)
        self.assertEqual(sdo_centroid(G.polygon(ring)).get_points()[0], (1e9 + 1, 1e9 + 1))


class CheckpointFaultProperties(unittest.TestCase):
    def test_facade_serializes_concurrent_read_modify_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "threads.gcdb")
            db = GeoCoreDB(path)
            db.execute("CREATE TABLE T (ID NUMBER PRIMARY KEY, V NUMBER)")
            db.execute("CREATE INDEX TV ON T(V)")
            db.insert_row("T", {"ID": 1, "V": 0})
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _: db.execute("UPDATE T SET V=V+1 WHERE ID=1"), range(160)))
            self.assertEqual(db.get_table_rows("T")[0]["V"], 160)
            db.btree_indexes["TV"].validate()
            self.assertEqual(len(db.btree_indexes["TV"].search_eq(160)), 1)
            db.close()
            restored = GeoCoreDB(path)
            self.assertEqual(restored.startup["mode"], "restored")
            self.assertEqual(restored.get_table_rows("T")[0]["V"], 160)
            restored.close()

    def test_failed_physical_update_reconstructs_in_memory_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GeoCoreDB(str(Path(tmp) / "mutation.gcdb"))
            db.execute("CREATE TABLE T (ID NUMBER PRIMARY KEY, V NUMBER)")
            db.execute("CREATE INDEX TV ON T(V)")
            db.insert_row("T", {"ID": 1, "V": 10})
            with patch.object(
                db.catalog, "update_row_physical", side_effect=OSError("injected update failure")
            ):
                with self.assertRaises(OSError):
                    db.update_row_by_pk("T", {"ID": 1}, {"V": 20})
            self.assertEqual(len(db.btree_indexes["TV"].search_eq(10)), 1)
            self.assertEqual(db.btree_indexes["TV"].search_eq(20), [])
            db.close()

    def test_snapshot_interruption_never_restores_stale_index(self):
        for failure_point in ("index_write", "snapshot_sync", "publish_catalog"):
            with tempfile.TemporaryDirectory() as tmp:
                path = str(Path(tmp) / "fault.gcdb")
                db = GeoCoreDB(path)
                db.execute("CREATE TABLE T (ID NUMBER PRIMARY KEY, V NUMBER)")
                db.execute("CREATE INDEX TV ON T(V)")
                db.insert_row("T", {"ID": 1, "V": 10})
                db.close()
                db = GeoCoreDB(path)
                db.update_row_by_pk("T", {"ID": 1}, {"V": 99})
                db.buffer_pool.flush_all()
                if failure_point == "index_write":
                    context = patch.object(
                        db.pager, "write_page", side_effect=OSError("injected page write failure")
                    )
                elif failure_point == "snapshot_sync":
                    context = patch.object(
                        db.index_store, "sync", side_effect=OSError("injected fsync failure")
                    )
                else:
                    original = db.catalog.save

                    def fail_publish(*args, **kwargs):
                        if kwargs.get("preserve_index_checkpoint"):
                            raise OSError("injected manifest publication failure")
                        return original(*args, **kwargs)

                    context = patch.object(db.catalog, "save", side_effect=fail_publish)
                with context:
                    with self.assertRaises(OSError):
                        db.checkpoint_indexes()
                db.pager._file.close()
                recovered = GeoCoreDB(path)
                self.assertEqual(recovered.startup["mode"], "rebuilt")
                self.assertEqual(len(recovered.btree_indexes["TV"].search_eq(99)), 1)
                self.assertEqual(recovered.btree_indexes["TV"].search_eq(10), [])
                recovered.close()
