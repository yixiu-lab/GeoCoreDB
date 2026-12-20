import json
import math
import random
import unittest
from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.spatial.sdo_geometry import SDOGeometry, BoundingBox


class IndexUpgrades(unittest.TestCase):
    def test_bplus_roundtrip_and_mutation(self):
        rng = random.Random(23)
        items = [(rng.randrange(80), (i // 10, i)) for i in range(600)]
        for bulk in (False, True):
            tree = BPlusTreeIndex(5)
            if bulk:
                tree.bulk_load(items + items[:10])
            else:
                for key, rid in items:
                    tree.insert(key, rid)
            restored = BPlusTreeIndex.from_snapshot(json.loads(json.dumps(tree.to_snapshot())))
            self.assertEqual(restored.to_snapshot(), tree.to_snapshot())
            self.assertEqual(restored.size, len(items))
            for low in range(0, 70, 7):
                expected = {rid for key, rid in items if low <= key <= low + 8}
                self.assertEqual(set(restored.search_range(low, low + 8)), expected)
            for key, rid in items[:150]:
                self.assertTrue(restored.delete(key, rid))
            restored.insert(1000, (7, 7))
            self.assertEqual(restored.search_eq(1000), [(7, 7)])
            self.assertEqual(BPlusTreeIndex.from_snapshot(restored.to_snapshot()).size, 451)

    def test_rtree_random_query_knn_and_delete(self):
        rng = random.Random(48)
        points = [(rng.uniform(-100, 100), rng.uniform(-100, 100)) for _ in range(500)]
        for bulk in (False, True):
            tree = RTreeIndex(6, 2)
            items = [(SDOGeometry.point(*p), (0, i)) for i, p in enumerate(points)]
            if bulk:
                tree.bulk_load(items)
            else:
                for g, rid in items:
                    tree.insert(g, rid)
            tree = RTreeIndex.from_snapshot(json.loads(json.dumps(tree.to_snapshot())))
            for _ in range(30):
                x, y = rng.uniform(-100, 80), rng.uniform(-100, 80)
                box = BoundingBox(x, y, x + 20, y + 20)
                hits, stats = tree.range_query(box)
                self.assertEqual(
                    set(hits), {(0, i) for i, p in enumerate(points) if box.contains_point(*p)}
                )
                self.assertGreaterEqual(stats["tested_entries"], stats["tested_leaf_entries"])
                target = (x, y)
                expected = sorted(range(len(points)), key=lambda i: math.dist(points[i], target))[
                    :7
                ]
                self.assertEqual([r["rid"][1] for r in tree.knn_search(target, 7)], expected)
            for i in range(500):
                self.assertTrue(tree.delete((0, i)))
            self.assertEqual(tree.size, 0)
            tree.insert(SDOGeometry.point(200, 200), (9, 9))
            self.assertEqual(tree.range_query(BoundingBox(199, 199, 201, 201))[0], [(9, 9)])

    def test_insert_expands_ancestor_boxes(self):
        tree = RTreeIndex(4, 2)
        tree.bulk_load([(SDOGeometry.point(i, i), (0, i)) for i in range(40)])
        tree.insert(SDOGeometry.point(10000, 10000), (1, 1))
        self.assertIn((1, 1), tree.range_query(BoundingBox(9999, 9999, 10001, 10001))[0])

    def test_invalid_snapshots(self):
        for cls in (BPlusTreeIndex, RTreeIndex):
            tree = cls()
            for mutation in ({"version": 99}, {"size": 3}, {"root": None}):
                snapshot = tree.to_snapshot()
                snapshot.update(mutation)
                with self.assertRaises(ValueError):
                    cls.from_snapshot(snapshot)


if __name__ == "__main__":
    unittest.main()
