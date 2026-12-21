"""Optional browser acceptance test: pip install -r requirements-dev.txt.
Uses the installed Edge browser, a temporary seeded DB and a private server port.
"""
from __future__ import annotations
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from data.seed_database import seed_all
from playwright.sync_api import sync_playwright


class BrowserAcceptance(unittest.TestCase):
    def test_three_workbenches(self):
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'ui.gcdb')
            with contextlib.redirect_stdout(io.StringIO()): seed_all(path).close()
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            env=dict(os.environ,GEOCOREDB_PATH=path)
            with open(Path(folder)/'server.log','w',encoding='utf-8') as log:
                proc=subprocess.Popen([sys.executable,'-m','uvicorn','server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                try:
                    url=f'http://127.0.0.1:{port}'
                    for _ in range(100):
                        try:
                            urllib.request.urlopen(url+'/api/health',timeout=1).close(); break
                        except Exception: time.sleep(.1)
                    else: self.fail('Server failed to start')
                    with sync_playwright() as p:
                        browser=p.chromium.launch(channel='msedge',headless=True)
                        page=browser.new_page(viewport={'width':1600,'height':1000},device_scale_factor=1)
                        errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
                        page.goto(url)
                        page.wait_for_function("document.getElementById('global-status').textContent !== '加载中...'")
                        page.locator('#sql-input').fill('SELECT customer_id,customer_name FROM S2_CUSTOMER LIMIT 2')
                        page.get_by_role('button',name='执行 SQL',exact=True).click()
                        page.wait_for_function("document.querySelectorAll('#sql-result-wrap tbody tr').length===2")
                        page.locator('.nav-tab').nth(1).click()
                        page.wait_for_function('gisState.overview !== null')
                        page.locator('#gis-mode').select_option('DRAW')
                        page.locator('#area-new-id').fill('9001')
                        page.locator('#area-new-name').fill('浏览器临时绘制片区')
                        canvas=page.locator('#gis-canvas')
                        for x,y in [(180,130),(290,130),(290,235),(180,235)]:canvas.click(position={'x':x,'y':y})
                        self.assertEqual(page.evaluate('gisState.draftRing.length'),4)
                        page.get_by_role('button',name='撤销顶点',exact=True).click()
                        self.assertEqual(page.evaluate('gisState.draftRing.length'),3)
                        canvas.click(position={'x':180,'y':235})
                        page.get_by_role('button',name='完成绘面',exact=True).click()
                        page.wait_for_function("gisState.overview.areas.some(a=>a.AREA_ID===9001)")
                        page.locator('#heat-enabled').check()
                        page.wait_for_function('gisState.heatmap !== null')
                        self.assertGreater(page.evaluate('gisState.heatmap.total_amount'),0)
                        for name in ['runBufferAt','runKnnAt','runConvexHull','runCrossAreaAudit','runVoronoi','runDelaunay','runDbscan','runKmeans','runShortestPath']:
                            page.evaluate("async name => {if(name==='runBufferAt'||name==='runKnnAt')await window[name](114.4,30.5);else await window[name]();}",name)
                            with page.expect_download() as download:
                                page.get_by_role('button',name='导出 GeoJSON',exact=True).click()
                            dest=Path(folder)/f'{name}.geojson';download.value.save_as(dest)
                            data=json.loads(dest.read_text(encoding='utf-8'))
                            self.assertEqual(data['type'],'FeatureCollection')
                        screenshots=ROOT/'docs'/'b-verification';screenshots.mkdir(exist_ok=True)
                        page.screenshot(path=str(screenshots/'gis.png'),full_page=True)
                        page.locator('.nav-tab').nth(2).click()
                        page.wait_for_function("Object.keys(workflowDefs).length > 0")
                        page.evaluate("loadGenericXiuTable('XIU_PROJECT')")
                        page.evaluate("openXiuCreateModal()")
                        self.assertEqual(page.locator('#xiu-modal-fields select').count(),2)
                        names=page.locator('select[data-col="DEVELOPER_ID"] option').all_text_contents()
                        self.assertTrue(any('（' in x for x in names))
                        page.screenshot(path=str(screenshots/'foreign-options.png'),full_page=True)
                        page.evaluate('closeXiuModal()')
                        self.assertEqual(errors,[])
                        browser.close()
                finally:
                    proc.terminate()
                    proc.wait(timeout=15)


if __name__=='__main__':unittest.main(verbosity=2)
