"""B acceptance tests. All rows exist only under TemporaryDirectory."""
from __future__ import annotations
import csv
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.seed_database import seed_all
from geocoredb.query.runtime import GeoCoreDB
from geocoredb.query.parser import parse_sql, SQLSyntaxError
from geocoredb.query.workbench import foreign_options, transition, export_csv, validate_ring
from fastapi.testclient import TestClient
import server


class QueryAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name)/'query.gcdb')
        seed_all(self.path).close()
        self.db = GeoCoreDB(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_cbo_order_is_executed_and_results_equal(self):
        sql = '''SELECT o.order_id,c.company_name,p.product_name FROM S2_AI_ORDER o
                 JOIN S2_AI_PRODUCT p ON o.product_id=p.product_id
                 JOIN S2_OPC_COMPANY c ON c.company_id=p.company_id
                 WHERE c.company_id=1 ORDER BY o.order_id'''
        before = self.db.execute(sql, optimizer_mode='RBO')
        after = self.db.execute(sql, optimizer_mode='CBO')
        self.assertEqual(before['rows'], after['rows'])
        meta = after['cbo_meta']
        self.assertNotEqual(meta['executed_join_order'][0], 'O')
        self.assertEqual(meta['executed_join_order'], meta['recommended_join_order'])

    def test_outer_join_order_preserved(self):
        sql = '''SELECT c.company_id,o.order_id FROM S2_OPC_COMPANY c
          LEFT JOIN S2_AI_PRODUCT p ON p.company_id=c.company_id
          LEFT JOIN S2_AI_ORDER o ON o.product_id=p.product_id ORDER BY c.company_id,o.order_id'''
        self.assertEqual(self.db.execute(sql)['rows'], self.db.execute(sql, optimizer_mode='CBO')['rows'])
        self.assertEqual(self.db.execute(sql, optimizer_mode='CBO')['cbo_meta']['executed_join_order'], ['C','P','O'])

    def test_stats_refresh_after_mutation(self):
        sql = 'SELECT c.customer_id FROM S2_CUSTOMER c'
        n = self.db.execute(sql, optimizer_mode='CBO')['cbo_meta']['estimated_rows']
        row = dict(self.db.get_table_rows('S2_CUSTOMER')[0], CUSTOMER_ID=9999, CUSTOMER_NAME='临时客户')
        self.db.insert_row('S2_CUSTOMER',row)
        self.assertEqual(self.db.execute(sql, optimizer_mode='CBO')['cbo_meta']['estimated_rows'], n+1)

    def test_stream_limit_and_zero_release_pages(self):
        r = self.db.execute('SELECT customer_id FROM S2_CUSTOMER LIMIT 2')
        self.assertEqual(r['rows_scanned'],2)
        self.assertEqual(r['row_count'],2)
        z = self.db.execute('SELECT customer_id FROM S2_CUSTOMER LIMIT 0')
        self.assertEqual(z['rows_scanned'],0)
        self.assertEqual(z['rows'],[])
        # Closing checkpoints proves scans did not leave pinned pages.

    def test_volcano_hash_join_duplicate_keys_matches_sort_merge(self):
        sql = '''SELECT c.customer_id,o.order_id FROM S2_CUSTOMER c
                 JOIN S2_AI_ORDER o ON c.customer_id=o.customer_id'''
        h = self.db.execute(sql,join_strategy='HASH')
        m = self.db.execute(sql,join_strategy='MERGE')
        n = self.db.execute(sql,join_strategy='NL')
        canonical=lambda rows: sorted((r['CUSTOMER_ID'],r['ORDER_ID']) for r in rows)
        self.assertEqual(canonical(h['rows']),canonical(m['rows']))
        self.assertEqual(canonical(h['rows']),canonical(n['rows']))
        self.assertEqual(h['join_stats'][0]['execution'],'VOLCANO')

    def test_case_simple_nested_null_and_aggregate(self):
        self.assertEqual(self.db.execute("SELECT CASE 2 WHEN 1 THEN 'a' WHEN 2 THEN CASE WHEN NULL IS NULL THEN 'b' END END AS x")['rows'], [{'X':'b'}])
        self.assertEqual(self.db.execute('SELECT CASE WHEN COUNT(*) > 0 THEN SUM(amount) ELSE 0 END AS total FROM S2_AI_ORDER')['rows'][0]['TOTAL'],sum(r['AMOUNT'] for r in self.db.get_table_rows('S2_AI_ORDER')))
        with self.assertRaises(SQLSyntaxError):
            parse_sql('SELECT CASE ELSE 1 END')

    def test_window_partition_rank_ties(self):
        self.db.execute('CREATE TABLE B_WINDOW_TEST (id NUMBER PRIMARY KEY, grp NUMBER, val NUMBER)')
        for ident,grp,val in [(1,1,4),(2,1,4),(3,1,8),(4,2,1)]:
            self.db.insert_row('B_WINDOW_TEST',{'ID':ident,'GRP':grp,'VAL':val})
        r=self.db.execute('''SELECT id, ROW_NUMBER() OVER (PARTITION BY grp ORDER BY val,id) AS rn,
          RANK() OVER (PARTITION BY grp ORDER BY val) AS rk,
          DENSE_RANK() OVER (PARTITION BY grp ORDER BY val) AS dr FROM B_WINDOW_TEST ORDER BY id''')['rows']
        self.assertEqual([(x['RN'],x['RK'],x['DR']) for x in r],[(1,1,1),(2,1,1),(3,3,2),(1,1,1)])
        with self.assertRaises(SQLSyntaxError): parse_sql('SELECT SUM(1) OVER () FROM S2_CUSTOMER')

    def test_view_modes_and_nested_queries(self):
        sql='SELECT * FROM S2_ORDER_DETAIL_V'
        a=self.db.execute(sql,view_mode='RESOLUTION',optimizer_mode='CBO')['rows']
        b=self.db.execute(sql,view_mode='MATERIALIZATION',optimizer_mode='CBO')['rows']
        self.assertEqual(a,b)
        r=self.db.execute('SELECT customer_id FROM S2_CUSTOMER WHERE customer_id IN (SELECT customer_id FROM S2_AI_ORDER)')['rows']
        expected={r['CUSTOMER_ID'] for r in self.db.get_table_rows('S2_AI_ORDER')}
        self.assertEqual({r['CUSTOMER_ID'] for r in r},expected)

    def test_filtered_view_case_window_modes(self):
        sql = """SELECT order_id, CASE WHEN amount > 1000 THEN '高' ELSE '低' END AS kind,
          ROW_NUMBER() OVER (ORDER BY amount DESC,order_id) AS rn
          FROM S2_ORDER_DETAIL_V WHERE amount > 1000 ORDER BY order_id LIMIT 7"""
        a=self.db.execute(sql,view_mode='RESOLUTION')['rows']
        b=self.db.execute(sql,view_mode='MATERIALIZATION')['rows']
        self.assertEqual(a,b)
        self.assertTrue(all(r['KIND']=='高' for r in a))

    def test_exact_heatmap_amount_aggregation(self):
        old=server.db
        server.db=self.db
        try:
            result=server.order_heatmap()
        finally:
            server.db=old
        expected={}
        for row in self.db.get_table_rows('S2_AI_ORDER'):
            expected[row['CUSTOMER_ID']]=expected.get(row['CUSTOMER_ID'],0)+row['AMOUNT']
        self.assertEqual({p['customer_id']:p['amount'] for p in result['points']},expected)
        self.assertEqual(result['total_amount'],sum(expected.values()))

    def test_approved_validation_insert_cascades_and_failed_insert_is_removed(self):
        record,delivery,project=self.prepare_acceptance()
        data={'VALIDATION_ID':90001,'DELIVERABLE_ID':delivery['DELIVERABLE_ID'],
              'REVIEWER_USER_ID':record['REVIEWER_USER_ID'],'VALIDATION_RESULT':'通过'}
        server.insert_business_row(self.db,'XIU_VALIDATION_RECORD',data)
        project_row=next(r for r in self.db.get_table_rows('XIU_PROJECT') if r['PROJECT_ID']==project['PROJECT_ID'])
        self.assertEqual(project_row['PROJECT_STATUS'],'已完成')
        data['VALIDATION_ID']=90002
        with self.assertRaises(ValueError):
            server.insert_business_row(self.db,'XIU_VALIDATION_RECORD',data)
        self.assertFalse(any(r['VALIDATION_ID']==90002 for r in self.db.get_table_rows('XIU_VALIDATION_RECORD')))

    def test_foreign_keys_named_and_complete(self):
        for table in self.db.catalog.tables:
            if not table.startswith('XIU_'): continue
            options=foreign_options(self.db,table)
            for fk in self.db.catalog.tables[table].foreign_keys:
                self.assertIn(fk.columns[0],options)
                self.assertEqual(len(options[fk.columns[0]]['options']),len(self.db.get_table_rows(fk.ref_table)))

    def prepare_acceptance(self):
        record=self.db.get_table_rows('XIU_VALIDATION_RECORD')[0]
        delivery=next(r for r in self.db.get_table_rows('XIU_DELIVERABLE') if r['DELIVERABLE_ID']==record['DELIVERABLE_ID'])
        project=next(r for r in self.db.get_table_rows('XIU_PROJECT') if r['PROJECT_ID']==delivery['PROJECT_ID'])
        self.db.update_row_by_pk('XIU_VALIDATION_RECORD',{'VALIDATION_ID':record['VALIDATION_ID']},{'VALIDATION_RESULT':'需修改'})
        self.db.update_row_by_pk('XIU_DELIVERABLE',{'DELIVERABLE_ID':delivery['DELIVERABLE_ID']},{'DELIVERABLE_STATUS':'已提交'})
        self.db.update_row_by_pk('XIU_PROJECT',{'PROJECT_ID':project['PROJECT_ID']},{'PROJECT_STATUS':'待验收'})
        return record,delivery,project

    def test_validation_updates_four_linked_records(self):
        record,delivery,project=self.prepare_acceptance()
        result=transition(self.db,'XIU_VALIDATION_RECORD',{'VALIDATION_ID':record['VALIDATION_ID']},'通过','需修改')
        self.assertEqual(len(result['changes']),4)
        for change in result['changes']:
            rows=self.db.get_table_rows(change['table'])
            row=next(r for r in rows if all(r[k]==v for k,v in change['pk'].items()))
            for k,v in change['updates'].items(): self.assertEqual(row[k],v)
        with self.assertRaises(ValueError):
            transition(self.db,'XIU_VALIDATION_RECORD',{'VALIDATION_ID':record['VALIDATION_ID']},'通过','需修改')

    def test_workflow_exception_compensates_all_changes(self):
        record,_,_=self.prepare_acceptance()
        before={t:self.db.get_table_rows(t) for t in ('XIU_VALIDATION_RECORD','XIU_DELIVERABLE','XIU_PROJECT','XIU_REQUIREMENT')}
        original=self.db.update_row_by_pk
        calls=0
        def fail_once(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==3: raise RuntimeError('injected write failure')
            return original(*args,**kwargs)
        with patch.object(self.db,'update_row_by_pk',side_effect=fail_once):
            with self.assertRaises(RuntimeError):
                transition(self.db,'XIU_VALIDATION_RECORD',{'VALIDATION_ID':record['VALIDATION_ID']},'通过','需修改')
        for t,rows in before.items(): self.assertEqual(self.db.get_table_rows(t),rows)


class EmptyFrameworkAPI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.previous=(server.DB_PATH,server.db)
        server.DB_PATH=str(Path(self.tmp.name)/'empty.gcdb')
        server.db=None
        self.client=TestClient(server.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        server.DB_PATH,server.db=self.previous
        self.tmp.cleanup()

    def test_empty_startup_22_tables_view_sequence_and_reopen(self):
        eng=server.get_db()
        self.assertEqual(len(eng.catalog.tables),22)
        self.assertEqual(len(eng.catalog.views),1)
        self.assertEqual(len(eng.catalog.sequences),1)
        self.assertTrue(all(not eng.get_table_rows(t) for t in eng.catalog.tables))
        self.assertEqual(self.client.get('/api/gis/overview').json()['orders'],[])
        self.assertEqual(self.client.post('/api/gis/shortest-path',json={}).status_code,422)
        self.assertEqual(self.client.get('/api/gis/order-heatmap').json()['points'],[])
        self.assertEqual(self.client.get('/api/tables/XIU_PROJECT/foreign-options').json()['DEVELOPER_ID']['options'],[])
        for url,payload in [('/api/gis/dbscan',{}),('/api/gis/kmeans',{}),('/api/gis/knn',{'lon':114,'lat':30}),('/api/gis/buffer',{'lon':114,'lat':30})]:
            self.assertEqual(self.client.post(url,json=payload).status_code,200,url)
        for url in ['/api/gis/voronoi','/api/gis/delaunay','/api/gis/convex-hull','/api/gis/audit-orders']:
            self.assertEqual(self.client.get(url).status_code,200,url)
        eng.close(); server.db=None
        self.assertTrue(all(not server.get_db().get_table_rows(t) for t in server.get_db().catalog.tables))

    def test_polygon_valid_invalid_and_index_sync(self):
        req={'area_id':1,'area_name':'空库测试片区','points':[[114,30],[114.1,30],[114.1,30.1],[114,30.1]]}
        self.assertEqual(self.client.post('/api/gis/service-areas',json=req).status_code,200)
        self.assertEqual(len(self.client.get('/api/gis/overview').json()['areas']),1)
        bad=dict(req,area_id=2,points=[[114,30],[114.1,30.1],[114.1,30],[114,30.1]])
        self.assertEqual(self.client.post('/api/gis/service-areas',json=bad).status_code,400)
        self.assertEqual(self.client.post('/api/gis/service-areas',json=req).status_code,400)
        self.assertEqual(len(server.get_db().get_table_rows('S2_SERVICE_AREA')),1)

    def test_export_unicode_csv_roundtrip_and_formula_safety(self):
        features=[{'type':'Feature','geometry':{'type':'Point','coordinates':[114,30]},'properties':{'名称':'中文,含逗号','内容':'=1+1'}}]
        geo=self.client.post('/api/gis/export',json={'features':features}).json()
        self.assertEqual(geo['features'],features)
        response=self.client.post('/api/gis/export',json={'features':features,'format':'csv'})
        rows=list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertEqual(rows[0]['名称'],'中文,含逗号')
        self.assertEqual(rows[0]['内容'],"'=1+1")
        self.assertEqual(self.client.post('/api/gis/export',json={'features':features,'format':'exe'}).status_code,400)


if __name__=='__main__': unittest.main(verbosity=2)
