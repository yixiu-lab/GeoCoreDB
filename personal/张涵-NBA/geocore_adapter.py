"""NBA 业务接口适配：只经 HTTP 调用 GeoCoreDB，不直接打开数据库文件。"""
import json
import math
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from engine import SCHEMA

TABLES = {name: 'NBA_' + name.upper() for name in SCHEMA}
VIEW_SQL = """SELECT P.ID AS ID, P.NAME AS NAME, P.ENGLISH AS ENGLISH,
 P.POSITION AS POSITION, P.HEIGHT_CM AS HEIGHT_CM, P.COUNTRY AS COUNTRY,
 T.NAME AS TEAM, T.ABBR AS ABBR, T.COLOR AS COLOR,
 SE.NAME AS SEASON, SE.ID AS SEASON_ID, ST.ID AS STINT_ID,
 X.GAMES AS GAMES, X.POINTS AS POINTS, X.REBOUNDS AS REBOUNDS, X.ASSISTS AS ASSISTS
 FROM NBA_PLAYERS P JOIN NBA_STINTS ST ON P.ID = ST.PLAYER_ID
 JOIN NBA_TEAMS T ON T.ID = ST.TEAM_ID
 JOIN NBA_SEASONS SE ON SE.ID = ST.SEASON_ID
 JOIN NBA_STATS X ON X.STINT_ID = ST.ID"""


def literal(value):
    """GeoCoreDB 当前 HTTP SQL 接口没有绑定参数；集中编码字符串字面量。"""
    return "'" + str(value).replace("'", "''") + "'"


class GeoCoreAdapter:
    def __init__(self, url=None):
        self.url = (url or os.environ.get('NBA_GEOCORE_URL', 'http://127.0.0.1:8000')).rstrip('/')

    def request(self, path, body=None, method=None):
        raw = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        request = Request(self.url + path, data=raw, method=method or ('GET' if raw is None else 'POST'), headers={'Content-Type':'application/json'})
        try:
            with urlopen(request, timeout=30) as response:
                result = json.load(response)
            if result.get('ok') is False:
                raise ValueError(result.get('message', result.get('error', 'GeoCoreDB 执行失败')))
            return result
        except HTTPError as error:
            try:
                details = json.load(error).get('detail', str(error))
            except (ValueError, TypeError):
                details = str(error)
            raise ValueError('GeoCoreDB：' + str(details)) from error
        except (URLError, TimeoutError) as error:
            raise ValueError('GeoCoreDB 服务未连接，请先启动 127.0.0.1:8000 的数据库服务。') from error

    def health(self):
        return self.request('/api/health')

    def read(self, table):
        if table not in TABLES:
            raise ValueError('未知 NBA 数据表')
        rows = self.request('/api/tables/' + TABLES[table])['rows']
        result=[{field:row.get(field.upper()) for field in SCHEMA[table]['fields']} for row in rows]
        return sorted(result,key=lambda r:r['start_year'] if table=='seasons' else r['id'])

    def snapshot(self):
        # 当前 GeoCoreDB 没有多表快照 HTTP API；串行读取，不宣称跨请求事务快照。
        return {table:self.read(table) for table in SCHEMA}

    def sql(self, statement):
        result = self.request('/api/sql', {'sql':statement})
        result['rows'] = [{key.lower():value for key,value in row.items()} for row in result.get('rows', [])]
        return result

    @staticmethod
    def result(response):
        return {'rows':response['rows'], 'trace':f"GeoCoreDB SQL · {response.get('row_count', len(response['rows']))} 行 · 扫描 {response.get('rows_scanned', 0)} 条 · {response.get('elapsed_ms', 0)} ms",
                'sql':response.get('sql'), 'plan':response.get('explain_plan'),
                'elapsed_ms':response.get('elapsed_ms'), 'buffer_pool':response.get('buffer_pool_stats')}

    def query(self, kind, args):
        season = literal(args.get('season', 'S2024'))
        if kind == 'table':
            return {'rows':self.read(args.get('table', 'players')), 'trace':'GeoCoreDB 表接口 /api/tables/NBA_*'}
        if kind == 'index':
            table, mode = args.get('table', 'players'), args.get('mode', 'binary')
            if table not in TABLES or mode not in ('hash','binary'):
                raise ValueError('未知索引查询')
            low = literal(args.get('low', 'P001'))
            predicate = f"ID = {low}" if mode == 'hash' else f"ID BETWEEN {low} AND {literal(args.get('high') or args.get('low','P001'))}"
            statement = f'SELECT * FROM {TABLES[table]} WHERE {predicate} ORDER BY ID'
        elif kind == 'aggregate':
            statement = f"SELECT TEAM, COUNT(ID) AS PLAYERS, AVG(POINTS) AS AVG_POINTS FROM NBA_PLAYER_SEASON_V WHERE SEASON_ID = {season} GROUP BY TEAM ORDER BY AVG_POINTS DESC"
        elif kind == 'nested':
            statement = f"SELECT * FROM NBA_PLAYER_SEASON_V WHERE SEASON_ID = {season} AND POINTS > (SELECT AVG(POINTS) FROM NBA_PLAYER_SEASON_V WHERE SEASON_ID = {season}) ORDER BY POINTS DESC"
        elif kind in ('view', 'join'):
            # 连接查询直接执行五表 SQL；视图查询由 GeoCoreDB 视图引擎展开。
            source = f'SELECT * FROM NBA_PLAYER_SEASON_V' if kind == 'view' else VIEW_SQL
            field_season = 'SEASON_ID' if kind == 'view' else 'SE.ID'
            statement = source + f' WHERE {field_season} = {season}'
            keyword = args.get('q','').strip()
            if keyword:
                columns = ['NAME','ENGLISH','TEAM'] if kind == 'view' else ['P.NAME','P.ENGLISH','T.NAME']
                value = literal('%' + keyword.upper() + '%')
                statement += ' AND (' + ' OR '.join(f'{c} LIKE {value}' for c in columns) + ')'
            if args.get('team'):
                statement += ' AND ' + ('ABBR' if kind == 'view' else 'T.ABBR') + ' = ' + literal(args['team'])
            statement += ' ORDER BY ' + ('POINTS' if kind == 'view' else 'X.POINTS') + ' DESC'
        elif kind == 'spatial':
            # GeoCoreDB 的空间距离为平面欧氏距离；经纬度球面 km 不能直接套其企业 GIS 接口。
            # 点存储由 GeoCoreDB 负责，NBA 业务层继续按 Haversine 计算 km。
            lon,lat,radius = float(args.get('lon',-118.27)),float(args.get('lat',34.04)),float(args.get('radius',1500))
            if not all(math.isfinite(v) for v in (lon,lat,radius)) or not(-180<=lon<=180 and -90<=lat<=90 and radius>=0):
                raise ValueError('空间参数无效')
            rows=[]
            for row in self.read('arenas'):
                a,b=math.radians(lat),math.radians(row['latitude'])
                h=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(row['longitude']-lon)/2)**2
                distance=6371*2*math.asin(math.sqrt(min(1,h)))
                if distance<=radius:
                    rows.append({**row,'distance_km':round(distance,1)})
            return {'rows':sorted(rows,key=lambda r:r['distance_km']), 'trace':'GeoCoreDB 球馆点数据 → NBA 业务层 Haversine 球面近似距离 / km'}
        else:
            raise ValueError('未知查询类型')
        response = self.sql(statement)
        if kind == 'index':
            # 索引工作台没有依赖过往 .data 的字节偏移，展示当前数据库真实执行计划。
            response['rows']=[{k:v for k,v in row.items() if k in SCHEMA[table]['fields']} for row in response['rows']]
        if kind=='aggregate':
            for row in response['rows']:
                row['avg_points']=round(row['avg_points'],2)
        response['sql']=statement
        result=self.result(response)
        if kind=='index':
            result['offsets']=[]
        return result

    def mutate(self, table, operation, row=None, record_id=None):
        if table not in TABLES or operation not in ('insert','update','delete'):
            raise ValueError('未知 NBA 数据操作')
        path='/api/tables/'+TABLES[table]
        if operation=='delete':
            self.request(path, {'pk':{'ID':record_id}}, 'DELETE')
        else:
            if not isinstance(row,dict) or set(row)!=set(SCHEMA[table]['fields']):
                raise ValueError('记录字段与 NBA 表结构不一致')
            for field,kind in SCHEMA[table]['fields'].items():
                value=row[field]
                valid = (kind=='str' and isinstance(value,str) and bool(value.strip())) or (kind=='int' and type(value) is int) or (kind=='float' and type(value) in (int,float) and math.isfinite(value))
                if not valid:
                    raise ValueError(field+' 的类型或值不正确')
            if operation=='update' and row['id']!=record_id:
                raise ValueError('更新不可修改主键')
            data={k.upper():v for k,v in row.items()}
            if table=='arenas':
                if not (-180<=row['longitude']<=180 and -90<=row['latitude']<=90):
                    raise ValueError('经纬度超出范围')
                data['GEOM']={'sdo_gtype':2001,'sdo_srid':4326,'sdo_point':[row['longitude'],row['latitude'],None],'sdo_elem_info':[],'sdo_ordinates':[]}
            if operation=='insert':
                self.request(path, {'data':data,'auto_seq':False}, 'POST')
            else:
                self.request(path, {'pk':{'ID':record_id},'updates':data}, 'PUT')
        return {'affected':1,'backend':'GeoCoreDB'}
