# 同学 B：查询优化与双域交互交付说明

本次交付基于 main 的 `48d2923`，开发分支为 `feat/query-ui`。正式运行默认使用 `geocore_framework.gcdb`：只建 22 张表、1 个视图、1 个序列，不灌入业务数据。测试中的模拟记录只存在于临时目录，浏览器验证截图也来自临时测试库。

## 启动

在本目录打开终端：

```powershell
python -m pip install -r requirements.txt
python init_framework.py
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

或双击 `start_framework.bat`：自动检查依赖、启动后台服务、等待健康检查通过并打开浏览器；已运行时直接打开页面。失败时窗口会显示错误，后台启动日志在 `logs/`。网址 http://127.0.0.1:8000 需要本机服务运行后才能访问。

`init_framework.py --db 路径` 可以初始化另一个文件。脚本保留已有数据，绝不删除重建已有文件。服务可通过环境变量 `GEOCOREDB_PATH` 指定数据库。仓库历史文件 `geocore.gcdb` 不作为本次默认数据库。

## 已实现算法与入口

| 功能 | 实现与说明 |
| --- | --- |
| CBO 统计 | 每条 CBO 语句重新采集行数、页数、NDV、NULL 比例、等宽直方图；避免更新后的缓存统计过期 |
| 选择率估算 | 等值用 NDV、数值范围用直方图桶内插值，合取谓词组合估计 |
| 连接顺序 | 不超过 10 表枚举子集的左深树动态规划；超过 10 表使用代价贪心搜索；根据连接等值列 NDV 估计中间结果 |
| 实际执行顺序 | `runtime.py` 根据 CBO 顺序重写 INNER JOIN，重新安排 ON 合取项；`cbo_meta.executed_join_order` 可核对实际顺序 |
| 连接策略 | 保留 Hash、Sort-Merge、Index Nested Loop 三种执行器及显式 Hint/参数；AUTO 比较估计成本 |
| CASE | 搜索式 CASE WHEN、简单 CASE 值 WHEN、嵌套 CASE、ELSE/NULL、聚合表达式 |
| 窗口 | ROW_NUMBER、RANK、DENSE_RANK；支持 PARTITION BY、多列排序、升降序和并列排名 |
| Volcano | open/next/close，逐页扫描、Filter、Project、HashJoin、Limit；全表扫描支持 LIMIT 早停，异常/早停释放页 |
| 嵌套查询 | 沿用 IN/EXISTS/标量子查询和 Semi-Join 模块，与新增执行入口集成回归 |
| 双模式视图 | 保留 AST 消解和临时物化，扩充 CASE/窗口 AST 重写，并修复物化视图外层 WHERE 的执行顺序 |
| 绘面 | 逐点采集、顶点预览、撤销、取消；经纬度/重复点/零面积/非邻接边相交校验，逆时针闭环规范化后写入 SDO_GEOMETRY(2003) |
| 金额热力图 | 以客户主键分组汇总订单金额、关联客户坐标、归一化权重；画布径向渐变核叠加 |
| 分析导出 | 缓冲面、KNN、凸包、越界审计、Voronoi、Delaunay、DBSCAN、K-Means++、Dijkstra/A* 结果转 FeatureCollection 或带 UTF-8 BOM 的 CSV；无分析时导出当前空间要素 |
| 中文外键 | 读取目录中的真实外键定义，关联中文显示名/名称/标题；提交原始主键；空库提示先建关联记录，编辑可清空允许 NULL 的外键 |
| 状态流转 | 显式状态图、前置状态检查、失效状态拒绝；验收通过同步更新验收/交付物/项目/需求四表；新增验收通过也走联动入口 |

## 文件边界与合并

修改仅限 `geocoredb/query/`、`server.py`、`static/index.html`，另新增 B 专用测试、启动脚本和本文档；没有修改 A 的 storage/index/spatial 目录，也没有修改共享 `geocoredb/database.py`。

**服务入口必须导入 `geocoredb.query.runtime.GeoCoreDB`**。此类继承 A 的 `geocoredb.storage.kernel.GeoCoreDB`，再补上 B 的 CBO 和流式执行。直接导入旧 `geocoredb.database.GeoCoreDB` 或 storage 门面不会自动启用 B 的执行适配层。

对 A 的接口依赖：`catalog.tables`、`scan_table_with_rids`、`normalize_and_validate_row(..., ignore_rid=...)`、缓冲池 fetch/unpin、页 `iter_active_slots()`、内核 CRUD 与可重入锁 `_lock`。A 修改这些签名时，需要同步调整 `query/runtime.py` 和 `server.py`。

合并时提交 B 的源码/测试/文档，不提交任何 `.gcdb`、`.wal`、测试缓存或浏览器临时文件。可直接使用根目录输出的 B 文件清单对照集成。

## 算法流程

```mermaid
flowchart TD
    A[SQL AST] --> B[拆 WHERE 合取项并下推]
    B --> C[采集行数 NDV 与直方图]
    C --> D[估算扫描基数与成本]
    D --> E{可安全重排且不超过10表?}
    E -->|是| F[DP扩展子集并保留最小代价左深树]
    E -->|超过10表| G[贪心选择下一张表]
    E -->|外连接或列引用不明确| H[保留原连接顺序]
    F --> I[重写INNER JOIN及ON条件]
    G --> I
    H --> J[执行]
    I --> J
    J --> K[Explain与实际顺序遥测]
```

```mermaid
flowchart LR
    A[逐页SeqScan] --> B[Filter]
    B --> C[可选HashJoin及ON过滤]
    C --> D[Project]
    D --> E[Limit]
    E --> F[输出结果]
    E -->|达到上限| G[停止拉取并释放资源]
```

```mermaid
flowchart TD
    A[点击验收通过] --> B[检查预期状态和关联交付物/项目]
    B --> C[预校验四表候选更新]
    C --> D[保存旧值并依次更新]
    D --> E{发生异常?}
    E -->|否| F[刷新缓冲池并返回关联变化]
    E -->|是| G[逆序补偿旧值并返回错误]
```

## 验证

```powershell
python tests/test_geocoredb.py
python tests/test_b_query_ui.py
python tests/test_advanced_algorithms.py
# 浏览器测试需开发依赖和本机 Edge；使用临时测试库
python -m pip install -r requirements-dev.txt
python tests/test_b_browser.py
# 全量测试
python -m unittest discover -s tests -p "test_*.py"
```

B 专用自动化覆盖：实际连接顺序变化和结果等价、外连接保序、统计更新、LIMIT 0/早停、三种连接一致性、CASE/聚合、窗口并列排名、视图过滤、中文外键、金额精确汇总、验收四表联动、失败补偿、空库重启、绘面校验与 CSV/GeoJSON 导出。浏览器测试验证三工作台、四点绘面/撤销/保存、热力图、九类空间分析导出和外键弹窗。

## 实现范围与限制

- CBO 成本是教学模型，不是实测耗时；直方图独立性与等值连接均匀分布假设会影响估计。统计采集本身扫描数据，计入查询总耗时，但不计入执行扫描行数。
- 为保留现有列覆盖语义，外连接、SELECT *、子查询和未限定表名的关键表达式保留原顺序。DP 求解的是左深树，不枚举全部 bushy tree。
- 全表扫描可逐页流式读取；索引路径复用 A 的列表式扫描。排序、分组、DISTINCT、窗口、外连接、MERGE/NL 使用现有物化执行路径，HashJoin 构建侧仍需内存。
- 窗口函数当前作为 SELECT 列使用，未实现窗口框架 ROWS/RANGE 或任意窗口函数；不支持把窗口放入任意嵌套算术表达式。
- GIS 画布当前缓冲半径沿用“度”的平面展示语义，明确标记单位；不把它当作米制或测地线缓冲。投影坐标 SDO_BUFFER 算法仍由 A 的实现提供。
- 工作流在一个进程内用锁串行，并对普通异常做补偿；不提供跨进程隔离或断电级多表原子提交。存储内核需要扩展事务协议才能提供这种保证。
- 服务为本地课程实验框架，启动脚本监听 127.0.0.1。

## 本次实测结果

- 基础套件：12/12 通过。
- B 查询/API：17/17 通过。
- 浏览器：1/1 通过（本机 Edge，无页面脚本错误）。
- 全量发现：67 项，65 通过、2 跳过。跳过项为 A 的可选 Shapely/GEOS 差分对照测试，环境未安装该库。
- `git diff --check` 通过。
- 默认数据库重新打开后：22 表、1 视图、1 序列、0 业务记录。
