"""自主文件数据库：不可变数据代 + 原子 CURRENT 指针，磁盘有序/散列索引。"""
import json
import os
import uuid
import threading
import math
from pathlib import Path
from bisect import bisect_left, bisect_right


SCHEMA = {
    'players': {'label':'球员', 'fields':{'id':'str','name':'str','english':'str','position':'str','height_cm':'int','country':'str'}, 'fk':{}},
    'profiles': {'label':'球员档案', 'fields':{'id':'str','birth_date':'str','draft_year':'int','bio':'str'}, 'fk':{'id':'players'}},
    'arenas': {'label':'球馆', 'fields':{'id':'str','name':'str','city':'str','longitude':'float','latitude':'float','capacity':'int'}, 'fk':{}},
    'teams': {'label':'球队', 'fields':{'id':'str','name':'str','abbr':'str','conference':'str','color':'str','arena_id':'str'}, 'fk':{'arena_id':'arenas'}},
    'seasons': {'label':'赛季', 'fields':{'id':'str','name':'str','start_year':'int'}, 'fk':{}},
    'stints': {'label':'效力经历', 'fields':{'id':'str','player_id':'str','team_id':'str','season_id':'str','jersey':'int'}, 'fk':{'player_id':'players','team_id':'teams','season_id':'seasons'}},
    'stats': {'label':'赛季表现', 'fields':{'id':'str','stint_id':'str','games':'int','points':'float','rebounds':'float','assists':'float'}, 'fk':{'stint_id':'stints'}},
    'awards': {'label':'荣誉类型', 'fields':{'id':'str','name':'str','description':'str'}, 'fk':{}},
    'honors': {'label':'球员荣誉', 'fields':{'id':'str','player_id':'str','award_id':'str','season_id':'str'}, 'fk':{'player_id':'players','award_id':'awards','season_id':'seasons'}},
}


def quicksort(items):
    if len(items) < 2:
        return items
    pivot = items[len(items)//2]['key']
    return quicksort([i for i in items if i['key'] < pivot]) + [i for i in items if i['key'] == pivot] + quicksort([i for i in items if i['key'] > pivot])


def bucket(key):
    """非密码学散列，仅用于文件索引分桶；跨进程稳定。"""
    value = 0
    for byte in str(key).encode('utf-8'):
        value = (value * 131 + byte) % 97
    return str(value)


class FileDatabase:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def generation(self):
        return self.root / (self.root/'CURRENT').read_text().strip()

    def read(self, table, directory=None):
        if table not in SCHEMA:
            raise ValueError('未知数据表')
        directory = directory or self.generation()
        with (directory/f'{table}.data').open('rb') as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def snapshot(self):
        directory = self.generation()
        return {table:self.read(table, directory) for table in SCHEMA}

    def validate(self, tables):
        for table, schema in SCHEMA.items():
            ids = set()
            for row in tables[table]:
                if set(row) != set(schema['fields']):
                    raise ValueError(f'{table} 字段必须与模式一致')
                for field, kind in schema['fields'].items():
                    value = row[field]
                    good = (kind == 'str' and isinstance(value,str) and bool(value.strip())) or (kind == 'int' and type(value) is int) or (kind == 'float' and type(value) in (int,float) and math.isfinite(value))
                    if not good:
                        raise ValueError(f'{table}.{field} 类型或值无效')
                if row['id'] in ids:
                    raise ValueError('主键重复：'+row['id'])
                ids.add(row['id'])
                for field, target in schema['fk'].items():
                    if not any(r['id']==row[field] for r in tables[target]):
                        raise ValueError(f'外键约束：{table}.{field} 引用了不存在的 {target}')
                for field in ('games','points','rebounds','assists','capacity','height_cm','jersey'):
                    if field in row and row[field] < 0:
                        raise ValueError(field+' 不能为负数')
                if table == 'arenas' and not (-180<=row['longitude']<=180 and -90<=row['latitude']<=90):
                    raise ValueError('经纬度超出范围')
        for table, fields in [('stats',('stint_id',)),('stints',('player_id','team_id','season_id')),('honors',('player_id','award_id','season_id'))]:
            keys=[tuple(r[f] for f in fields) for r in tables[table]]
            if len(keys)!=len(set(keys)):
                raise ValueError(f'{table} 唯一约束冲突：{fields}')

    def commit(self, tables):
        """完整快照写入新目录，fsync 后替换指针；旧代保留便于恢复。"""
        self.validate(tables)
        generation = 'g_'+uuid.uuid4().hex
        directory = self.root/generation
        directory.mkdir()
        for table, rows in tables.items():
            entries=[]
            with (directory/f'{table}.data').open('wb') as stream:
                for row in rows:
                    offset=stream.tell()
                    payload=(json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8')
                    stream.write(payload)
                    entries.append({'key':row['id'],'offset':offset,'length':len(payload)})
                stream.flush(); os.fsync(stream.fileno())
            hashed={}
            for entry in entries:
                hashed.setdefault(bucket(entry['key']),[]).append(entry)
            for suffix, data in [('sorted.idx',quicksort(entries)),('hash.idx',hashed)]:
                with (directory/f'{table}.{suffix}').open('w',encoding='utf-8') as stream:
                    json.dump(data,stream,ensure_ascii=False)
                    stream.flush(); os.fsync(stream.fileno())
        pointer=self.root/'CURRENT.next'
        with pointer.open('w',encoding='utf-8') as stream:
            stream.write(generation); stream.flush(); os.fsync(stream.fileno())
        os.replace(pointer,self.root/'CURRENT')
        return generation

    def initialize(self, tables):
        with self.lock:
            if not (self.root/'CURRENT').exists():
                self.commit(tables)

    def lookup(self, table, low, high=None, mode='binary'):
        if table not in SCHEMA or mode not in ('binary','hash'):
            raise ValueError('无效索引查询')
        directory=self.generation()
        if mode=='hash':
            index=json.loads((directory/f'{table}.hash.idx').read_text(encoding='utf-8'))
            selected=[e for e in index.get(bucket(low),[]) if e['key']==low]
            trace=f'散列分桶 {bucket(low)} → 桶内比较 → seek；查询期间不扫描数据文件'
        else:
            index=json.loads((directory/f'{table}.sorted.idx').read_text(encoding='utf-8'))
            keys=[e['key'] for e in index]
            selected=index[bisect_left(keys,low):bisect_right(keys,high if high is not None else low)]
            trace='加载磁盘有序索引 → 二分左右边界 → 按字节偏移 seek → 读取记录'
        rows=[]
        with (directory/f'{table}.data').open('rb') as stream:
            for entry in selected:
                stream.seek(entry['offset']); rows.append(json.loads(stream.read(entry['length'])))
        return {'rows':rows,'trace':trace,'offsets':[e['offset'] for e in selected]}

    def mutate(self, table, operation, row=None, record_id=None):
        if table not in SCHEMA or operation not in ('insert','update','delete'):
            raise ValueError('无效操作')
        with self.lock:
            tables=self.snapshot()
            if operation=='insert':
                tables[table].append(row)
            else:
                matches=[i for i,r in enumerate(tables[table]) if r['id']==record_id]
                if not matches:
                    raise ValueError('记录不存在')
                if operation=='delete':
                    tables[table].pop(matches[0])
                else:
                    if row['id']!=record_id:
                        raise ValueError('修改时不可更改主键')
                    tables[table][matches[0]]=row
            generation=self.commit(tables)
            return {'affected':1,'generation':generation}

    def view(self, tables=None):
        """逻辑视图消解：每次执行连接，不存储冗余结果表。"""
        t=tables or self.snapshot()
        players={r['id']:r for r in t['players']}
        teams={r['id']:r for r in t['teams']}
        stats={r['stint_id']:r for r in t['stats']}
        seasons={r['id']:r for r in t['seasons']}
        result=[]
        for stint in t['stints']:
            if stint['id'] not in stats: continue
            p,team,s=players[stint['player_id']],teams[stint['team_id']],stats[stint['id']]
            result.append({**p,'team':team['name'],'abbr':team['abbr'],'color':team['color'],'season':seasons[stint['season_id']]['name'],'season_id':stint['season_id'],'stint_id':stint['id'],**{f:s[f] for f in ('games','points','rebounds','assists')}})
        return result

    def query(self, kind, args):
        if kind=='index':
            return self.lookup(args.get('table','players'),args.get('low','P001'),args.get('high') or None,args.get('mode','binary'))
        t=self.snapshot()
        if kind=='table':
            name=args.get('table','players')
            if name not in SCHEMA: raise ValueError('未知表')
            return {'rows':t[name],'trace':'顺序扫描当前快照'}
        rows=self.view(t)
        season=args.get('season','S2024')
        rows=[r for r in rows if r['season_id']==season]
        trace='球员、效力经历、球队、赛季表现、赛季：构建主键散列表并连接'
        if kind=='nested':
            mean=sum(r['points'] for r in rows)/max(len(rows),1)
            rows=[r for r in rows if r['points']>mean]
            trace=f'子查询计算当前赛季均值 {mean:.2f} → 外层筛选高于均值的表现'
        elif kind=='aggregate':
            groups={}
            for r in rows: groups.setdefault(r['team'],[]).append(r['points'])
            rows=[{'team':k,'players':len(v),'avg_points':round(sum(v)/len(v),2)} for k,v in groups.items()]
            return {'rows':sorted(rows,key=lambda r:r['avg_points'],reverse=True),'trace':'散列表分组 → COUNT / AVG → 降序排序'}
        elif kind=='spatial':
            lon,lat,radius=float(args.get('lon',-118.27)),float(args.get('lat',34.04)),float(args.get('radius',1500))
            if not (-180<=lon<=180 and -90<=lat<=90 and math.isfinite(radius) and radius>=0): raise ValueError('空间参数无效')
            rows=[]
            for arena in t['arenas']:
                a,b=math.radians(lat),math.radians(arena['latitude'])
                h=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(arena['longitude']-lon)/2)**2
                distance=6371*2*math.asin(math.sqrt(min(1,h)))
                if distance<=radius: rows.append({**arena,'distance_km':round(distance,1)})
            return {'rows':sorted(rows,key=lambda r:r['distance_km']),'trace':'WGS84 点坐标 → Haversine 球面距离近似 → 半径筛选（全扫描）'}
        elif kind not in ('view','join'):
            raise ValueError('未知查询类型')
        keyword=args.get('q','').casefold()
        team=args.get('team','')
        rows=[r for r in rows if (not keyword or keyword in (r['name']+r['english']+r['team']).casefold()) and (not team or r['abbr']==team)]
        return {'rows':sorted(rows,key=lambda r:r['points'],reverse=True),'trace':trace}
