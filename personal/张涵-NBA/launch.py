"""启动共用 GeoCoreDB 服务与独立 NBA MIS；已运行的匹配服务会被复用。"""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from urllib.request import urlopen
from urllib.error import URLError

ROOT=Path(__file__).resolve().parent
from project_paths import geocore_repository,environment_python
REPO=geocore_repository()
PYTHON=environment_python()
DB=ROOT/'data'/'geocore'/'nba.gcdb'


def get_json(url):
    try:
        with urlopen(url,timeout=2) as response:
            return json.load(response)
    except (URLError,TimeoutError,ValueError):
        return None


def port_open(port):
    with socket.socket() as s:
        return s.connect_ex(('127.0.0.1',port))==0


def start():
    if not PYTHON.exists():
        raise RuntimeError('缺少 .venv-geocore。请按 docs/GeoCoreDB接入.md 安装依赖。')
    if not DB.exists():
        subprocess.run([str(PYTHON),str(ROOT/'migrate_geocore.py')],cwd=ROOT,check=True)
    logs=ROOT/'logs';logs.mkdir(exist_ok=True)
    children=[]
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    try:
        health=get_json('http://127.0.0.1:8000/api/health')
        if health is None:
            if port_open(8000):
                raise RuntimeError('8000端口被其他程序占用，未启动新的数据库服务。')
            environment={**os.environ,'GEOCOREDB_PATH':str(DB)}
            log=(logs/'geocore-service.log').open('a',encoding='utf-8')
            children.append(subprocess.Popen([str(PYTHON),'-m','uvicorn','server:app','--host','127.0.0.1','--port','8000'],cwd=REPO,env=environment,stdout=log,stderr=log,creationflags=flags));log.close()
            for _ in range(60):
                if get_json('http://127.0.0.1:8000/api/health'):
                    break
                if children[-1].poll() is not None:
                    raise RuntimeError('GeoCoreDB 启动失败，请查看 logs/geocore-service.log。')
                time.sleep(.25)
            else:
                raise RuntimeError('GeoCoreDB 启动超时。')
        if get_json('http://127.0.0.1:8000/api/tables/NBA_PLAYERS') is None:
            raise RuntimeError('当前8000服务中缺少 NBA 表。请停止服务后运行迁移，不要重新初始化整个库。')
        business=get_json('http://127.0.0.1:8765/api/health')
        if business is None:
            if port_open(8765):
                raise RuntimeError('8765端口被其他程序占用，请先关闭原NBA服务。')
            log=(logs/'nba-service.log').open('a',encoding='utf-8')
            children.append(subprocess.Popen([str(PYTHON),str(ROOT/'server.py'),'--backend','geocore'],cwd=ROOT,stdout=log,stderr=log,creationflags=flags));log.close()
            for _ in range(60):
                business=get_json('http://127.0.0.1:8765/api/health')
                if business:
                    break
                if children[-1].poll() is not None:
                    raise RuntimeError('NBA 服务启动失败，请查看 logs/nba-service.log。')
                time.sleep(.25)
            else:
                raise RuntimeError('NBA 服务启动超时。')
        if business.get('data',{}).get('backend')!='geocore':
            raise RuntimeError('8765当前运行的是旧版文件库服务。请关闭旧窗口后重新启动。')
        webbrowser.open('http://127.0.0.1:8765/')
        print('张涵-NBA: http://127.0.0.1:8765/')
        print('GeoCoreDB: http://127.0.0.1:8000/docs')
        print('Services are running. Logs: '+str(logs))
    except Exception:
        # 只停止本次启动的子进程，不触碰已有服务。
        for child in children:
            child.terminate()
        raise


if __name__=='__main__':
    try:
        start()
    except Exception as error:
        print(str(error));sys.exit(1)
