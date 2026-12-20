"""高阶数据库与空间分析算法自动化测试套件（CBO、火山模型、四叉树、窗口函数、DBSCAN、K-Means++、Delaunay、Dijkstra/A*）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from data.seed_database import seed_all
from geocoredb.index.quadtree import QuadTreeIndex
from geocoredb.query.volcano import FilterOp, HashJoinOp, LimitOp, ProjectOp, SeqScanOp
from geocoredb.spatial.analytics import (
    dbscan_cluster,
    delaunay_triangulation,
    kmeans_plus_plus,
    shortest_path_compare,
)
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry
from geocoredb.storage.kernel import GeoCoreDB


class TestAdvancedAlgorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp_dir.name, "test_adv.gcdb")
        seeded = seed_all(cls.db_path)
        seeded.close()
        cls.db = GeoCoreDB(
            db_path=cls.db_path,
            buffer_pool_capacity=128,
            buffer_policy="LRU-K",
            rtree_strategy="RSTAR",
        )

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp_dir.cleanup()

    def test_cbo_vs_rbo_consistency_and_cost(self):
        sql = """
        SELECT c.company_name, p.product_name, o.amount
        FROM S2_OPC_COMPANY c
        JOIN S2_AI_PRODUCT p ON p.company_id = c.company_id
        JOIN S2_AI_ORDER o ON o.product_id = p.product_id
        WHERE o.amount >= 1500
        ORDER BY o.order_id ASC
        """
        r_rbo = self.db.execute(sql, optimizer_mode="RBO")
        r_cbo = self.db.execute(sql, optimizer_mode="CBO")
        self.assertEqual(r_rbo["rows"], r_cbo["rows"])
        self.assertIsNotNone(r_cbo["cbo_meta"])
        self.assertGreater(r_cbo["cbo_meta"]["estimated_total_cost"], 0)
        self.assertEqual(len(r_cbo["cbo_meta"]["recommended_join_order"]), 3)

    def test_volcano_iterator_and_limit_early_stop(self):
        left_data = [{"id": i, "val": i * 10} for i in range(1, 101)]
        right_data = [{"id": i, "tag": f"T{i}"} for i in range(1, 101)]

        scan_l = SeqScanOp(left_data)
        scan_r = SeqScanOp(right_data)
        joined = HashJoinOp(scan_l, scan_r, lambda r: r["id"], lambda r: r["id"])
        filtered = FilterOp(joined, lambda r: r["val"] >= 200)
        projected = ProjectOp(filtered, lambda r: {"id": r["id"], "tag": r["tag"]})
        limited = LimitOp(projected, limit=5)

        res = limited.collect_all()
        self.assertEqual(len(res), 5)
        self.assertEqual([r["id"] for r in res], [20, 21, 22, 23, 24])
        # 验证 LIMIT 早停：左表扫描远少于 100 行
        self.assertLess(scan_l.tuples_produced, 30)

    def test_case_when_and_window_functions(self):
        sql = """
        SELECT order_id, customer_id, amount,
               CASE WHEN amount >= 2000 THEN '大额' WHEN amount >= 1000 THEN '中额' ELSE '小额' END AS tier,
               ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS rn,
               DENSE_RANK() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS dr
        FROM S2_AI_ORDER
        ORDER BY customer_id ASC, rn ASC
        """
        res = self.db.execute(sql)
        self.assertEqual(res["row_count"], 65)
        self.assertIn(res["rows"][0]["TIER"], ("大额", "中额", "小额"))
        self.assertEqual(res["rows"][0]["RN"], 1)
        self.assertEqual(res["rows"][0]["DR"], 1)

    def test_sql_extended_spatial_functions(self):
        sql = """
        SELECT c.company_id,
               SDO_HAVERSINE(c.geom, u.geom) AS dist_m,
               DE9IM(a.geom, c.geom) AS de9im_code,
               MORTON_ENCODE(12, 34, 8) AS morton_k,
               HILBERT_ENCODE(12, 34, 8) AS hilbert_k
        FROM S2_OPC_COMPANY c
        JOIN S2_SERVICE_AREA a ON a.area_id = c.area_id
        JOIN S2_CUSTOMER u ON u.area_id = a.area_id
        LIMIT 5
        """
        res = self.db.execute(sql)
        self.assertEqual(res["row_count"], 5)
        first = res["rows"][0]
        self.assertGreaterEqual(first["DIST_M"], 0.0)
        self.assertEqual(len(first["DE9IM_CODE"]), 9)
        self.assertIsInstance(first["MORTON_K"], int)
        self.assertIsInstance(first["HILBERT_K"], int)

    def test_quadtree_index_pruning(self):
        qt = QuadTreeIndex(bounds=BoundingBox(113.0, 29.0, 116.0, 32.0), capacity=3)
        for i in range(40):
            qt.insert(SDOGeometry.point(113.5 + (i % 10) * 0.15, 29.5 + (i // 10) * 0.4), (1, i))
        self.assertGreater(qt.split_count, 0)
        cands, stats = qt.range_query(BoundingBox(113.4, 29.4, 113.9, 30.0))
        self.assertGreater(len(cands), 0)
        self.assertGreater(stats["pruning_ratio"], 0.6)

    def test_dbscan_and_kmeans_clustering(self):
        pts = [
            (0.0, 0.0), (0.01, 0.01), (0.02, 0.0), (0.0, 0.02),
            (5.0, 5.0), (5.01, 5.02), (5.02, 5.0), (5.0, 5.01),
            (20.0, 20.0),  # 噪声点
        ]
        db_res = dbscan_cluster(pts, eps=0.05, min_pts=3)
        self.assertEqual(db_res["cluster_count"], 2)
        self.assertEqual(db_res["noise_count"], 1)
        self.assertEqual(db_res["labels"][-1], -1)

        km_res = kmeans_plus_plus(pts[:-1], k=2, seed=42)
        self.assertEqual(len(km_res["centers"]), 2)
        self.assertLess(km_res["sse"], 0.01)

    def test_delaunay_and_dijkstra_vs_astar(self):
        pts = [
            (0.0, 0.0), (2.0, 0.2), (4.0, 0.0),
            (1.0, 2.0), (3.0, 2.1), (5.0, 2.0),
            (2.0, 4.0), (4.0, 4.2),
        ]
        del_res = delaunay_triangulation(pts)
        self.assertGreater(del_res["triangle_count"], 0)
        self.assertGreater(del_res["edge_count"], len(pts))

        sp = shortest_path_compare(pts, del_res["edges"], 0, len(pts) - 1, metric="euclidean")
        self.assertTrue(sp["dijkstra"]["found"])
        self.assertTrue(sp["astar"]["found"])
        self.assertAlmostEqual(sp["dijkstra"]["distance"], sp["astar"]["distance"], places=5)
        self.assertLessEqual(sp["astar"]["nodes_expanded"], sp["dijkstra"]["nodes_expanded"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
