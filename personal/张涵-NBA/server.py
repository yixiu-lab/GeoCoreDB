"""NBA MIS 业务服务：页面 → NBA 业务适配 → GeoCoreDB HTTP 服务。"""
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
import argparse
import json
from engine import SCHEMA
from geocore_adapter import GeoCoreAdapter
from performance import save_performance
from seed import dataset

ROOT=Path(__file__).resolve().parent


def serve(port=8765, data_dir=None, backend='geocore', geocore_url=None):
    if backend=='file':
        from engine import FileDatabase
        db=FileDatabase(data_dir or ROOT/'data')
        db.initialize(dataset())
    else:
        db=GeoCoreAdapter(geocore_url)
    class Handler(BaseHTTPRequestHandler):
        def respond(self, obj, status=200):
            raw=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self):
            try:
                parsed=urlparse(self.path)
                args={k:v[0] for k,v in parse_qs(parsed.query).items()}
                if parsed.path=='/api/schema': return self.respond({'ok':True,'data':SCHEMA})
                if parsed.path=='/api/health':
                    health=db.health() if backend=='geocore' else {'generation':db.generation().name}
                    return self.respond({'ok':True,'data':{'engine':'GeoCoreDB' if backend=='geocore' else 'Atlas FileDB 1.0','backend':backend,'service':getattr(db,'url',None),'database':health}})
                if parsed.path=='/api/query': return self.respond({'ok':True,'data':db.query(args.pop('kind','view'),args)})
                if parsed.path=='/api/snapshot': return self.respond({'ok':True,'data':db.snapshot()})
                assets={'/':('index.html','text/html'),'/app.js':('app.js','application/javascript'),'/style.css':('style.css','text/css'),'/refine.css':('refine.css','text/css'),'/refine.js':('refine.js','application/javascript'),'/workspace.js':('workspace.js','application/javascript'),'/workspace.css':('workspace.css','text/css'),'/finish.css':('finish.css','text/css'),'/finish.js':('finish.js','application/javascript'),'/performance.js':('performance.js','application/javascript'),'/us-states.geojson':('us-states.geojson','application/geo+json')}
                if parsed.path not in assets: return self.respond({'ok':False,'error':'NOT_FOUND'},404)
                name,mime=assets[parsed.path]; raw=(ROOT/'web'/name).read_bytes()
                self.send_response(200); self.send_header('Content-Type',mime+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            except (ValueError,KeyError,TypeError) as e: self.respond({'ok':False,'error':str(e)},400)
        def do_POST(self):
            try:
                if self.headers.get('Origin') not in (None,f'http://127.0.0.1:{port}',f'http://localhost:{port}'):
                    return self.respond({'ok':False,'error':'无效来源'},403)
                route=urlparse(self.path).path
                if route not in ('/api/mutate','/api/performance'): return self.respond({'ok':False,'error':'NOT_FOUND'},404)
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=100000: raise ValueError('请求体大小无效')
                body=json.loads(self.rfile.read(length))
                result=save_performance(db,body) if route=='/api/performance' else db.mutate(body['table'],body['operation'],body.get('row'),body.get('id'))
                self.respond({'ok':True,'data':result})
            except (ValueError,KeyError,TypeError) as e: self.respond({'ok':False,'error':str(e)},400)
    print(f'NBA ATLAS: http://127.0.0.1:{port}  (Ctrl+C stop)',flush=True)
    HTTPServer(('127.0.0.1',port),Handler).serve_forever()


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8765); parser.add_argument('--data-dir')
    parser.add_argument('--backend',choices=('geocore','file'),default='geocore'); parser.add_argument('--geocore-url')
    opts=parser.parse_args(); serve(opts.port,opts.data_dir,opts.backend,opts.geocore_url)
