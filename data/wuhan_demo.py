"""Build a separate, reproducible Wuhan teaching dataset. Never replace an existing DB."""
from datetime import date, timedelta
from pathlib import Path
import random
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from geocoredb.query.runtime import GeoCoreDB
from geocoredb.spatial.sdo_geometry import SDOGeometry

DEMO = ROOT / 'wuhan_demo.gcdb'
CENTERS = [
    ('光谷广场',114.394,30.505), ('关山',114.413,30.486), ('软件园',114.398,30.472),
    ('金融港',114.427,30.456), ('光谷东',114.501,30.486), ('南湖',114.325,30.496),
    ('街道口',114.351,30.526), ('中南路',114.327,30.536), ('徐东',114.348,30.589),
    ('水果湖',114.343,30.551), ('积玉桥',114.305,30.566), ('首义路',114.295,30.535),
    ('青山',114.39,30.636), ('杨春湖',114.415,30.605), ('红钢城',114.41,30.651),
    ('江汉路',114.281,30.58), ('循礼门',114.272,30.586), ('汉口站',114.25,30.619),
    ('后湖',114.293,30.647), ('百步亭',114.324,30.648), ('常青',114.235,30.642),
    ('武汉天地',114.306,30.605), ('硚口',114.235,30.572), ('古田',114.194,30.596),
    ('钟家村',114.263,30.549), ('王家湾',114.207,30.562), ('四新',114.211,30.517),
    ('沌口',114.166,30.493), ('金银湖',114.193,30.652), ('江夏',114.315,30.374),
]
TASKS = ['门店选址', '订单核验', '园区巡检', '库存预警', '物流调度', '工单分派', '客户回访', '影像解译']


def populate(db):
    rng = random.Random(420100)
    def put(table, **values):
        db.insert_row(table, values)

    def point(area):
        _, x, y = CENTERS[area-1]
        return SDOGeometry.point(round(x+rng.uniform(-.006,.006),6),
                                 round(y+rng.uniform(-.004,.004),6), srid=4326).to_dict()

    def day(n):
        return (date(2026, 1, 1) + timedelta(days=n)).isoformat()

    for idx, (name, x, y) in enumerate(CENTERS, 1):
        ring = [(round(x+dx*.009,6),round(y+dy*.006,6)) for dx,dy in
                [(-1,-.55),(-.35,-1),(.72,-.86),(1,.48),(.2,1),(-.85,.77),(-1,-.55)]]
        put('S2_SERVICE_AREA', area_id=idx, area_name=name+'服务区', area_level='城区',
            geom=SDOGeometry.polygon(ring, srid=4326).to_dict())
    for i in range(1,101):
        a = (i-1)%30+1
        name = CENTERS[a-1][0] + ['云禾','启辰','知行','景川'][(i-1)//30] + '数科'
        put('S2_OPC_COMPANY', company_id=i, company_name=name, ai_direction=TASKS[i%8],
            area_id=a, geom=point(a))
        put('XIU_COMPANY', company_id=i, company_name=name, industry=TASKS[i%8], created_at=day(0))
    prices = {}
    for i in range(1,201):
        cid = (i-1)%100+1
        prices[i] = rng.randint(5,180)*10
        put('S2_AI_PRODUCT', product_id=i, company_id=cid, price=prices[i],
            product_name=TASKS[cid%8] + ('助手' if i<=100 else '工作流') + f' {cid:03}')
        for a in [(cid-1)%30+1, cid%30+1]:
            put('S2_PRODUCT_AREA', product_id=i, area_id=a, available_from=day(1))
    for i in range(1,501):
        a = (i-1)%30+1
        put('S2_CUSTOMER', customer_id=i, customer_name=f'{CENTERS[a-1][0]}客户 {i:03}', area_id=a, geom=point(a))
    print('武汉服务区、企业、产品和客户已写入', flush=True)
    for i in range(1,3001):
        cid = rng.randint(1,500)
        a = (cid-1)%30+1
        pid = rng.choice([c for c in range(a,101,30)]) + rng.choice([0,100])
        if i%13 == 0:
            pid = rng.randint(1,200)
        put('S2_AI_ORDER', order_id=i, customer_id=cid, product_id=pid,
            amount=prices[pid]*rng.randint(1,4), order_date=day(i%320+2))
        if i%5 == 0:
            put('S2_ORDER_RECEIPT', order_id=i, receipt_code=f'WH-{i:05}', issued_date=day(i%320+3), receipt_status='已开具')
        if i%500 == 0:
            print(f'订单 {i}/3000', flush=True)
    for i in range(1,151):
        put('XIU_USER_ACCOUNT', user_id=i, account_name=f'wh_{i:03}', display_name=f'武汉用户 {i:03}',
            email=f'user{i}@example.invalid', created_at=day(0))
        if i<=100:
            put('XIU_COMPANY_MEMBER', membership_id=i, company_id=i, user_id=i, member_role='负责人', created_at=day(1))
        else:
            put('XIU_DEVELOPER_PROFILE', developer_id=i-100, user_id=i, specialty_summary=TASKS[i%8],
                verification_status='已认证', created_at=day(1))
    for i in range(1,101):
        task = TASKS[i%8]
        dev = (i-1)%50+1
        title = f'{task}自动化 · {i:03}'
        put('XIU_BUSINESS_MODEL', model_id=i, owner_user_id=i, company_id=i, model_name=title,
            process_summary=f'收集{task}数据、分派任务、人工复核', model_status='已确认', created_at=day(i))
        put('XIU_REQUIREMENT', requirement_id=i, model_id=i, submitter_user_id=i, title=title,
            problem_summary=f'{task}依赖手工整理', desired_result='每日生成可复核的任务清单', budget_min=3000,
            budget_max=12000, requirement_status='已完成' if i<=60 else '开发中', created_at=day(i+1))
        put('XIU_PROJECT', project_id=i, requirement_id=i, developer_id=dev, project_name=title,
            project_status='已完成' if i<=60 else '进行中', agreed_amount=rng.randint(30,120)*100, created_at=day(i+3))
        put('XIU_EXECUTION_RECORD', execution_id=i, project_id=i, result_summary=task+'批处理完成', run_date=day(i+6))
        if i<=60:
            put('XIU_DELIVERABLE', deliverable_id=i, project_id=i, title=title+'交付包', deliverable_status='已接受', created_at=day(i+8))
            put('XIU_VALIDATION_RECORD', validation_id=i, deliverable_id=i, reviewer_user_id=i, validation_result='通过', reviewed_at=day(i+9))
        put('XIU_COMMUNITY_POST', post_id=i, author_user_id=dev+100, post_type='案例', title=title,
            post_body=f'{task}工作流的异常处理与复核步骤', post_status='已发布', created_at=day(i+10))
        put('XIU_POST_COMMENT', comment_id=i, post_id=i, user_id=i, comment_body='支持分区域汇总吗？', created_at=day(i+11))
        put('XIU_TEMPLATE', template_id=i, developer_id=dev, title=title+'模板', category=task, template_status='上架', created_at=day(i+12))
        put('XIU_TEMPLATE_VERSION', version_id=i, template_id=i, version_no='1.0', release_notes='首版', created_at=day(i+13))
        put('XIU_TEMPLATE_ORDER', template_order_id=i, version_id=i, buyer_user_id=i, company_id=i, price=199,
            order_status='已交付', ordered_at=day(i+14))


def build():
    if DEMO.exists():
        print('保留现有演示库', DEMO)
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        path = Path(folder)/DEMO.name
        db = GeoCoreDB(db_path=str(path), buffer_policy='LRU-K', rtree_strategy='RSTAR')
        try:
            for script in ['oracle_schema.sql','xiu_platform_schema.sql']:
                db.execute_script_file(str(ROOT/script), execute_dml=False, execute_select=False)
            populate(db)
            print({name: db.catalog.get_table_physical_stats(name)['row_count'] for name in db.catalog.tables})
        finally:
            db.close()
        path.rename(DEMO)
    print('演示库已创建', DEMO)


if __name__ == '__main__':
    build()
