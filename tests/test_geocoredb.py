"""GeoCoreDB 全内核、22 表约束、多算法对比与空间计算自动化测试套件。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from data.seed_database import seed_all
from geocoredb.database import GeoCoreDB
from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.hash_index import DynamicHashIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.query.view_engine import ReadOnlyViewError
from geocoredb.spatial.gis_algorithms import (
    andrew_convex_hull,
    geometries_intersect,
    point_in_polygon,
    polygon_centroid,
    sdo_area,
    sdo_centroid,
    sdo_contains,
    sdo_distance,
    sdo_within_distance,
    shoelace_area,
)
from geocoredb.spatial.sdo_geometry import SDOGeometry
from geocoredb.storage.buffer_pool import LRUBufferPool
from geocoredb.storage.catalog import IntegrityConstraintError
from geocoredb.storage.pager import PageCorruptedError, SlottedPage, SlottedPagePager


class TestStorageAndBufferPool(unittest.TestCase):
    def test_slotted_page_crud_compaction_crc(self):
        sp = SlottedPage(page_id=1, init_empty=True)
        s0 = sp.insert_record(b"alpha-1")
        s1 = sp.insert_record(b"beta-2222")
        s2 = sp.insert_record(b"gamma-333333")
        self.assertEqual(sp.read_record(s0), b"alpha-1")
        self.assertEqual(sp.read_record(s1), b"beta-2222")
        self.assertTrue(sp.delete_record(s1))
        self.assertIsNone(sp.read_record(s1))
        sp.compact()
        self.assertEqual(sp.read_record(s0), b"alpha-1")
        self.assertEqual(sp.read_record(s2), b"gamma-333333")
        # CRC32 校验测试：篡改字节应抛出 PageCorruptedError
        corrupted = bytearray(sp.data)
        corrupted[100] ^= 0xFF
        with self.assertRaises(PageCorruptedError):
            SlottedPage(page_id=1, raw=corrupted, init_empty=False)

    def test_lru_buffer_pool_eviction_and_hit_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = os.path.join(tmp, "test_bp.gcdb")
            pager = SlottedPagePager(db_file)
            bp = LRUBufferPool(pager, capacity=4)
            pids = []
            for _ in range(6):
                sp = bp.new_page()
                sp.insert_record(b"hello-world")
                bp.unpin_page(sp.page_id, is_dirty=True, updated_page=sp)
                pids.append(sp.page_id)

            bp.reset_stats()
            # 访问最近4页应全部命中
            for pid in pids[-4:]:
                bp.fetch_page(pid)
                bp.unpin_page(pid)
            self.assertEqual(bp.cache_hits, 4)
            self.assertEqual(bp.disk_reads, 0)

            # 访问最早被淘汰的第0页应触发 disk_read
            bp.fetch_page(pids[0])
            bp.unpin_page(pids[0])
            self.assertEqual(bp.disk_reads, 1)
            pager.close()


class TestIndexesAndGeometry(unittest.TestCase):
    def test_bplus_tree_split_and_range(self):
        bt = BPlusTreeIndex(order=4)
        for i in range(1, 51):
            bt.insert(i, (1, i))
        self.assertGreater(bt.split_count, 0)
        self.assertEqual(bt.search_eq(25), [(1, 25)])
        rng = bt.search_range(10, 15, include_low=True, include_high=True)
        self.assertEqual([r[1] for r in rng], [10, 11, 12, 13, 14, 15])

    def test_dynamic_hash_rehashing(self):
        hi = DynamicHashIndex(initial_buckets=4, load_factor=0.75)
        for i in range(40):
            hi.insert(f"key_{i}", (1, i))
        self.assertGreater(hi.rehash_count, 0)
        self.assertEqual(hi.lookup("key_19"), [(1, 19)])

    def test_rtree_split_pruning_and_knn(self):
        rt = RTreeIndex(max_entries=4, min_entries=2)
        for i in range(25):
            rt.insert(SDOGeometry.point(114.0 + i * 0.05, 30.0 + (i % 5) * 0.05), (1, i))
        self.assertGreater(rt.split_count, 0)
        q_poly = SDOGeometry.polygon([(114.0, 30.0), (114.12, 30.0), (114.12, 30.12), (114.0, 30.12)])
        cands, stats = rt.range_query(q_poly)
        self.assertGreater(len(cands), 0)
        self.assertGreater(stats["pruning_ratio"], 0.5)
        knn = rt.knn_search((114.0, 30.0), k=3)
        self.assertEqual(len(knn), 3)
        self.assertLessEqual(knn[0]["distance"], knn[1]["distance"])

    def test_spatial_algorithms(self):
        sq = SDOGeometry.polygon([(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)])
        self.assertEqual(shoelace_area(sq.get_points()), 16.0)
        self.assertEqual(polygon_centroid(sq.get_points()), (2.0, 2.0))
        self.assertEqual(sdo_area(sq), 16.0)
        self.assertEqual(sdo_centroid(sq).get_points()[0], (2.0, 2.0))
        self.assertEqual(sdo_contains(sq, SDOGeometry.point(2, 2)), "TRUE")
        self.assertEqual(sdo_contains(sq, SDOGeometry.point(5, 2)), "FALSE")
        self.assertTrue(point_in_polygon((0, 2), sq.get_points(), include_boundary=True))

        # 相交与距离
        line = SDOGeometry.linestring([(-1, 2), (5, 2)])
        self.assertTrue(geometries_intersect(sq, line))
        self.assertAlmostEqual(sdo_distance(SDOGeometry.point(6, 2), sq), 2.0, places=5)
        self.assertEqual(sdo_within_distance(SDOGeometry.point(6, 2), sq, 2.5), "TRUE")

        # Andrew 凸包
        pts = [(0, 0), (2, 0), (2, 2), (0, 2), (1, 1), (0.5, 1.2)]
        hull = andrew_convex_hull(pts)
        self.assertEqual(len(hull), 5)  # 4顶点 + 闭合点
        self.assertAlmostEqual(shoelace_area(hull), 4.0)


class TestFullKernel22Tables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp_dir.name, "test_full.gcdb")
        cls.db = seed_all(cls.db_path)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp_dir.cleanup()

    def test_22_tables_view_and_sequence_preserved(self):
        self.assertEqual(len(self.db.catalog.tables), 22)
        s2 = [t for t in self.db.catalog.tables if t.startswith("S2_")]
        xiu = [t for t in self.db.catalog.tables if t.startswith("XIU_")]
        self.assertEqual(len(s2), 7)
        self.assertEqual(len(xiu), 15)
        self.assertIn("S2_ORDER_DETAIL_V", self.db.catalog.views)
        self.assertIn("XIU_GLOBAL_ID_SEQ", self.db.catalog.sequences)

    def test_constraints_and_referential_interception(self):
        # CHECK 约束拦截
        with self.assertRaises(IntegrityConstraintError):
            self.db.insert_row(
                "S2_AI_PRODUCT",
                {"PRODUCT_ID": 999, "COMPANY_ID": 1, "PRODUCT_NAME": "非法负价", "PRICE": -10},
            )
        # 复合主键重复拦截
        with self.assertRaises(IntegrityConstraintError):
            self.db.insert_row(
                "S2_PRODUCT_AREA",
                {"PRODUCT_ID": 1, "AREA_ID": 1, "AVAILABLE_FROM": "2026-01-01"},
            )
        # 参照完整性删除拦截（存在子订单的客户禁止删除）
        with self.assertRaises(IntegrityConstraintError):
            self.db.delete_row_by_pk("S2_CUSTOMER", {"CUSTOMER_ID": 1})
        # 自引用外键删除拦截（存在子回复的评论禁止删除）
        comments = self.db.get_table_rows("XIU_POST_COMMENT")
        parent_id = next(c["COMMENT_ID"] for c in comments if c["PARENT_COMMENT_ID"] is None)
        with self.assertRaises(IntegrityConstraintError):
            self.db.delete_row_by_pk("XIU_POST_COMMENT", {"COMMENT_ID": parent_id})

    def test_three_joins_consistency(self):
        sql = """
        SELECT c.company_name, p.product_name, o.amount, o.order_date
        FROM S2_OPC_COMPANY c
        JOIN S2_AI_PRODUCT p ON p.company_id = c.company_id
        JOIN S2_AI_ORDER o ON o.product_id = p.product_id
        ORDER BY o.order_id ASC
        """
        r_hash = self.db.execute(sql, join_strategy="HASH")
        r_merge = self.db.execute(sql, join_strategy="MERGE")
        r_nl = self.db.execute(sql, join_strategy="NL")
        self.assertEqual(r_hash["rows"], r_merge["rows"])
        self.assertEqual(r_hash["rows"], r_nl["rows"])
        self.assertEqual(r_hash["row_count"], 65)

    def test_dual_view_modes_and_readonly_block(self):
        sql = """
        SELECT area_name, COUNT(*) AS order_count, SUM(amount) AS total_amount
        FROM S2_ORDER_DETAIL_V
        GROUP BY area_name
        ORDER BY total_amount DESC
        """
        r_res = self.db.execute(sql, view_mode="RESOLUTION")
        r_mat = self.db.execute(sql, view_mode="MATERIALIZATION")
        self.assertEqual(r_res["rows"], r_mat["rows"])
        self.assertGreater(r_res["row_count"], 0)

        with self.assertRaises(ReadOnlyViewError):
            self.db.execute("DELETE FROM S2_ORDER_DETAIL_V WHERE order_id = 1")
        with self.assertRaises(ReadOnlyViewError):
            self.db.execute("UPDATE S2_ORDER_DETAIL_V SET amount = 0 WHERE order_id = 1")

    def test_nested_subqueries_and_union_all(self):
        sql_sub = """
        SELECT company_id, company_name
        FROM S2_OPC_COMPANY c
        WHERE EXISTS (SELECT 1 FROM S2_AI_PRODUCT p WHERE p.company_id = c.company_id)
          AND c.area_id IN (SELECT area_id FROM S2_SERVICE_AREA WHERE area_level = '城区')
        """
        res = self.db.execute(sql_sub)
        self.assertGreater(res["row_count"], 0)

        # 基准脚本中的 UNION ALL + SDO_RELATE 查询
        sql_union = """
        SELECT 'COMPANY' AS entity_type, c.company_id AS entity_id,
               c.company_name AS entity_name, a.area_name
        FROM S2_OPC_COMPANY c
        JOIN S2_SERVICE_AREA a ON a.area_id = c.area_id
        WHERE SDO_RELATE(c.geom, a.geom, 'mask=INSIDE+COVEREDBY') = 'TRUE'
        UNION ALL
        SELECT 'CUSTOMER', u.customer_id, u.customer_name, a.area_name
        FROM S2_CUSTOMER u
        JOIN S2_SERVICE_AREA a ON a.area_id = u.area_id
        WHERE SDO_RELATE(u.geom, a.geom, 'mask=INSIDE+COVEREDBY') = 'TRUE'
        """
        ru = self.db.execute(sql_union)
        self.assertGreater(ru["row_count"], 30)

    def test_cross_area_audit_and_gis_ops(self):
        audit = self.db.audit_cross_area_orders()
        self.assertGreaterEqual(audit["violation_count"], 5)
        knn = self.db.knn_companies(114.40, 30.50, k=3)
        self.assertEqual(len(knn), 3)
        hulls = self.db.area_convex_hulls()
        self.assertEqual(len(hulls), 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
