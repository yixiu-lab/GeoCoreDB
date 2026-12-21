"""对接验收：两个本机服务运行时执行；临时记录用独立编号并清理。"""
import json
import math
import uuid
from urllib.request import Request,urlopen
from geocore_adapter import GeoCoreAdapter
from engine import FileDatabase,SCHEMA
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def nba(path,body=None):
    raw=None if body is None else json.dumps(body,ensure_ascii=False).encode('utf-8')
    request=Request('http://127.0.0.1:8765'+path,data=raw,headers={'Content-Type':'application/json'})
    with urlopen(request,timeout=30) as response:
        result=json.load(response)
    assert result['ok'],result
    return result['data']


def run():
    adapter=GeoCoreAdapter()
    assert nba('/api/health')['backend']=='geocore'
    source=FileDatabase(ROOT/'data').snapshot() if (ROOT/'data'/'CURRENT').exists() else json.loads((ROOT/'data'/'nba_snapshot.json').read_text(encoding='utf-8'))
    migrated=nba('/api/snapshot')
    for table in SCHEMA:
        by_id={r['id']:r for r in migrated[table]}
        assert all(by_id.get(r['id'])==r for r in source[table]),table
    expected_view=FileDatabase(ROOT/'data').view(migrated)
    expected_view=[r for r in expected_view if r['season_id']=='S2024']
    for kind in ('view','join'):
        actual=nba('/api/query?kind='+kind)['rows']
        assert sorted(expected_view,key=str)==sorted(actual,key=str),kind
    mean=sum(r['points'] for r in expected_view)/len(expected_view)
    expected_nested=[r for r in expected_view if r['points']>mean]
    assert sorted(expected_nested,key=str)==sorted(nba('/api/query?kind=nested')['rows'],key=str)
    groups={}
    for row in expected_view:groups.setdefault(row['team'],[]).append(row['points'])
    expected_aggregate=[{'team':team,'players':len(v),'avg_points':round(sum(v)/len(v),2)} for team,v in groups.items()]
    assert sorted(expected_aggregate,key=str)==sorted(nba('/api/query?kind=aggregate')['rows'],key=str)
    assert nba('/api/query?kind=index&mode=binary&low=P001&high=P005')['rows'].__len__()==5
    indexed=nba('/api/query?kind=index&mode=hash&low=P002')
    assert len(indexed['rows'])==1 and indexed['rows'][0]['id']=='P002'
    assert 'HashIndexLookup' in json.dumps(indexed['plan'])
    assert 'BPlusTreeScan' in json.dumps(nba('/api/query?kind=index&mode=binary&low=P001&high=P005')['plan'])
    assert adapter.query('view',{'q':'库里'})['rows'][0]['id']=='P002'
    assert adapter.query('view',{'q':"x' OR '1'='1"})['rows']==[]
    test_id='P_TEST_'+uuid.uuid4().hex[:8]
    player=dict(id=test_id,name='对接验收',english="Test O'Neal",position='PG',height_cm=190,country='CN')
    profile=dict(id=test_id,birth_date='2000-01-01',draft_year=2020,bio='临时验收记录')
    try:
        nba('/api/mutate',{'table':'players','operation':'insert','row':player})
        assert any(r['ID']==test_id for r in adapter.request('/api/tables/NBA_PLAYERS')['rows'])
        player['name']='已更新的验收记录'
        nba('/api/mutate',{'table':'players','operation':'update','id':test_id,'row':player})
        assert adapter.query('index',{'mode':'hash','low':test_id})['rows'][0]['name']==player['name']
        adapter.mutate('profiles','insert',profile)
        try:
            adapter.mutate('players','delete',record_id=test_id)
        except ValueError:
            pass
        else:
            raise AssertionError('外键未阻止删除父记录')
    finally:
        for table in ('profiles','players'):
            try:adapter.mutate(table,'delete',record_id=test_id)
            except ValueError:pass
    assert not adapter.query('index',{'mode':'hash','low':test_id})['rows']
    # 验证实际 SDO_GEOMETRY，而非只迁入经纬度文本。
    arenas=adapter.request('/api/tables/NBA_ARENAS')['rows']
    assert len(arenas)==len(migrated['arenas'])
    for arena in arenas:
        assert arena['GEOM']['sdo_gtype']==2001
        assert math.isclose(arena['GEOM']['sdo_point'][0],arena['LONGITUDE'])
    print('PASS: full migration, HTTP CRUD, foreign keys, join/view/nested/aggregate SQL, B+ tree, hash, literal escaping, SDO points')


if __name__=='__main__':
    run()
