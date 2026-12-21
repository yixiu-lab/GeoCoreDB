"""兼容本地相邻GeoCoreDB目录，以及仓库中的独立个人项目目录。"""
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def geocore_repository():
    candidates=[]
    if os.environ.get('NBA_GEOCORE_REPO'):
        candidates.append(Path(os.environ['NBA_GEOCORE_REPO']))
    candidates.append(ROOT.parent/'GeoCoreDB')
    candidates.extend(ROOT.parents)
    for candidate in candidates:
        if (candidate/'geocoredb'/'database.py').exists() and (candidate/'server.py').exists():
            return candidate.resolve()
    raise RuntimeError('找不到GeoCoreDB源码。请将项目放在GeoCoreDB仓库内，或设置NBA_GEOCORE_REPO。')


def environment_python():
    for relative in ('.venv-geocore/Scripts/python.exe','.venv-geocore/bin/python'):
        candidate=ROOT/relative
        if candidate.exists():return candidate
    return ROOT/'.venv-geocore'/'Scripts'/'python.exe'
