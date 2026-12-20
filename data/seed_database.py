"""初始化 GeoCoreDB 单文件数据库 geocore.gcdb，直接解析两份基准 SQL 脚本并灌入全量 22 表仿真数据。"""

from __future__ import annotations

import os
import random
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from geocoredb.database import GeoCoreDB
from geocoredb.spatial.sdo_geometry import SDOGeometry


def seed_all(db_path: str = os.path.join(ROOT_DIR, "geocore.gcdb")) -> GeoCoreDB:
    for p in (db_path, db_path + ".wal"):
        if os.path.exists(p):
            os.remove(p)

    db = GeoCoreDB(db_path=db_path, buffer_pool_capacity=128)

    # 1. 直接解析并执行两份基准 SQL 脚本
    oracle_sql = os.path.join(ROOT_DIR, "oracle_schema.sql")
    xiu_sql = os.path.join(ROOT_DIR, "xiu_platform_schema.sql")
    res_s2 = db.execute_script_file(oracle_sql, execute_dml=True, execute_select=False)
    res_xiu = db.execute_script_file(xiu_sql, execute_dml=False, execute_select=False)
    print(f"[Seed] oracle_schema.sql: {res_s2}")
    print(f"[Seed] xiu_platform_schema.sql: {res_xiu}")

    # 2. 补充 S2_ 空间实验域数据 (注意 area_id=1, company_id=1 等已由 oracle_schema.sql 演示数据插入)
    areas = [
        (
            2,
            "光谷高新科创片区",
            "城区",
            [(114.34, 30.42), (114.56, 30.42), (114.56, 30.56), (114.34, 30.56), (114.34, 30.42)],
        ),
        (
            3,
            "汉口金融商务片区",
            "城区",
            [(114.18, 30.56), (114.34, 30.56), (114.34, 30.68), (114.18, 30.68), (114.18, 30.56)],
        ),
        (
            4,
            "汉阳车谷智造片区",
            "郊区",
            [(114.04, 30.42), (114.26, 30.42), (114.26, 30.54), (114.04, 30.54), (114.04, 30.42)],
        ),
        (
            5,
            "江夏生态智算郊区",
            "全域",
            [(114.28, 30.22), (114.58, 30.22), (114.58, 30.40), (114.28, 30.40), (114.28, 30.22)],
        ),
    ]
    for aid, name, level, ring in areas:
        db.insert_row(
            "S2_SERVICE_AREA",
            {
                "AREA_ID": aid,
                "AREA_NAME": name,
                "AREA_LEVEL": level,
                "GEOM": SDOGeometry.polygon(ring).to_dict(),
            },
        )

    companies = [
        (2, "光谷空间智能实验室", "三维实景GIS", 2, 114.41, 30.50),
        (3, "东湖数智引擎科技", "时空大模型", 2, 114.45, 30.47),
        (4, "珞珈遥感视觉工坊", "遥感影像解译", 2, 114.38, 30.53),
        (5, "未来城低空智联", "无人机航迹规划", 2, 114.52, 30.49),
        (6, "江汉金融风控AI", "风控知识图谱", 3, 114.27, 30.61),
        (7, "汉口商业选址数科", "商圈热力预测", 3, 114.23, 30.59),
        (8, "长江航运智能体", "水运调度优化", 3, 114.31, 30.64),
        (9, "车谷工业视觉AI", "质检视觉检测", 4, 114.14, 30.48),
        (10, "沌口自动驾驶仿真", "高精地图生成", 4, 114.19, 30.45),
        (11, "江夏智慧农业OPC", "农田遥感监测", 5, 114.39, 30.31),
        (12, "汤逊湖算力节点", "边缘空间计算", 5, 114.48, 30.35),
    ]
    for cid, cname, direction, aid, lon, lat in companies:
        db.insert_row(
            "S2_OPC_COMPANY",
            {
                "COMPANY_ID": cid,
                "COMPANY_NAME": cname,
                "AI_DIRECTION": direction,
                "AREA_ID": aid,
                "GEOM": SDOGeometry.point(lon, lat).to_dict(),
            },
        )

    products = [
        (2, 2, "CityGML 实景建模引擎", 1299.00),
        (3, 3, "SpatioLLM 空间问答助手", 899.00),
        (4, 4, "Sentinel-2 变化检测套件", 1599.00),
        (5, 5, "低空空域网格冲突消解器", 2400.00),
        (6, 6, "信贷反欺诈空间图谱", 3200.00),
        (7, 7, "零售门店选址热力评估", 680.00),
        (8, 8, "内河船舶轨迹异常预警", 1850.00),
        (9, 9, "产线毫秒级缺陷视觉仪", 2980.00),
        (10, 10, "OpenDRIVE 语义路网工具", 4500.00),
        (11, 11, "农情墒情多光谱看板", 520.00),
        (12, 12, "边缘端 R-Tree 检索加速卡", 760.00),
        (13, 2, "室内外一体化导航 SDK", 950.00),
        (14, 3, "城市交通流时空预测API", 1120.00),
        (15, 6, "网点客群画像空间聚类", 1450.00),
        (16, 9, "AGV 厂区动态路径规划", 2100.00),
    ]
    for pid, cid, pname, price in products:
        db.insert_row(
            "S2_AI_PRODUCT",
            {
                "PRODUCT_ID": pid,
                "COMPANY_ID": cid,
                "PRODUCT_NAME": pname,
                "PRICE": price,
            },
        )

    # 产品与服务片区多对多授权 (故意让部分产品仅授权在特定片区，以便审计跨区越界订单)
    pa_pairs = [
        (1, 2), (2, 2), (2, 3), (3, 2), (3, 5), (4, 2), (4, 4), (5, 2),
        (6, 3), (7, 3), (8, 3), (9, 4), (10, 4), (11, 5), (12, 5),
        (13, 2), (14, 2), (14, 3), (15, 3), (16, 4),
    ]
    for pid, aid in pa_pairs:
        db.insert_row(
            "S2_PRODUCT_AREA",
            {"PRODUCT_ID": pid, "AREA_ID": aid, "AVAILABLE_FROM": "2026-02-01"},
        )

    # 24 个客户点位（2..24，其中 22..24 坐标故意落在片区外或跨区）
    customers = [
        (2, "光谷软件园运营中心", "13800138002", 2, 114.40, 30.48),
        (3, "未来科技城管委会", "13800138003", 2, 114.51, 30.47),
        (4, "东湖新技术实验室", "13800138004", 2, 114.43, 30.54),
        (5, "关山大道智慧社区", "13800138005", 2, 114.39, 30.45),
        (6, "花山生态新城中心", "13800138006", 2, 114.53, 30.53),
        (7, "江汉路商圈联盟", "13800138007", 3, 114.29, 30.58),
        (8, "武汉CBD金融总部", "13800138008", 3, 114.24, 30.61),
        (9, "汉口北商贸物流港", "13800138009", 3, 114.28, 30.66),
        (10, "西北湖科创驿站", "13800138010", 3, 114.26, 30.60),
        (11, "古田工业互联网园", "13800138011", 3, 114.20, 30.62),
        (12, "东风智能制造基地", "13800138012", 4, 114.15, 30.49),
        (13, "沌口体育中心场馆", "13800138013", 4, 114.17, 30.51),
        (14, "军山新城智能网联区", "13800138014", 4, 114.08, 30.44),
        (15, "汉阳造文创数字园", "13800138015", 4, 114.23, 30.52),
        (16, "经开区供应链中心", "13800138016", 4, 114.12, 30.46),
        (17, "江夏藏龙岛园区", "13800138017", 5, 114.43, 30.36),
        (18, "纸坊智慧政务大厅", "13800138018", 5, 114.32, 30.34),
        (19, "梁子湖生态监测站", "13800138019", 5, 114.52, 30.28),
        (20, "金口现代农业示范园", "13800138020", 5, 114.31, 30.25),
        (21, "五里界数智农庄", "13800138021", 5, 114.46, 30.29),
        # 以下 3 个客户点位用于演示跨区越界审计（位于某片区，但下单了未授权该片区的产品）
        (22, "跨区测试客户-汉口", "13800138022", 3, 114.25, 30.63),
        (23, "跨区测试客户-车谷", "13800138023", 4, 114.11, 30.47),
        (24, "界外异常测试客户", "13800138024", 2, 114.66, 30.64),
    ]
    for uid, uname, phone, aid, lon, lat in customers:
        db.insert_row(
            "S2_CUSTOMER",
            {
                "CUSTOMER_ID": uid,
                "CUSTOMER_NAME": uname,
                "PHONE": phone,
                "AREA_ID": aid,
                "GEOM": SDOGeometry.point(lon, lat).to_dict(),
            },
        )

    # 65 条订单（order_id=1 已存在，新增 2..65，其中 61..65 为跨区越界订单）
    rng = random.Random(42)
    prod_price = {p[0]: p[3] for p in products}
    prod_price[1] = 499.00
    # 合法映射 (area_id -> [(product_id, customer_ids)])
    area_customers = {
        2: [2, 3, 4, 5, 6],
        3: [7, 8, 9, 10, 11],
        4: [12, 13, 14, 15, 16],
        5: [17, 18, 19, 20, 21],
    }
    area_products = {
        2: [2, 3, 4, 5, 13, 14],
        3: [6, 7, 8, 14, 15],
        4: [4, 9, 10, 16],
        5: [3, 11, 12],
    }

    for oid in range(2, 61):
        aid = rng.choice([2, 3, 4, 5])
        pid = rng.choice(area_products[aid])
        cid = rng.choice(area_customers[aid])
        day = rng.randint(1, 28)
        month = rng.randint(6, 11)
        amt = round(prod_price[pid] * rng.choice([1.0, 1.0, 1.5, 2.0]), 2)
        db.insert_row(
            "S2_AI_ORDER",
            {
                "ORDER_ID": oid,
                "PRODUCT_ID": pid,
                "CUSTOMER_ID": cid,
                "AMOUNT": amt,
                "ORDER_DATE": f"2026-{month:02d}-{day:02d}",
            },
        )

    # 故意设置 5 条跨区越界订单
    violation_orders = [
        (61, 2, 22, 1299.00, "2026-12-01"),   # 产品2仅授权片区2/3? 改用产品5(仅片区2)给汉口客户22
        (62, 5, 22, 2400.00, "2026-12-02"),   # 产品5(仅片区2) -> 客户22(汉口片区3)
        (63, 6, 23, 3200.00, "2026-12-03"),   # 产品6(仅片区3) -> 客户23(车谷片区4)
        (64, 9, 24, 2980.00, "2026-12-04"),   # 产品9(仅片区4) -> 客户24(界外坐标)
        (65, 11, 24, 520.00, "2026-12-05"),   # 产品11(仅片区5) -> 客户24(界外坐标)
    ]
    # 修正61也用仅片区2授权的产品5
    violation_orders[0] = (61, 5, 23, 2400.00, "2026-12-01")
    for oid, pid, cid, amt, odate in violation_orders:
        db.insert_row(
            "S2_AI_ORDER",
            {
                "ORDER_ID": oid,
                "PRODUCT_ID": pid,
                "CUSTOMER_ID": cid,
                "AMOUNT": amt,
                "ORDER_DATE": odate,
            },
        )

    # 订单回执 (1:1 主外键合一)
    statuses = ["已开具", "待开具", "已作废"]
    for oid in range(2, 51):
        db.insert_row(
            "S2_ORDER_RECEIPT",
            {
                "ORDER_ID": oid,
                "RECEIPT_CODE": f"S2-RCPT-{oid:04d}",
                "ISSUED_DATE": "2026-12-10",
                "RECEIPT_STATUS": statuses[oid % 3],
            },
        )

    # 3. 灌入 XIU_ 业务平台 15 张表全链路仿真数据 (统一使用 XIU_GLOBAL_ID_SEQ)
    def nid() -> int:
        return db.nextval("XIU_GLOBAL_ID_SEQ")

    u_ids = []
    users_seed = [
        ("zhangwei", "张伟（企业负责人）", "zhangwei@xiu.ai", "13900001001", "正常"),
        ("linmei", "林梅（业务建模师）", "linmei@xiu.ai", "13900001002", "正常"),
        ("chenkai", "陈凯（Agent架构师）", "chenkai@xiu.ai", "13900001003", "正常"),
        ("wangyue", "王悦（GIS算法工程师）", "wangyue@xiu.ai", "13900001004", "正常"),
        ("liuyang", "刘洋（质量验收官）", "liuyang@xiu.ai", "13900001005", "正常"),
        ("zhaomin", "赵敏（生态开发者）", "zhaomin@xiu.ai", "13900001006", "正常"),
    ]
    for acc, disp, email, ph, st in users_seed:
        uid = nid()
        u_ids.append(uid)
        db.insert_row(
            "XIU_USER_ACCOUNT",
            {
                "USER_ID": uid,
                "ACCOUNT_NAME": acc,
                "DISPLAY_NAME": disp,
                "EMAIL": email,
                "PHONE": ph,
                "ACCOUNT_STATUS": st,
            },
        )

    c_ids = []
    comps_seed = [
        ("楚天数字供应链有限公司", "智慧物流", "中型(100-500人)", "正常"),
        ("江城智能制造研究院", "工业AI", "大型(500+人)", "正常"),
        ("东湖数智医疗服务社", "数字健康", "小型(20-100人)", "正常"),
    ]
    for cname, ind, size, st in comps_seed:
        cid = nid()
        c_ids.append(cid)
        db.insert_row(
            "XIU_COMPANY",
            {
                "COMPANY_ID": cid,
                "COMPANY_NAME": cname,
                "INDUSTRY": ind,
                "COMPANY_SIZE": size,
                "COMPANY_STATUS": st,
            },
        )

    members_seed = [
        (c_ids[0], u_ids[0], "负责人"),
        (c_ids[0], u_ids[1], "管理员"),
        (c_ids[1], u_ids[4], "负责人"),
        (c_ids[2], u_ids[1], "成员"),
    ]
    for cid, uid, role in members_seed:
        db.insert_row(
            "XIU_COMPANY_MEMBER",
            {"MEMBERSHIP_ID": nid(), "COMPANY_ID": cid, "USER_ID": uid, "MEMBER_ROLE": role},
        )

    m_ids = []
    models_seed = [
        (u_ids[0], c_ids[0], "仓配异常自动核查模型", 1, "每日凌晨拉取运单与GPS轨迹，识别滞留异常", "WMS, TMS, Python", "运单日志", "人工核查耗时2小时", "异常5分钟内告警", "已确认"),
        (u_ids[1], c_ids[1], "产线质检日报自动化模型", 2, "汇总视觉检测缺陷照片并生成班组分析报告", "MES, CV-API", "车间质检库", "跨班组口径不统一", "自动推送企业微信", "已确认"),
        (u_ids[1], c_ids[2], "医保单据合规预审模型", 1, "OCR解析处方单与收费明细并交叉核验", "OCR, 规则引擎", "HIS单据", "复核漏检率偏高", "准确率>=98%", "草稿"),
    ]
    for owner, comp, mname, ver, proc, tools, ds, pain, outc, st in models_seed:
        mid = nid()
        m_ids.append(mid)
        db.insert_row(
            "XIU_BUSINESS_MODEL",
            {
                "MODEL_ID": mid,
                "OWNER_USER_ID": owner,
                "COMPANY_ID": comp,
                "MODEL_NAME": mname,
                "VERSION_NO": ver,
                "PROCESS_SUMMARY": proc,
                "TOOLS_SUMMARY": tools,
                "DATA_SOURCES": ds,
                "PAIN_POINTS": pain,
                "DESIRED_OUTCOME": outc,
                "MODEL_STATUS": st,
            },
        )

    r_ids = []
    reqs_seed = [
        (m_ids[0], u_ids[0], "冷链车辆越界与超时滞留 Agent", "需要实时结合地理围栏判断车辆是否偏离路线", "自动生成越界工单并通知调度员", "实时轨迹JSON", 8000, 15000, "2026-12-25", "高", "开发中"),
        (m_ids[1], u_ids[1], "焊接缺陷多模态质检汇总 Agent", "自动归类焊点缺陷图并统计良率趋势", "每日08:00产出PDF报告", "MES缺陷表", 12000, 20000, "2026-12-30", "普通", "已确认"),
        (m_ids[2], u_ids[1], "门诊发票结构化预审 Agent", "识别手写发票并校验医保目录", "输出风险清单", "扫描件PDF", 5000, 9000, "2027-01-15", "低", "待评估"),
    ]
    for mid, sub, title, prob, dres, inp, bmin, bmax, ddl, prio, st in reqs_seed:
        rid = nid()
        r_ids.append(rid)
        db.insert_row(
            "XIU_REQUIREMENT",
            {
                "REQUIREMENT_ID": rid,
                "MODEL_ID": mid,
                "SUBMITTER_USER_ID": sub,
                "TITLE": title,
                "PROBLEM_SUMMARY": prob,
                "DESIRED_RESULT": dres,
                "INPUT_SUMMARY": inp,
                "BUDGET_MIN": bmin,
                "BUDGET_MAX": bmax,
                "DEADLINE_DATE": ddl,
                "PRIORITY": prio,
                "REQUIREMENT_STATUS": st,
            },
        )

    # 开发者档案 (1:1 UNIQUE user_id)
    d_ids = []
    devs_seed = [
        (u_ids[2], "多智能体编排、RAG 知识库与工作流引擎", "8年后端与AI Agent架构经验", "已认证", "可接单"),
        (u_ids[3], "空间索引、GIS 计算几何与轨迹分析", "空间数据库核心研发工程师", "已认证", "可接单"),
        (u_ids[5], "RPA 自动化与文档多模态解析", "专注财税与医疗票据自动化", "待认证", "暂不接单"),
    ]
    for uid, spec, prof, ver, avail in devs_seed:
        did = nid()
        d_ids.append(did)
        db.insert_row(
            "XIU_DEVELOPER_PROFILE",
            {
                "DEVELOPER_ID": did,
                "USER_ID": uid,
                "SPECIALTY_SUMMARY": spec,
                "PROFILE_SUMMARY": prof,
                "VERIFICATION_STATUS": ver,
                "AVAILABILITY_STATUS": avail,
            },
        )

    # 项目 (1:1 UNIQUE requirement_id)
    p_ids = []
    projs_seed = [
        (r_ids[0], d_ids[1], "冷链越界监控 Agent V1", "进行中", 12500.00, "运行中", "每15分钟", "2026-12-01", "2027-03-01"),
        (r_ids[1], d_ids[0], "焊点质检日报 Agent", "待验收", 16000.00, "待启用", "每日08:00", "2026-12-15", "2027-06-15"),
    ]
    for req_id, dev_id, pname, pst, amt, hst, hfreq, hs, he in projs_seed:
        pid = nid()
        p_ids.append(pid)
        db.insert_row(
            "XIU_PROJECT",
            {
                "PROJECT_ID": pid,
                "REQUIREMENT_ID": req_id,
                "DEVELOPER_ID": dev_id,
                "PROJECT_NAME": pname,
                "PROJECT_STATUS": pst,
                "AGREED_AMOUNT": amt,
                "HOSTING_STATUS": hst,
                "HOSTING_FREQUENCY": hfreq,
                "HOSTING_START": hs,
                "HOSTING_END": he,
            },
        )

    # 交付物、运行记录、验收记录
    deliv_ids = []
    for pid, title, uri, st in [
        (p_ids[0], "R-Tree 地理围栏预警服务包", "s3://xiu-artifacts/geofence-v1.zip", "已接受"),
        (p_ids[1], "质检日报自动生成 Agent 包", "s3://xiu-artifacts/qa-report-v1.zip", "已提交"),
    ]:
        did = nid()
        deliv_ids.append(did)
        db.insert_row(
            "XIU_DELIVERABLE",
            {
                "DELIVERABLE_ID": did,
                "PROJECT_ID": pid,
                "TITLE": title,
                "DESCRIPTION": "含完整Docker镜像与API契约文档",
                "ARTIFACT_URI": uri,
                "DELIVERABLE_STATUS": st,
            },
        )

    for pid, rst, rsum, esum in [
        (p_ids[0], "成功", "扫描 142 辆冷链车，识别 2 次短暂偏航并推送预警", None),
        (p_ids[0], "成功", "扫描 138 辆冷链车，全部轨迹正常", None),
        (p_ids[1], "失败", None, "MES 图像接口响应超时(5000ms)"),
    ]:
        db.insert_row(
            "XIU_EXECUTION_RECORD",
            {
                "EXECUTION_ID": nid(),
                "PROJECT_ID": pid,
                "RUN_STATUS": rst,
                "RESULT_SUMMARY": rsum,
                "EXCEPTION_SUMMARY": esum,
            },
        )

    for did, rev, vres, method, note in [
        (deliv_ids[0], u_ids[4], "通过", "自动化压测+人工复核", "围栏判断准确率100%，P99耗时<15ms"),
        (deliv_ids[1], u_ids[4], "需修改", "人工复核", "需补充异常重试与断网降级日志"),
    ]:
        db.insert_row(
            "XIU_VALIDATION_RECORD",
            {
                "VALIDATION_ID": nid(),
                "DELIVERABLE_ID": did,
                "REVIEWER_USER_ID": rev,
                "VALIDATION_RESULT": vres,
                "REVIEW_METHOD": method,
                "REVIEW_NOTE": note,
            },
        )

    # 社区帖子与自引用嵌套评论树
    post_ids = []
    for uid, ptype, title, body, pst in [
        (u_ids[3], "案例", "基于自主 R-Tree 与射线法的冷链越界审计实践", "分享如何用 4KB 槽页引擎支撑高并发空间围栏查询...", "已发布"),
        (u_ids[2], "模板分享", "企业日报汇总 Agent 通用工作流模板", "支持多数据源聚合、异常高亮与定时推送...", "已发布"),
    ]:
        pid = nid()
        post_ids.append(pid)
        db.insert_row(
            "XIU_COMMUNITY_POST",
            {
                "POST_ID": pid,
                "AUTHOR_USER_ID": uid,
                "POST_TYPE": ptype,
                "TITLE": title,
                "POST_BODY": body,
                "POST_STATUS": pst,
            },
        )

    c1 = nid()
    db.insert_row(
        "XIU_POST_COMMENT",
        {
            "COMMENT_ID": c1,
            "POST_ID": post_ids[0],
            "USER_ID": u_ids[0],
            "PARENT_COMMENT_ID": None,
            "COMMENT_BODY": "这个 R-Tree 剪枝率在实际调度场景下非常可观！",
        },
    )
    c2 = nid()
    db.insert_row(
        "XIU_POST_COMMENT",
        {
            "COMMENT_ID": c2,
            "POST_ID": post_ids[0],
            "USER_ID": u_ids[3],
            "PARENT_COMMENT_ID": c1,
            "COMMENT_BODY": "感谢认可！配合 MBR 快速排斥实验可以过滤掉 80% 以上无关片区。",
        },
    )
    db.insert_row(
        "XIU_POST_COMMENT",
        {
            "COMMENT_ID": nid(),
            "POST_ID": post_ids[0],
            "USER_ID": u_ids[2],
            "PARENT_COMMENT_ID": c2,
            "COMMENT_BODY": "已将该空间算子接入一休平台模板市场。",
        },
    )

    # 模板、版本、订单
    t1 = nid()
    db.insert_row(
        "XIU_TEMPLATE",
        {
            "TEMPLATE_ID": t1,
            "DEVELOPER_ID": d_ids[1],
            "TITLE": "空间围栏与轨迹合规审计模板",
            "CATEGORY": "空间智能",
            "DESCRIPTION": "内置 SDO_CONTAINS 与 KNN 最近邻检索能力",
            "TEMPLATE_STATUS": "上架",
        },
    )
    v1 = nid()
    v2 = nid()
    db.insert_row(
        "XIU_TEMPLATE_VERSION",
        {
            "VERSION_ID": v1,
            "TEMPLATE_ID": t1,
            "VERSION_NO": "1.0.0",
            "RELEASE_NOTES": "初始版本：支持多边形围栏与缓冲圆分析",
            "ASSET_URI": "s3://xiu-tpl/spatial-audit-1.0.0.tar.gz",
        },
    )
    db.insert_row(
        "XIU_TEMPLATE_VERSION",
        {
            "VERSION_ID": v2,
            "TEMPLATE_ID": t1,
            "VERSION_NO": "1.1.0",
            "RELEASE_NOTES": "新增 Andrew 单调链凸包覆盖率评估",
            "ASSET_URI": "s3://xiu-tpl/spatial-audit-1.1.0.tar.gz",
        },
    )
    db.insert_row(
        "XIU_TEMPLATE_ORDER",
        {
            "TEMPLATE_ORDER_ID": nid(),
            "BUYER_USER_ID": u_ids[0],
            "COMPANY_ID": c_ids[0],
            "VERSION_ID": v2,
            "PRICE": 1999.00,
            "ORDER_STATUS": "已交付",
        },
    )

    db.buffer_pool.flush_all()
    db.catalog.save()
    print(f"[Seed] 完成! 总表数={len(db.catalog.tables)}, 视图={list(db.catalog.views.keys())}, 序列={list(db.catalog.sequences.keys())}")
    return db


if __name__ == "__main__":
    database = seed_all()
    database.close()
