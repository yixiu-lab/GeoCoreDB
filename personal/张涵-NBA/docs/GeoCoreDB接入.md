# NBA ATLAS / GeoCoreDB 接入

## 当前结构

```mermaid
flowchart LR
 A[NBA 页面 8765] --> B[NBA业务服务 server.py]
 B --> C[geocore_adapter.py]
 C -->|HTTP /api/tables 与 /api/sql| D[GeoCoreDB 8000]
 D --> E[(data/geocore/nba.gcdb)]
```

现在使用SQL：建表、视图、五表连接、嵌套查询、聚合和索引查找由GeoCoreDB执行；写操作使用其结构化CRUD接口。旧FileDatabase不再是默认运行引擎。Oracle/SQL*Plus不是运行依赖。

共用仓库在相邻目录 `D:\空间数据库实验\GeoCoreDB`，来源 https://github.com/yixiu-lab/GeoCoreDB ，接入提交 `6e7e9e53529b0ee203cbb1f008707d2846e2bdd6`。没有修改共用仓库源码。

## 启动

双击 `启动NBA.cmd`，启动器检查和启动两个服务，匹配的现有服务会复用。页面 http://127.0.0.1:8765/ ，数据库文档 http://127.0.0.1:8000/docs 。日志在 nba_atlas/logs/。后台服务不会因关闭网页而停止。

手动启动时使用两个命令行窗口：

```powershell
# 窗口一
cd D:\空间数据库实验\GeoCoreDB
$env:GEOCOREDB_PATH='D:\空间数据库实验\nba_atlas\data\geocore\nba.gcdb'
& 'D:\空间数据库实验\nba_atlas\.venv-geocore\Scripts\python.exe' -m uvicorn server:app --host 127.0.0.1 --port 8000

# 窗口二
cd D:\空间数据库实验\nba_atlas
& '.\.venv-geocore\Scripts\python.exe' server.py --backend geocore
```

迁移到另一台电脑时重新创建虚拟环境，不复制Windows venv：

```powershell
python -m venv .venv-geocore
.\.venv-geocore\Scripts\python.exe -m pip install -r requirements-geocore.lock.txt
```

只监听本机地址。当前没有对外部署、用户认证和正式并发访问控制。

## 数据

- 实际数据库：data/geocore/nba.gcdb。
- SQL设计：nba_geocore_schema.sql。
- 九张表统一使用NBA_前缀，新增166条记录。原有22张S2/XIU表保留，共31张表。
- 新建只读视图NBA_PLAYER_SEASON_V；各表ID有B+树索引；单列主键由GeoCoreDB自动配置散列访问；球馆有SDO_GEOMETRY点列、空间元数据和R-tree索引。
- 原data/CURRENT与旧代目录保留，不与新库自动双向同步。
- 源快照、迁移报告保存在versions/geocore_migration_*/目录。
- migrate_geocore.py只能在数据库服务停止时执行。按主键补充缺失记录，不覆盖已有行；失败可能留下部分已完成对象，应修复后重跑，不宣称整个迁移具有事务原子性。

不要对工作库运行仓库的data/seed_database.py：该脚本会删除并重建目标数据库，适合初始化新样例库，不适合升级工作库。

## 接口映射

| NBA接口 | GeoCoreDB操作 |
|---|---|
| /api/snapshot | 九次GET /api/tables/NBA_*，转换列名 |
| query kind=join | POST /api/sql，直接五表JOIN |
| query kind=view | POST /api/sql，查询NBA_PLAYER_SEASON_V |
| query kind=nested | AVG标量子查询 |
| query kind=aggregate | GROUP BY / COUNT / AVG |
| query kind=index | ID BETWEEN / ID =，返回真实执行计划 |
| mutate insert | POST /api/tables/NBA_*，data |
| mutate update | PUT /api/tables/NBA_*，pk+updates |
| mutate delete | DELETE /api/tables/NBA_*，pk |

页面、收藏、对比和图表继续沿用原接口。收藏和最近浏览仍保存在本浏览器，不属于数据库业务表。

## 当前提交的兼容处理

1. 实测ROUND(AVG(...))丢失分组上下文，得到首行值；改为SQL求AVG，业务适配层做小数舍入，不改共用源码。
2. SQL没有UPPER函数；LIKE本身不区分大小写，因此直接使用LIKE。
3. SQL HTTP请求没有绑定变量字段。使用固定SQL结构和白名单表名，外部字符串集中编码为字面量，单引号加倍；CRUD使用JSON对象，不拼接DML。已验收含引号输入。
4. 截图中的企业GIS接口绑定S2业务域，不能直接用于NBA球馆。球馆点实际保存在GeoCoreDB；以公里计的距离由NBA业务层用Haversine球面近似计算，未把平面经纬度差冒称公里。
5. SQL为自研子集，并非完整Oracle语法。索引工作台不再展示旧.data文件偏移，而展示BPlusTreeScan、HashIndexLookup及扫描条数。
6. snapshot是多次HTTP读，不具备跨请求事务快照。保持一个GeoCoreDB服务，不让多个进程同时打开同一个.gcdb文件；正式并发与权限仍需小组底座进一步支持。

## 验收

checks_geocore.py实际通过：九表全量字段比较、HTTP增删改查、外键删除拒绝、五表连接/视图/嵌套/聚合与旧库结果一致、真实B+树/散列访问计划、中文搜索、引号输入与SDO点坐标。

重启GeoCoreDB后再次核对，166条NBA记录与原迁移源一致，31张表正常加载。临时验收记录已清理，原共用仓库git status保持clean。

## 更新底座

先停止两个服务并备份nba.gcdb及同名.wal文件，再审查上游更新。不要自动执行清库种子脚本；若变更磁盘格式，先在副本验证升级，若变更HTTP协议主要修改geocore_adapter.py。通过验收后再替换工作库。

旧engine.py和checks.py保留为历史教学实现。回看旧版可显式server.py --backend file并配合旧页面备份。默认模式使用GeoCoreDB，服务不可用会报错，不会悄悄回落旧库。

验收脚本的全量对照以旧库作为迁移基线；若正式使用后有意修改新库，重新运行时该项会因新旧数据不同而失败，需使用更新后的预期数据或迁移副本验收。
