# GeoCoreDB 双人协作交接与开发指南

- **GitHub 仓库**：https://github.com/yixiu-lab/GeoCoreDB
- **默认分支**：`main`（当前已包含完整可运行的 22 表内核、三工作台前端与 12 项自动化测试）

---

## 1. 快速上手（两人共用）

```bash
# 1. 克隆仓库
git clone https://github.com/yixiu-lab/GeoCoreDB.git
cd GeoCoreDB

# 2. 安装仅有的 Web 托管依赖（内核 100% Python 标准库）
pip install -r requirements.txt

# 3. 初始化单文件数据库 geocore.gcdb（解析两份基准 SQL 并灌入 22 表仿真数据）
python data/seed_database.py

# 4. 运行自动化回归测试（确保环境正常，预期 12/12 OK）
python tests/test_geocoredb.py

# 5. 启动本地 Web 控制台 -> 浏览器访问 http://127.0.0.1:8000
uvicorn server:app --host 127.0.0.1 --port 8000
```

---

## 2. 必须遵守的 5 条开发铁律

1. **基准结构与域隔离**：严禁删除、重命名、合并 [oracle_schema.sql](file:///d:/a学习学习吧/课程/空间数据库/课程ppt原始资料/实验/oracle_schema.sql) 和 [xiu_platform_schema.sql](file:///d:/a学习学习吧/课程/空间数据库/课程ppt原始资料/实验/xiu_platform_schema.sql) 中的 **22 张表 + 1 视图 + 1 序列**；`S2_OPC_COMPANY` 与 `XIU_COMPANY` 严格隔离。
2. **纯自主内核**：存储、缓冲池、索引、查询优化与计算几何**严禁使用** `sqlite3`、`sqlalchemy`、`duckdb`、`pandas`、`shapely`、`geopandas` 等外部库，仅允许 Python 标准库。
3. **文件零冲突边界**：严格按下方目录分工修改代码，避免同时修改同一核心文件导致合并冲突。
4. **同台可对比**：新增算法（如 `LRU-K`、`R*-Tree`、`CBO`）时保留原算法作为对照组，通过参数切换实现同台对比。
5. **测试先行**：每次提交前必须确保 `python tests/test_geocoredb.py` 全部通过。

---

## 3. 双人并行分工方案

### 同学 A：存储内核与空间索引/算法
- **负责目录**：`geocoredb/storage/`、`geocoredb/index/`、`geocoredb/spatial/`
- **建议分支**：`git checkout -b feat/kernel-spatial`

| 优化模块 | 目标文件 | 具体优化任务 |
| :--- | :--- | :--- |
| **缓冲池策略** | `geocoredb/storage/buffer_pool.py` | 新增 **Clock-Sweep** 或 **LRU-K** 淘汰策略，支持与当前 `LRU` 对比缓存命中率。 |
| **索引持久化** | `geocoredb/storage/pager.py`<br>`geocoredb/storage/catalog.py` | 将 B+ 树与 R-Tree 索引结构序列化存入 `geocore.gcdb` 专用页，避免每次重启全表重建。 |
| **空间索引升级** | `geocoredb/index/rtree_index.py` | 实现 **R\*-Tree（强制重插）** 或 **STR 批量建树**，与 Guttman 二次分裂对比 MBR 剪枝率。 |
| **计算几何扩充** | `geocoredb/spatial/gis_algorithms.py` | 扩充 **Haversine 地球球面距离**、**Douglas-Peucker 线简化**、**Voronoi 泰森多边形**（片区服务范围划分）以及生成真实 `SDOGeometry(2003)` 多边形的 `SDO_BUFFER`。 |

---

### 同学 B：查询优化器与双域可视化交互
- **负责目录**：`geocoredb/query/`、`server.py`、`static/index.html`
- **建议分支**：`git checkout -b feat/query-ui`

| 优化模块 | 目标文件 | 具体优化任务 |
| :--- | :--- | :--- |
| **CBO 优化器** | `geocoredb/query/optimizer.py` | 将 RBO 升级为 **CBO（基于代价的优化器）**，采集表行数与列选择率自动重排多表 Join 顺序。 |
| **SQL 与流水线** | `geocoredb/query/parser.py`<br>`geocoredb/query/` | 补充 `CASE WHEN`、窗口函数（`ROW_NUMBER()`）或改造为 **火山模型（Iterator）** 流式执行。 |
| **GIS 画布增强** | `static/index.html` (工作台 2)<br>`server.py` | 增加鼠标点击绘面新建 `S2_SERVICE_AREA`、订单金额热力图图层、空间分析结果导出 GeoJSON/CSV。 |
| **XIU 业务体验** | `static/index.html` (工作台 3)<br>`server.py` | 将新增/编辑弹窗中的外键输入升级为**中文名称下拉选择框**，并增加流程状态一键流转（如验收“通过”自动更新项目状态为“已完成”）。 |

---

## 4. 接口契约与合并流程

1. **接口约定**：若同学 A 在内核新增了可切换参数（如缓冲池策略 `eviction_policy`、R-Tree 建树模式 `split_strategy`），在 `GeoCoreDB` 门面方法保留默认值即可，确保同学 B 的 `server.py` 与前端调用无缝兼容。
2. **数据压测建议**：可复制 `data/seed_database.py` 生成 2,000+ 点位 / 10,000+ 订单的压测数据集，将优化前后的耗时（ms）、剪枝率、缓存命中率更新至 [docs/ALGORITHMS_REPORT.md](file:///d:/a学习学习吧/课程/空间数据库/课程ppt原始资料/实验/docs/ALGORITHMS_REPORT.md)。
3. **提交流程**：
   ```bash
   python tests/test_geocoredb.py
   git add -A
   git commit -m "feat: <模块名> <具体优化内容>"
   git push -u origin <你的分支名>
   ```
   在 GitHub 发起 Pull Request 合并到 `main`。
