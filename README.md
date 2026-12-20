# GeoCoreDB — 自主空间数据库内核与双域 MIS

基于 Python 原生标准库从零实现的**单文件空间数据库管理系统（`GeoCoreDB`）**，兼容 Oracle 11g / Oracle Spatial (`MDSYS.SDO_GEOMETRY`) DDL 与查询语法，并内置低饱和度马卡龙科研风三工作台 Web 控制台。

## 核心特性

- **单文件 4KB Slotted-Page 存储引擎** (`geocoredb/storage/pager.py`)：16B 页头、顺向槽目录、逆向变长记录体、页内 Compaction 碎片整理、FSM 空闲空间映射、WAL 预写日志与 CRC32 校验。
- **128 页 LRU 缓冲池** (`geocoredb/storage/buffer_pool.py`)：双向链表 + 哈希表 O(1) 淘汰，实时统计缓存命中率与磁盘读取次数。
- **三大自主索引结构** (`geocoredb/index/`)：
  - `BPlusTreeIndex` (`order=16`)：叶子双向链表范围扫描 + 归并批量建树。
  - `DynamicHashIndex`：FNV-1a 哈希 + 拉链分桶 + 负载因子自动 Rehashing。
  - `RTreeIndex`：Guttman 二次分裂 + MBR 粗过滤 + Mindist 分支限界 KNN 搜索。
- **查询引擎与优化器** (`geocoredb/query/`)：RBO 规则优化器（谓词下推、投影下推、Explain Plan 树）、三合一连接（Hash Join / Sort-Merge Join / Index Nested Loop Join）、嵌套子查询（自底向上物化 + Semi-Join 去相关）、双模式视图引擎（视图消解法 vs 临时表物化法，严格拦截只读视图写操作）。
- **自主计算几何库** (`geocoredb/spatial/`)：`SDOGeometry`（2001 点 / 2002 线 / 2003 面，WKT/GeoJSON/二进制编解码）、射线法 `SDO_CONTAINS`、跨立排斥 `SDO_RELATE`/`SDO_INTERSECTS`、欧氏距离 `SDO_WITHIN_DISTANCE`、鞋带公式 `SDO_AREA`/`SDO_CENTROID`、Andrew 单调链凸包 `SDO_CONVEX_HULL`。
- **基准 22 表完整保留**：直接解析执行 `oracle_schema.sql`（7 张 `S2_` 表 + 只读视图 `S2_ORDER_DETAIL_V`）与 `xiu_platform_schema.sql`（15 张 `XIU_` 表 + 序列 `XIU_GLOBAL_ID_SEQ`），严格隔离 `S2_OPC_COMPANY` 与 `XIU_COMPANY`。

## 快速开始（交接指南）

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
浏览器打开 **http://127.0.0.1:8000** 即可使用三大工作台：
1. **工作台 1：内核与算法实验室** — 22 表/视图对象浏览器、Slotted-Page 物理页可视化、SQL 终端、三连接同台对比、双视图模式对比、Explain Plan 树、三大索引遥测与冷启动缓冲池复位。
2. **工作台 2：S2 空间业务与 GIS 画布** — HiDPI 矢量画布、缓冲区分析、R-Tree KNN 最近邻、Andrew 凸包覆盖评估、跨区越界订单审计与画布采点新增。
3. **工作台 3：XIU 业务平台全链路管理台** — 15 张业务表完整映射、业务闭环导航、实时搜索、完整 CRUD（含 `XIU_GLOBAL_ID_SEQ` 自动编号）与嵌套评论树快捷回复。

## 相关文档
- [核心算法原理解析与实测基准报告](docs/ALGORITHMS_REPORT.md)
