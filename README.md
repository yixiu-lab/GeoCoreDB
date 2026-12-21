# GeoCoreDB — 自主空间数据库内核与双域 MIS

基于 Python 实现的**单文件空间数据库管理系统（`GeoCoreDB`）**，兼容项目中的 Oracle 风格 DDL 与空间查询语法，提供 Vue 数据库工作台，覆盖表结构、关系建模、数据浏览、SQL 查询、GIS 分析和内核算法演示。

## 核心特性

- **单文件 4KB Slotted-Page 存储引擎** (`geocoredb/storage/pager.py`)：16B 页头、顺向槽目录、逆向变长记录体、页内 Compaction 碎片整理、FSM 空闲空间映射、WAL 预写日志与 CRC32 校验。
- **128 页可配置缓冲池** (`geocoredb/storage/buffer_pool.py`)：支持 LRU、Clock-Sweep 与 LRU-K，实时统计缓存命中率与磁盘读取次数。
- **自主索引结构** (`geocoredb/index/`)：
  - `BPlusTreeIndex` (`order=16`)：叶子双向链表范围扫描 + 归并批量建树。
  - `DynamicHashIndex`：FNV-1a 哈希 + 拉链分桶 + 负载因子自动 Rehashing。
  - `RTreeIndex` 与 `RStarTreeIndex`：空间 MBR 检索、最近邻及 R* 树重插。
  - `QuadTreeIndex`：递归空间分区与范围检索。
- **查询引擎与优化器** (`geocoredb/query/`)：RBO 与 CBO、火山模型算子、Hash Join / Sort-Merge Join / Index Nested Loop Join、嵌套查询和视图消解/临时物化。
- **自主计算几何库** (`geocoredb/spatial/`)：`SDOGeometry`（2001 点 / 2002 线 / 2003 面，WKT/GeoJSON/二进制编解码）、射线法 `SDO_CONTAINS`、跨立排斥 `SDO_RELATE`/`SDO_INTERSECTS`、欧氏距离 `SDO_WITHIN_DISTANCE`、鞋带公式 `SDO_AREA`/`SDO_CENTROID`、Andrew 单调链凸包 `SDO_CONVEX_HULL`。
- **空间分析算法** (`geocoredb/spatial/analytics.py`)：网格候选索引加速 DBSCAN 欧氏邻域查询，并对候选做精确距离复核；Haversine 使用线性候选扫描。
- **基准 22 表完整保留**：直接解析执行 `oracle_schema.sql`（7 张 `S2_` 表 + 只读视图 `S2_ORDER_DETAIL_V`）与 `xiu_platform_schema.sql`（15 张 `XIU_` 表 + 序列 `XIU_GLOBAL_ID_SEQ`），严格隔离 `S2_OPC_COMPANY` 与 `XIU_COMPANY`。

## 内核逻辑分层

```text
接口层        server.py：接收 HTTP 请求、调用数据库操作并返回 JSON / 页面
SQL 处理层    geocoredb/query/parser.py、runtime.py：解析 SQL，检查对象、类型与约束
查询优化层    geocoredb/query/optimizer.py、cbo_optimizer.py：生成访问计划，选择索引、扫描和连接顺序
执行层        geocoredb/database.py、query/joins.py、query/volcano.py：执行扫描、过滤、连接、排序与聚合
存储引擎      geocoredb/storage/kernel.py、catalog.py、buffer_pool.py：管理表记录、页、缓冲池和索引
持久化层      geocoredb/storage/pager.py、index_store.py：保存数据页、元数据、索引快照，并通过 WAL 支持恢复
```

请求从接口层进入 SQL 处理与查询规划，再由执行层访问存储引擎；存储引擎通过页管理和索引文件读写持久化数据。SQL 查询和空间分析界面调用同一套服务接口，界面中的表结构、查询计划及索引实验对应实际数据库模块。

## 快速开始（交接指南）

### 武汉演示环境

演示环境使用独立文件 `wuhan_demo.gcdb`，包含 30 个服务区、100 家服务企业、500 名客户、3,000 笔订单和 XIU 业务闭环样本。首次启动会按固定随机种子生成数据，写入约需数秒，后续启动复用该文件。

```bash
python run_demo.py
```

在 **http://127.0.0.1:8017** 访问演示环境。它与默认的 8000 端口及原数据库文件分开运行。

顶部入口包括表结构、全局 ER、数据浏览、SQL 查询、空间分析和内核实验室。全局 ER 可按数据域过滤、拖动节点和导出 PNG。空间分析展示武汉区界、主要道路和数据库中的空间要素，可切换本地矢量图与在线街道图。内核实验室通过小型独立样本演示 B+ 树、R* 树、四叉树和散列索引的逐步构建。

武汉底图包含 13 个行政区边界和 600 段道路，GeoJSON 属性保留 OpenStreetMap 来源及 ODbL 署名。在线街道图使用 OpenStreetMap 标准瓦片，离线时自动切回本地矢量层。

停止演示服务后，可移除 `wuhan_demo.gcdb` 让下次启动重新生成。该文件已列入 `.gitignore`。

### 1. 安装依赖
仅需 FastAPI / Uvicorn / Pydantic（零外部数据库或空间几何库依赖）：
```bash
pip install -r requirements.txt
```

### 2. 初始化单文件数据库 (`geocore.gcdb`)
```bash
python data/seed_database.py
```

### 3. 运行自动化测试套件
```bash
python tests/test_geocoredb.py
```

### 4. 启动 Web 控制台
```bash
uvicorn server:app --host 127.0.0.1 --port 8000
```
默认数据库控制台使用 **http://127.0.0.1:8000**；演示时建议启动上方独立武汉环境（**http://127.0.0.1:8017**）。新版界面提供六个入口：表结构、全局 ER、数据浏览、SQL 查询、空间分析和内核实验室。武汉演示环境已生成 22 张表的模拟数据，可直接查看查询结果、地图要素与索引演进动画。

## 相关文档
- [核心算法原理解析与实测基准报告](docs/ALGORITHMS_REPORT.md)
