"""Workbench algorithms: polygon validation, named FKs, workflow compensation, exports."""
from __future__ import annotations
import csv
import io
import json
import math

# Ordered state machines; terminal states have no successors.
WORKFLOWS = {
    'XIU_USER_ACCOUNT': ('ACCOUNT_STATUS', {'正常': ['停用'], '停用': ['正常']}),
    'XIU_COMPANY': ('COMPANY_STATUS', {'正常': ['停用'], '停用': ['正常']}),
    'XIU_BUSINESS_MODEL': ('MODEL_STATUS', {'草稿': ['已确认'], '已确认': ['已归档']}),
    'XIU_REQUIREMENT': ('REQUIREMENT_STATUS', {'待评估': ['已确认', '已取消'], '已确认': ['开发中', '已取消'], '开发中': ['已完成', '已取消']}),
    'XIU_DEVELOPER_PROFILE': ('VERIFICATION_STATUS', {'待认证': ['已认证', '未通过'], '未通过': ['待认证']}),
    'XIU_PROJECT': ('PROJECT_STATUS', {'待开始': ['进行中', '已取消'], '进行中': ['待验收', '已取消'], '待验收': ['进行中']}),
    'XIU_DELIVERABLE': ('DELIVERABLE_STATUS', {'草稿': ['已提交'], '需修改': ['已提交']}),
    'XIU_EXECUTION_RECORD': ('RUN_STATUS', {'待执行': ['运行中'], '运行中': ['成功', '失败', '已暂停'], '已暂停': ['运行中']}),
    'XIU_VALIDATION_RECORD': ('VALIDATION_RESULT', {'需修改': ['通过', '不通过'], '不通过': ['通过', '需修改']}),
    'XIU_COMMUNITY_POST': ('POST_STATUS', {'草稿': ['已发布'], '已发布': ['已隐藏'], '已隐藏': ['已发布']}),
    'XIU_TEMPLATE': ('TEMPLATE_STATUS', {'草稿': ['上架'], '上架': ['下架'], '下架': ['上架']}),
    'XIU_TEMPLATE_ORDER': ('ORDER_STATUS', {'待支付': ['已支付', '已取消'], '已支付': ['已交付', '已退款'], '已交付': ['已退款']}),
}


def validate_ring(points):
    pts = [(float(x), float(y)) for x, y in points]
    if pts and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3 or len(set(pts)) != len(pts):
        raise ValueError('多边形至少需要三个不同顶点，顶点不可重复')
    if any(not math.isfinite(x) or not math.isfinite(y) or not -180 <= x <= 180 or not -90 <= y <= 90 for x, y in pts):
        raise ValueError('经纬度超出范围')
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def on(a, b, c):
        return abs(cross(a,b,c)) < 1e-12 and min(a[0],b[0])-1e-12 <= c[0] <= max(a[0],b[0])+1e-12 and min(a[1],b[1])-1e-12 <= c[1] <= max(a[1],b[1])+1e-12
    def intersects(a,b,c,d):
        return (cross(a,b,c)*cross(a,b,d) < 0 and cross(c,d,a)*cross(c,d,b) < 0) or any((on(a,b,c),on(a,b,d),on(c,d,a),on(c,d,b)))
    n = len(pts)
    for i in range(n):
        for j in range(i+1,n):
            if j == i+1 or (i == 0 and j == n-1):
                continue
            if intersects(pts[i],pts[(i+1)%n],pts[j],pts[(j+1)%n]):
                raise ValueError('多边形边界不可自相交或接触')
    area2 = sum(pts[i][0]*pts[(i+1)%n][1]-pts[(i+1)%n][0]*pts[i][1] for i in range(n))
    if abs(area2) < 1e-12:
        raise ValueError('多边形面积必须大于零')
    if area2 < 0:
        pts.reverse()
    return pts + [pts[0]]


def foreign_options(db, table):
    schema = db.catalog.tables[table]
    result = {}
    for fk in schema.foreign_keys:
        if len(fk.columns) != 1:
            continue
        rows = db.get_table_rows(fk.ref_table)
        options = []
        for row in rows:
            label = next((row[k] for k in ('DISPLAY_NAME','COMPANY_NAME','ACCOUNT_NAME','MODEL_NAME','TITLE','PROJECT_NAME','TITLE','TEMPLATE_NAME','VERSION_NO','CONTENT') if row.get(k) is not None), None)
            if label is None and row.get('USER_ID') is not None:
                users = db.get_table_rows('XIU_USER_ACCOUNT')
                label = next((r['DISPLAY_NAME'] for r in users if r['USER_ID'] == row['USER_ID']), None)
            value = row[fk.ref_columns[0]]
            options.append({'value': value, 'label': f'{label or fk.ref_table}（{value}）'})
        result[fk.columns[0]] = {'ref_table': fk.ref_table, 'nullable': schema.get_column(fk.columns[0]).nullable, 'options': options}
    return result


def find_row(db, table, pk):
    schema = db.catalog.tables[table]
    if set(pk) != set(schema.primary_key):
        raise ValueError('必须提供完整主键')
    return next((r for r in db.get_table_rows(table) if all(r[k] == v for k,v in pk.items())), None)


def transition(db, table, pk, target, expected):
    """Serialized by caller; validate all linked rows before writing, compensate on failure.

    This is exception rollback, not a crash-atomic transaction protocol.
    """
    if table not in WORKFLOWS:
        raise ValueError('此表没有可流转状态')
    row = find_row(db, table, pk)
    if row is None:
        raise LookupError('记录不存在')
    col, graph = WORKFLOWS[table]
    if row[col] != expected:
        raise ValueError('状态已变化，请刷新后重试')
    if target not in graph.get(row[col], []):
        raise ValueError('不允许的状态流转')
    changes = [(table, pk, {col: target})]
    if table == 'XIU_VALIDATION_RECORD' and target == '通过':
        deliverable = find_row(db, 'XIU_DELIVERABLE', {'DELIVERABLE_ID': row['DELIVERABLE_ID']})
        project = find_row(db, 'XIU_PROJECT', {'PROJECT_ID': deliverable['PROJECT_ID']})
        if deliverable['DELIVERABLE_STATUS'] not in ('已提交', '需修改') or project['PROJECT_STATUS'] != '待验收':
            raise ValueError('交付物须已提交/需修改，且项目须待验收')
        changes.extend([
            ('XIU_DELIVERABLE', {'DELIVERABLE_ID': deliverable['DELIVERABLE_ID']}, {'DELIVERABLE_STATUS': '已接受'}),
            ('XIU_PROJECT', {'PROJECT_ID': project['PROJECT_ID']}, {'PROJECT_STATUS': '已完成'}),
            ('XIU_REQUIREMENT', {'REQUIREMENT_ID': project['REQUIREMENT_ID']}, {'REQUIREMENT_STATUS': '已完成'}),
        ])
    elif table == 'XIU_PROJECT' and target == '进行中':
        changes.append(('XIU_REQUIREMENT', {'REQUIREMENT_ID': row['REQUIREMENT_ID']}, {'REQUIREMENT_STATUS': '开发中'}))
    before = []
    for t, key, updates in changes:
        old = find_row(db, t, key)
        if old is None:
            raise ValueError('关联记录不存在')
        candidate = dict(old, **updates)
        rid = next(rid for rid, r in db.catalog.scan_table_with_rids(t) if all(r[k] == v for k,v in key.items()))
        db.catalog.normalize_and_validate_row(t, candidate, is_update=True, ignore_rid=rid)
        before.append((t, key, {k: old[k] for k in updates}))
    done = []
    try:
        for change, old in zip(changes, before):
            # Include this row before writing so a partial failing update is restored.
            done.append(old)
            db.update_row_by_pk(*change)
        db.buffer_pool.flush_all()
    except Exception:
        for t, key, updates in reversed(done):
            db.update_row_by_pk(t, key, updates)
        db.buffer_pool.flush_all()
        raise
    return {'ok': True, 'changes': [{'table': t, 'pk': key, 'updates': updates} for t,key,updates in changes]}


def export_csv(features):
    rows = []
    for f in features:
        props = dict(f.get('properties') or {})
        props['geometry'] = json.dumps(f.get('geometry'), ensure_ascii=False)
        rows.append(props)
    cols = list(dict.fromkeys(k for r in rows for k in r)) or ['geometry']
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=cols)
    writer.writeheader()
    for row in rows:
        clean = {}
        for k,v in row.items():
            if isinstance(v, (dict,list)):
                v = json.dumps(v, ensure_ascii=False)
            if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):
                v = "'" + v
            clean[k] = v
        writer.writerow(clean)
    return '\ufeff' + out.getvalue()
