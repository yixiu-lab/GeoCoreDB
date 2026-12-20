"""离线一次性迁移；须在 GeoCoreDB 服务停止时执行，绝不清库或覆盖原记录。"""
from pathlib import Path
import argparse
import json
import shutil
import sys
from datetime import datetime
from urllib.request import urlopen
from urllib.error import URLError

ROOT=Path(__file__).resolve().parent
from project_paths import geocore_repository
REPO=geocore_repository()
sys.path.insert(0,str(REPO))
from geocoredb.database import GeoCoreDB
from geocoredb.spatial.sdo_geometry import SDOGeometry
from engine import FileDatabase, SCHEMA
from enriched_seed import expanded_dataset
from geocore_adapter import TABLES, VIEW_SQL


def schema_statements():
    result=[]
    for table,definition in SCHEMA.items():
        fields=[]
        for field,kind in definition['fields'].items():
            sqltype='VARCHAR2(2000)' if field in ('bio','description') else ('VARCHAR2(160)' if kind=='str' else 'NUMBER(12)' if kind=='int' else 'NUMBER(14,4)')
            fields.append(f'{field.upper()} {sqltype} NOT NULL')
        if table=='arenas':
            fields.append('GEOM MDSYS.SDO_GEOMETRY NOT NULL')
        fields.append(f'CONSTRAINT PK_NBA_{table.upper()} PRIMARY KEY (ID)')
        for field,target in definition['fk'].items():
            fields.append(f'CONSTRAINT FK_NBA_{table.upper()}_{field.upper()} FOREIGN KEY ({field.upper()}) REFERENCES {TABLES[target]} (ID)')
        for field in ('games','points','rebounds','assists','capacity','height_cm','jersey'):
            if field in definition['fields']:
                fields.append(f'CONSTRAINT CK_NBA_{table.upper()}_{field.upper()} CHECK ({field.upper()} >= 0)')
        if table=='arenas':
            fields.extend(['CONSTRAINT CK_NBA_ARENAS_LON CHECK (LONGITUDE BETWEEN -180 AND 180)', 'CONSTRAINT CK_NBA_ARENAS_LAT CHECK (LATITUDE BETWEEN -90 AND 90)'])
        uniques={'stats':('stint_id',),'stints':('player_id','team_id','season_id'),'honors':('player_id','award_id','season_id')}
        if table in uniques:
            fields.append(f"CONSTRAINT UQ_NBA_{table.upper()} UNIQUE ({', '.join(f.upper() for f in uniques[table])})")
        result.append(f"CREATE TABLE {TABLES[table]} (\n  "+',\n  '.join(fields)+'\n)')
    for table in SCHEMA:
        result.append(f'CREATE INDEX IX_NBA_{table.upper()}_ID ON {TABLES[table]} (ID)')
    result.append('CREATE INDEX IX_NBA_STINT_PLAYER ON NBA_STINTS (PLAYER_ID)')
    result.append('CREATE INDEX IX_NBA_STATS_STINT ON NBA_STATS (STINT_ID)')
    result.append('CREATE INDEX IX_NBA_ARENA_GEOM ON NBA_ARENAS (GEOM) INDEXTYPE IS MDSYS.SPATIAL_INDEX')
    result.append("INSERT INTO USER_SDO_GEOM_METADATA (TABLE_NAME,COLUMN_NAME,DIMINFO,SRID) VALUES ('NBA_ARENAS','GEOM',MDSYS.SDO_DIM_ARRAY(MDSYS.SDO_DIM_ELEMENT('LON',-180,180,0.00001),MDSYS.SDO_DIM_ELEMENT('LAT',-90,90,0.00001)),4326)")
    result.append('CREATE OR REPLACE VIEW NBA_PLAYER_SEASON_V AS '+VIEW_SQL)
    return result


def migrate(destination=None):
    try:
        with urlopen('http://127.0.0.1:8000/api/health',timeout=1):
            raise RuntimeError('8000 端口数据库服务正在运行。请先停止，再离线迁移。')
    except URLError:
        pass
    target=Path(destination or ROOT/'data'/'geocore'/'nba.gcdb')
    target.parent.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_dir=ROOT/'versions'/('geocore_migration_'+stamp)
    backup_dir.mkdir(parents=True,exist_ok=False)
    if target.exists():
        shutil.copy2(target,backup_dir/target.name)
        if Path(str(target)+'.wal').exists():
            shutil.copy2(str(target)+'.wal',backup_dir/(target.name+'.wal'))
    else:
        shutil.copy2(REPO/'geocore.gcdb',target)
    source=FileDatabase(ROOT/'data').snapshot() if (ROOT/'data'/'CURRENT').exists() else json.loads((ROOT/'data'/'nba_snapshot.json').read_text(encoding='utf-8')) if (ROOT/'data'/'nba_snapshot.json').exists() else expanded_dataset()
    (backup_dir/'nba_source_snapshot.json').write_text(json.dumps(source,ensure_ascii=False,indent=2),encoding='utf-8')
    statements=schema_statements()
    (ROOT/'nba_geocore_schema.sql').write_text(';\n\n'.join(statements)+';\n',encoding='utf-8')
    db=GeoCoreDB(str(target))
    baseline={name:len(db.get_table_rows(name)) for name in db.catalog.tables if not name.startswith('NBA_')}
    try:
        for statement in statements:
            # GeoCoreDB CREATE TABLE 已有对象时为幂等；索引和视图按定义登记。
            db.execute(statement)
        report={}
        for table,rows in source.items():
            existing={r['ID']:r for r in db.get_table_rows(TABLES[table])}
            inserted=0
            for row in rows:
                if row['id'] in existing:
                    continue  # 重复执行绝不覆盖已迁移或之后编辑的记录。
                data={key.upper():value for key,value in row.items()}
                if table=='arenas':
                    data['GEOM']=SDOGeometry.point(row['longitude'],row['latitude'],srid=4326).to_dict()
                db.insert_row(TABLES[table],data)
                inserted+=1
            report[table]={'source_rows':len(rows),'inserted':inserted,'destination_rows':len(db.get_table_rows(TABLES[table]))}
        for name,count in baseline.items():
            if len(db.get_table_rows(name))!=count:
                raise RuntimeError('检测到非 NBA 表变化：'+name)
        db.close()
    except Exception:
        db.close()
        raise  # 保留迁移报告和源快照，可修正后重跑，不自动破坏性回退。
    payload={'target':str(target),'source_snapshot':str(backup_dir/'nba_source_snapshot.json'),'tables':report,'existing_tables_preserved':baseline}
    (backup_dir/'migration_report.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(payload,ensure_ascii=True))
    return payload


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--target');args=parser.parse_args()
    migrate(args.target)
