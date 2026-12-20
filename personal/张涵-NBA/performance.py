"""球员表现业务操作：关联定位、校验、更新与补充记录。"""
import math
import uuid


def save_performance(db, payload):
    if not isinstance(payload,dict):raise ValueError('表单格式不正确')
    refs={k:payload.get(k) for k in ('player_id','team_id','season_id')}
    snapshot=db.snapshot()
    for field,table in [('player_id','players'),('team_id','teams'),('season_id','seasons')]:
        if not any(row['id']==refs[field] for row in snapshot[table]):raise ValueError('请选择有效的球员、球队和赛季')
    values={}
    for field in ('games','points','rebounds','assists'):
        value=payload.get(field)
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=200:
            raise ValueError(field+' 必须是0到200之间的数字')
        if field=='games' and not float(value).is_integer():raise ValueError('出场数必须是整数')
        values[field]=int(value) if field=='games' else round(float(value),2)
    jersey=payload.get('jersey',0)
    if type(jersey) is not int or not 0<=jersey<=99:raise ValueError('球衣号码须为0到99的整数')
    stint=next((row for row in snapshot['stints'] if all(row[k]==v for k,v in refs.items())),None)
    stats=next((r for r in snapshot['stats'] if stint and r['stint_id']==stint['id']),None)
    expected=payload.get('expected')
    if expected is not None:
        if not isinstance(expected,dict) or not stats or expected.get('id')!=stats['id'] or any(expected.get(k)!=stats[k] for k in values):
            raise ValueError('这条表现已被更新，请关闭表单并刷新后重新编辑')
    if stats:
        row={**stats,**values}
        db.mutate('stats','update',row,stats['id'])
        return {'operation':'updated','stats_id':row['id'],'stint_id':stint['id'],'values':values}
    created_stint=False
    if stint is None:
        stint={'id':'ST_CUSTOM_'+uuid.uuid4().hex[:14],**refs,'jersey':jersey}
        db.mutate('stints','insert',stint);created_stint=True
    row={'id':'X_CUSTOM_'+uuid.uuid4().hex[:14],'stint_id':stint['id'],**values}
    try:
        db.mutate('stats','insert',row)
    except Exception as error:
        if created_stint:
            try:db.mutate('stints','delete',record_id=stint['id'])
            except Exception:
                raise ValueError('表现保存失败，且新建效力记录未能撤销；请在数据管理中检查 '+stint['id']) from error
        raise
    return {'operation':'created','stats_id':row['id'],'stint_id':stint['id'],'values':values}
