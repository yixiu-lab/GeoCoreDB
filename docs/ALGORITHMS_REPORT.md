# GeoCoreDB 核心算法原理解析与实测基准报告

## 1. 4KB Slotted-Page 存储结构与 LRU 缓冲池

GeoCoreDB 采用单文件（`geocore.gcdb`）固定 `4096 Bytes` 分页架构：
- **Page 0**：文件头与元数据入口（魔数 `GCDB0001`、总页数、系统目录溢出链起始页 `catalog_page_id` 与字节数 `catalog_size`、WAL LSN）。
- **数据页（Slotted-Page）**：16B 页头（`page_id`, `slot_count`, `free_space_offset`, `free_ptr`, `flags`, `crc32`）+ 顺向增长的 4B 槽位目录（`offset`, `length`）+ 逆向增长的变长二进制记录体。
- **页内碎片整理（Compaction）与 WAL**：当页内连续空闲不足但可回收碎片足够时触发原地紧致整理；写回磁盘前先将整页镜像写入 `.wal` 并校验 CRC32。

```mermaid
flowchart LR
    A["16B 页头 (page_id, slot_count, free_space_offset, free_ptr, crc32)"] --> B["顺向槽位目录 (4B/Slot: offset, length)"]
    B --> C["中间连续空闲区 (free_ptr - free_space_offset)"]
    C --> D["逆向变长记录体 (自 4096B 向下增长)"]
```

---

## 2. B+ 树与空间 R-Tree 检索流程

### 2.1 B+ 树索引（`order=16`）
- 内部节点维护路由键与子节点指针，叶子节点通过双向链表（`prev` / `next`）串联，支持 `=` 精准查找及 `>`、`>=`、`<`、`<=`、`BETWEEN` 高效范围扫描，支持归并排序后自底向上批量建树（`bulk_load`）。

### 2.2 空间 R-Tree 索引（Guttman 二次分裂 + 两阶段过滤）
```mermaid
flowchart TD
    Q["空间查询请求 (窗口/多边形/点)"] --> S1["Step 1 Filter: R-Tree 根节点遍历 MBR 相交剪枝"]
    S1 -->|MBR 不相交| P["剪枝丢弃分支 (累计 pruned_branches)"]
    S1 -->|MBR 相交| L{"是否叶子节点?"}
    L -->|否| S1
    L -->|是| C["输出候选 RID 集合 + 计算剪枝率"]
    C --> S2["Step 2 Refine: 从 Slotted-Page 读取精确几何并执行射线法/跨立验算"]
```

---

## 3. 查询连接算子对比（Hash Join vs Sort-Merge Join）

```mermaid
flowchart LR
    subgraph HJ["Hash Join (HashJoinOperator)"]
        H1["选择较小关系作为 Build 端"] --> H2["构建连接键哈希表"]
        H2 --> H3["Probe 端流式探测输出匹配元组"]
    end
    subgraph SMJ["Sort-Merge Join (SortMergeJoinOperator)"]
        M1["左右关系按连接键分别排序"] --> M2["双指针同步推进归并匹配"]
    end
```

---

## 4. 双模式视图引擎（视图消解法 vs 临时表法）

```mermaid
flowchart TD
    V["外层查询 SELECT ... FROM S2_ORDER_DETAIL_V"] --> M{"视图模式选择"}
    M -->|模式1: RESOLUTION| R1["提取视图 AST 与列映射字典"]
    R1 --> R2["合并 FROM/JOIN，重写外层 SELECT/WHERE/GROUP BY"]
    R2 --> R3["直接交由 RBO 优化器执行下推"]
    M -->|模式2: MATERIALIZATION| T1["先执行视图内层查询物化为临时结果集"]
    T1 --> T2["在临时表上执行外层过滤与聚合"]
```

---

## 5. 计算几何核心算法（射线法与 Andrew 单调链凸包）

### 5.1 网格加速 DBSCAN 邻域查询

平面欧氏距离模式用边长为 `eps` 的均匀网格作为候选索引。对每个点只检查所在格及周围 8 格，再用精确欧氏距离筛出真正邻居；邻域结果仍包含点自身。聚类扩展队列为每个点只入队一次，减少密集簇中的重复处理。平均分布下，候选检查量通常随点数近线性增长；点大量集中在少数网格时，最坏情况仍可能退化到 `O(n²)`。

Haversine 球面距离及非有限坐标、非正 `eps` 使用线性邻域扫描，保留原距离与边界语义。DBSCAN 响应新增 `neighbor_search` 和 `distance_checks`，用于辨认实际路径与精确距离计算次数；当前未把未经实测的耗时作为性能结论。

```mermaid
flowchart TD
    subgraph RC["射线法 (Ray-Casting: SDO_CONTAINS)"]
        RC1["先判断点是否在线段边界上"] -->|是| RC_T["返回 TRUE"]
        RC1 -->|否| RC2["向右发射水平射线统计与多边形边交点奇偶性"]
        RC2 --> RC3["奇数次相交 -> 内部 (TRUE)，偶数次 -> 外部 (FALSE)"]
    end
    subgraph CH["Andrew 单调链凸包 (SDO_CONVEX_HULL)"]
        CH1["按 (x, y) 字典序去重排序"] --> CH2["从左向右构建下凸壳 (叉积 <= 0 退栈)"]
        CH2 --> CH3["从右向左构建上凸壳 (叉积 <= 0 退栈)"]
        CH3 --> CH4["拼接上下凸壳形成闭合凸包环"]
    end
```

---

## 6. 实测性能基准数据表（基于 `geocore.gcdb` 22 表真实数据集）

### 6.1 三连接算子同台对比（`S2_OPC_COMPANY ⋈ S2_AI_PRODUCT ⋈ S2_AI_ORDER`，返回 65 行）

| 连接算法 | 实测耗时 (ms) | 返回行数 | 扫描行数 | 缓冲池命中率 | 说明 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Hash Join** | `1.592` | `65` | `93` | `100.0%` | 小表 Build 哈希表，大表探测 (16+65 次比较) |
| **Sort-Merge Join** | `1.611` | `65` | `93` | `100.0%` | 双端排序 + 双指针归并 (12+16 次比较) |
| **Index Nested Loop** | `1.524` | `65` | `93` | `100.0%` | 内表构建索引键映射探测 (16+65 次比较) |

### 6.2 双模式视图引擎对比（`S2_ORDER_DETAIL_V` 按片区聚合，返回 5 行）

| 视图模式 | 实测耗时 (ms) | 返回行数 | 扫描行数 | 执行机制 |
| :--- | :---: | :---: | :---: | :--- |
| **视图消解法 (RESOLUTION)** | `2.739` | `5` | `122` | AST 合并重写后交由 RBO 统一优化 |
| **临时数据表法 (MATERIALIZATION)** | `3.778` | `5` | `122` | 先物化中间结果集再执行外层聚合 |

### 6.3 空间 R-Tree 剪枝率与跨区越界审计实测

| 空间任务 | 实测指标 | 结果 |
| :--- | :--- | :--- |
| **R-Tree 缓冲区检索 (`radius=0.08°`)** | 平均 MBR 剪枝率 | **`77.09%`**（命中 4 家企业、3 位客户） |
| **跨区越界订单审计 (`S2_AI_ORDER` vs `S2_PRODUCT_AREA`)** | 审计总订单 / 合规 / 越界 | **`65` 条总订单 / `60` 条合规 / `5` 条越界异常** |
| **自动化测试套件 (`tests/test_*.py`)** | 全内核 + 同学A存储/索引/空间 + 高阶算法 | **`49/49` 全部通过 (`7.044s`)** |

---

## 7. 全栈算法总览矩阵（合并升级后）

| 子系统 | 已实现的自主算法（零外部黑盒库） | 所在模块 |
| :--- | :--- | :--- |
| **存储与缓冲池** | 4KB Slotted-Page、Compaction、FSM、WAL、CRC32、**LRU / Clock-Sweep / LRU-K（含 Ghost 历史）**、单文件索引页持久化与故障恢复 | `geocoredb/storage/` |
| **索引结构（4大类）** | **B+ 树**（分裂/借位合并/根收缩/平衡批量建树）、**FNV-1a 动态散列**（自动 Rehashing）、**R-Tree**（Quadratic Split / **R\*-Tree 强制重插** / **STR 批量打包** / CondenseTree 删除 / 分支限界 KNN）、**QuadTree 四叉树** | `geocoredb/index/` |
| **查询优化与执行** | **RBO 规则优化器**、**CBO 代价优化器**（等宽直方图 + 选择率估算 + 多表连接重排）、**火山模型流水线**（`LIMIT` 早停）、**Hash / Sort-Merge / Index-NL 三连接**、**Semi-Join 子查询去相关**、**双模式视图引擎**、**`CASE WHEN` 与 `ROW_NUMBER / RANK / DENSE_RANK` 窗口函数** | `geocoredb/query/` |
| **计算几何与空间分析** | 射线法、MBR+跨立、鞋带面积/质心（含孔洞）、Andrew 凸包、**DE-9IM 九交矩阵**、**Minkowski 真实缓冲区**、**Haversine 球面距离**、**Douglas-Peucker 线简化**、**Morton Z-Order / Hilbert 空间填充曲线**、**Voronoi 泰森多边形**、**Bowyer-Watson Delaunay 三角剖分**、**网格候选索引 + 精确距离复核的 DBSCAN**、**K-Means++ 选址聚类**、**Dijkstra vs A\* 最短路径** | `geocoredb/spatial/` |
