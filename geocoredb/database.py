"""GeoCoreDB 统一门面类：会话管理、全链路 SQL 执行引擎、索引同步与性能探针遥测。"""

from __future__ import annotations

import datetime
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.ddl_executor import OracleDDLExecutor, split_sql_statements
from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.hash_index import DynamicHashIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.query.cbo_optimizer import CBOOptimizer
from geocoredb.query.joins import execute_join
from geocoredb.query.optimizer import ExplainNode, RBOOptimizer, ScanPlan
from geocoredb.query.parser import (
    BetweenExpr,
    BinaryOpExpr,
    CaseWhenExpr,
    ColumnRefExpr,
    DeleteStmt,
    ExistsExpr,
    Expr,
    FuncCallExpr,
    InListExpr,
    InSubqueryExpr,
    InsertStmt,
    IsNullExpr,
    LiteralExpr,
    ScalarSubqueryExpr,
    SelectItem,
    SelectStmt,
    StarExpr,
    UnaryOpExpr,
    UpdateStmt,
    WindowFuncExpr,
    parse_sql,
)
from geocoredb.query.subquery import (
    eval_exists_subquery,
    eval_in_subquery,
    eval_scalar_subquery,
)
from geocoredb.query.view_engine import ReadOnlyViewError, resolve_view_ast
from geocoredb.spatial.gis_algorithms import (
    andrew_convex_hull,
    polygon_centroid,
    sdo_area,
    sdo_buffer,
    sdo_centroid,
    sdo_contains,
    sdo_convex_hull,
    sdo_distance,
    sdo_haversine_distance,
    sdo_intersects,
    sdo_relate,
    sdo_simplify,
    sdo_within_distance,
    shoelace_area,
)
from geocoredb.spatial.space_filling import hilbert_encode, morton_encode
from geocoredb.spatial.topology import relate_matrix
from geocoredb.spatial.sdo_geometry import SDOGeometry
from geocoredb.storage.buffer_pool import LRUBufferPool
from geocoredb.storage.catalog import IntegrityConstraintError, SystemCatalog
from geocoredb.storage.pager import SlottedPagePager


class GeoCoreDB:
    """自主单文件空间数据库管理系统 GeoCoreDB 统一入口。"""

    def __init__(self, db_path: str = "geocore.gcdb", buffer_pool_capacity: int = 128):
        self.db_path = db_path
        self.pager = SlottedPagePager(db_path)
        self.buffer_pool = LRUBufferPool(self.pager, capacity=buffer_pool_capacity)
        self.catalog = SystemCatalog(self.buffer_pool)
        self.ddl_executor = OracleDDLExecutor(self.catalog)
        self.optimizer = RBOOptimizer(self.catalog)
        self.cbo_optimizer = CBOOptimizer(self.catalog)

        # 自主索引运行时实例
        self.btree_indexes: Dict[str, BPlusTreeIndex] = {}
        self.hash_indexes: Dict[str, DynamicHashIndex] = {}
        self.rtree_indexes: Dict[str, RTreeIndex] = {}
        self.rebuild_all_indexes()

    def close(self) -> None:
        self.buffer_pool.flush_all()
        self.catalog.save()
        self.pager.close()

    def rebuild_all_indexes(self) -> None:
        """根据系统目录重建所有 B+ 树、动态散列与 R-Tree 空间索引。"""
        self.btree_indexes.clear()
        self.hash_indexes.clear()
        self.rtree_indexes.clear()

        # 1. 为每个单列主键自动建立动态散列索引 (O(1) 等值定位)
        for t_name, schema in self.catalog.tables.items():
            if len(schema.primary_key) == 1:
                pk_col = schema.primary_key[0]
                h_name = f"HASH_PK_{t_name}"
                self.hash_indexes[h_name] = DynamicHashIndex()

        # 2. 实例化目录中显式声明的索引
        for idx_name, idx_def in self.catalog.indexes.items():
            if idx_def.index_type == "RTREE":
                self.rtree_indexes[idx_name] = RTreeIndex()
            elif idx_def.index_type == "BTREE":
                self.btree_indexes[idx_name] = BPlusTreeIndex(order=16)
            elif idx_def.index_type == "HASH":
                self.hash_indexes[idx_name] = DynamicHashIndex()

        # 3. 从槽页扫描数据填充索引
        for t_name, schema in self.catalog.tables.items():
            rows_with_rids = self.catalog.scan_table_with_rids(t_name)
            if not rows_with_rids:
                continue

            if len(schema.primary_key) == 1:
                pk_col = schema.primary_key[0]
                h_idx = self.hash_indexes[f"HASH_PK_{t_name}"]
                for rid, row in rows_with_rids:
                    h_idx.insert(row.get(pk_col), rid)

            for idx_name, idx_def in self.catalog.indexes.items():
                if idx_def.table_name != t_name:
                    continue
                col = idx_def.columns[0]
                if idx_def.index_type == "RTREE":
                    rt = self.rtree_indexes[idx_name]
                    for rid, row in rows_with_rids:
                        if row.get(col) is not None:
                            rt.insert(row[col], rid)
                elif idx_def.index_type == "BTREE":
                    bt = self.btree_indexes[idx_name]
                    items = [(row.get(col), rid) for rid, row in rows_with_rids if row.get(col) is not None]
                    bt.bulk_load(items)
                elif idx_def.index_type == "HASH":
                    hi = self.hash_indexes[idx_name]
                    for rid, row in rows_with_rids:
                        hi.insert(row.get(col), rid)

    def _index_insert(self, table_name: str, rid: Tuple[int, int], row: Dict[str, Any]) -> None:
        t_key = table_name.upper()
        schema = self.catalog.tables[t_key]
        if len(schema.primary_key) == 1:
            pk_col = schema.primary_key[0]
            h_idx = self.hash_indexes.setdefault(f"HASH_PK_{t_key}", DynamicHashIndex())
            h_idx.insert(row.get(pk_col), rid)

        for idx_name, idx_def in self.catalog.indexes.items():
            if idx_def.table_name != t_key:
                continue
            col = idx_def.columns[0]
            val = row.get(col)
            if val is None:
                continue
            if idx_def.index_type == "RTREE":
                self.rtree_indexes.setdefault(idx_name, RTreeIndex()).insert(val, rid)
            elif idx_def.index_type == "BTREE":
                self.btree_indexes.setdefault(idx_name, BPlusTreeIndex(order=16)).insert(val, rid)
            elif idx_def.index_type == "HASH":
                self.hash_indexes.setdefault(idx_name, DynamicHashIndex()).insert(val, rid)

    def _index_delete(self, table_name: str, rid: Tuple[int, int], row: Dict[str, Any]) -> None:
        t_key = table_name.upper()
        schema = self.catalog.tables[t_key]
        if len(schema.primary_key) == 1:
            pk_col = schema.primary_key[0]
            h_idx = self.hash_indexes.get(f"HASH_PK_{t_key}")
            if h_idx:
                h_idx.delete(row.get(pk_col), rid)

        for idx_name, idx_def in self.catalog.indexes.items():
            if idx_def.table_name != t_key:
                continue
            col = idx_def.columns[0]
            val = row.get(col)
            if idx_def.index_type == "RTREE":
                rt = self.rtree_indexes.get(idx_name)
                if rt:
                    rt.delete(rid)
            elif idx_def.index_type == "BTREE":
                bt = self.btree_indexes.get(idx_name)
                if bt and val is not None:
                    bt.delete(val, rid)
            elif idx_def.index_type == "HASH":
                hi = self.hash_indexes.get(idx_name)
                if hi and val is not None:
                    hi.delete(val, rid)

    # --- 脚本执行 ---
    def execute_script(self, script: str, execute_dml: bool = True, execute_select: bool = False) -> Dict[str, Any]:
        """解析并执行 Oracle SQL 脚本文件（如 oracle_schema.sql / xiu_platform_schema.sql）。"""
        stmts = split_sql_statements(script)
        ddl_count = 0
        dml_count = 0
        select_count = 0
        for s in stmts:
            res = self.ddl_executor.execute_ddl_statement(s)
            if res is not None:
                ddl_count += 1
                continue
            upper = s.strip().upper()
            if upper.startswith(("INSERT", "UPDATE", "DELETE")):
                if execute_dml:
                    self.execute(s)
                    dml_count += 1
            elif upper.startswith("SELECT"):
                if execute_select:
                    self.execute(s)
                    select_count += 1
        self.rebuild_all_indexes()
        self.buffer_pool.flush_all()
        self.catalog.save()
        return {
            "total_statements": len(stmts),
            "ddl_executed": ddl_count,
            "dml_executed": dml_count,
            "select_executed": select_count,
        }

    def execute_script_file(self, path: str, execute_dml: bool = True, execute_select: bool = False) -> Dict[str, Any]:
        with open(path, "r", encoding="utf-8") as f:
            return self.execute_script(f.read(), execute_dml=execute_dml, execute_select=execute_select)

    # --- 统一 SQL 执行入口 ---
    def execute(
        self,
        sql: str,
        join_strategy: str = "AUTO",
        view_mode: str = "RESOLUTION",
        optimizer_mode: str = "RBO",
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        self.buffer_pool.reset_stats()

        # 尝试 DDL
        ddl_res = self.ddl_executor.execute_ddl_statement(sql)
        if ddl_res is not None:
            self.rebuild_all_indexes()
            elapsed = round((time.perf_counter() - t0) * 1000, 3)
            return {
                "ok": True,
                "statement_type": ddl_res,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "elapsed_ms": elapsed,
                "rows_scanned": 0,
                "rtree_pruning_ratio": None,
                "buffer_pool_stats": self.buffer_pool.get_stats(),
                "explain_plan": None,
                "message": f"{ddl_res} 执行成功",
            }

        ast = parse_sql(sql)

        if isinstance(ast, InsertStmt):
            res = self._exec_insert(ast)
            elapsed = round((time.perf_counter() - t0) * 1000, 3)
            res["elapsed_ms"] = elapsed
            res["buffer_pool_stats"] = self.buffer_pool.get_stats()
            return res

        if isinstance(ast, UpdateStmt):
            res = self._exec_update(ast)
            elapsed = round((time.perf_counter() - t0) * 1000, 3)
            res["elapsed_ms"] = elapsed
            res["buffer_pool_stats"] = self.buffer_pool.get_stats()
            return res

        if isinstance(ast, DeleteStmt):
            res = self._exec_delete(ast)
            elapsed = round((time.perf_counter() - t0) * 1000, 3)
            res["elapsed_ms"] = elapsed
            res["buffer_pool_stats"] = self.buffer_pool.get_stats()
            return res

        if isinstance(ast, SelectStmt):
            telemetry = {"rows_scanned": 0, "rtree_pruning_ratios": [], "join_stats": [], "cbo_meta": None}
            cols, rows, explain = self._exec_select_top(
                ast,
                join_strategy=join_strategy,
                view_mode=view_mode,
                telemetry=telemetry,
                optimizer_mode=optimizer_mode,
            )
            elapsed = round((time.perf_counter() - t0) * 1000, 3)
            pruning = (
                round(sum(telemetry["rtree_pruning_ratios"]) / len(telemetry["rtree_pruning_ratios"]), 4)
                if telemetry["rtree_pruning_ratios"]
                else None
            )
            return {
                "ok": True,
                "statement_type": "SELECT",
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "elapsed_ms": elapsed,
                "rows_scanned": telemetry["rows_scanned"],
                "rtree_pruning_ratio": pruning,
                "rtree_pruning_pct": round(pruning * 100, 2) if pruning is not None else None,
                "join_strategy": join_strategy.upper(),
                "join_stats": telemetry["join_stats"],
                "view_mode": view_mode.upper(),
                "optimizer_mode": optimizer_mode.upper(),
                "cbo_meta": telemetry.get("cbo_meta"),
                "buffer_pool_stats": self.buffer_pool.get_stats(),
                "explain_plan": explain.to_dict() if explain else None,
                "message": f"查询完成 ({optimizer_mode.upper()})，返回 {len(rows)} 行",
            }

        raise ValueError("未知 SQL AST 类型")

    # --- DML 执行 ---
    def _exec_insert(self, stmt: InsertStmt) -> Dict[str, Any]:
        t_key = stmt.table.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，严禁执行 INSERT 操作")
        if t_key not in self.catalog.tables:
            raise ValueError(f"表 {t_key} 不存在")
        schema = self.catalog.tables[t_key]

        cols = stmt.columns if stmt.columns is not None else [c.name for c in schema.columns]
        if len(cols) != len(stmt.values):
            raise ValueError(f"INSERT 列数({len(cols)})与值数({len(stmt.values)})不匹配")

        raw_row: Dict[str, Any] = {}
        for c_name, v_expr in zip(cols, stmt.values):
            raw_row[c_name.upper()] = self._eval_expr(v_expr, {})

        rid = self.insert_row(t_key, raw_row)
        return {
            "ok": True,
            "statement_type": "INSERT",
            "columns": [],
            "rows": [],
            "row_count": 1,
            "rows_scanned": 0,
            "rtree_pruning_ratio": None,
            "explain_plan": None,
            "message": f"成功插入 1 行到 {t_key} (RID={rid})",
        }

    def _exec_update(self, stmt: UpdateStmt) -> Dict[str, Any]:
        t_key = stmt.table.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，严禁执行 UPDATE 操作")
        if t_key not in self.catalog.tables:
            raise ValueError(f"表 {t_key} 不存在")

        all_rows = self.catalog.scan_table_with_rids(t_key)
        updated = 0
        for rid, row in all_rows:
            ctx = self._make_row_context(t_key, t_key, row)
            if stmt.where is None or self._truthy(self._eval_expr(stmt.where, ctx)):
                new_data = dict(row)
                for col_name, val_expr in stmt.assignments:
                    new_data[col_name.upper()] = self._eval_expr(val_expr, ctx)
                validated = self.catalog.normalize_and_validate_row(
                    t_key, new_data, is_update=True, ignore_rid=rid
                )
                self._index_delete(t_key, rid, row)
                new_rid = self.catalog.update_row_physical(t_key, rid, validated)
                self._index_insert(t_key, new_rid, validated)
                updated += 1
        if updated:
            self._invalidate_cbo_stats(t_key)
        return {
            "ok": True,
            "statement_type": "UPDATE",
            "columns": [],
            "rows": [],
            "row_count": updated,
            "rows_scanned": len(all_rows),
            "rtree_pruning_ratio": None,
            "explain_plan": None,
            "message": f"成功更新 {t_key} 中 {updated} 行",
        }

    def _exec_delete(self, stmt: DeleteStmt) -> Dict[str, Any]:
        t_key = stmt.table.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，严禁执行 DELETE 操作")
        if t_key not in self.catalog.tables:
            raise ValueError(f"表 {t_key} 不存在")

        all_rows = self.catalog.scan_table_with_rids(t_key)
        deleted = 0
        for rid, row in all_rows:
            ctx = self._make_row_context(t_key, t_key, row)
            if stmt.where is None or self._truthy(self._eval_expr(stmt.where, ctx)):
                self.catalog.check_delete_referential_integrity(t_key, row)
                self.catalog.delete_row_physical(rid)
                self._index_delete(t_key, rid, row)
                deleted += 1
        if deleted:
            self._invalidate_cbo_stats(t_key)
        return {
            "ok": True,
            "statement_type": "DELETE",
            "columns": [],
            "rows": [],
            "row_count": deleted,
            "rows_scanned": len(all_rows),
            "rtree_pruning_ratio": None,
            "explain_plan": None,
            "message": f"成功从 {t_key} 删除 {deleted} 行",
        }

    # --- SELECT 执行 ---
    def _exec_select_top(
        self,
        stmt: SelectStmt,
        join_strategy: str = "AUTO",
        view_mode: str = "RESOLUTION",
        telemetry: Optional[Dict[str, Any]] = None,
        outer_row: Optional[Dict[str, Any]] = None,
        optimizer_mode: str = "RBO",
    ) -> Tuple[List[str], List[Dict[str, Any]], Optional[ExplainNode]]:
        if telemetry is None:
            telemetry = {"rows_scanned": 0, "rtree_pruning_ratios": [], "join_stats": []}

        v_mode = view_mode.upper()
        is_view = stmt.from_table is not None and stmt.from_table.name.upper() in self.catalog.views

        if is_view and v_mode == "RESOLUTION":
            resolved = resolve_view_ast(stmt, self.catalog)
            if resolved is not None:
                stmt = resolved

        if is_view and v_mode == "MATERIALIZATION":
            assert stmt.from_table is not None
            v_name = stmt.from_table.name.upper()
            v_alias = stmt.from_table.alias or v_name
            v_def = self.catalog.views[v_name]
            v_ast = parse_sql(v_def.sql_text)
            _, mat_rows, inner_explain = self._exec_select_single(
                v_ast,
                join_strategy=join_strategy,
                telemetry=telemetry,
                outer_row=outer_row,
                optimizer_mode=optimizer_mode,
            )
            # 包装为临时表上下文
            ctx_rows = [self._make_row_context(v_name, v_alias, r) for r in mat_rows]
            cols, out_rows = self._finish_select_pipeline(stmt, ctx_rows, telemetry, outer_row)
            explain = ExplainNode(
                "ViewMaterializationFilter",
                f"view={v_name}, materialized_rows={len(mat_rows)}",
                10.0 + (inner_explain.cost_estimate if inner_explain else 0.0),
                [inner_explain] if inner_explain else [],
            )
            return cols, out_rows, explain

        cols, rows, explain = self._exec_select_single(
            stmt,
            join_strategy=join_strategy,
            telemetry=telemetry,
            outer_row=outer_row,
            view_mode=v_mode if is_view else None,
            optimizer_mode=optimizer_mode,
        )

        # 处理 UNION / UNION ALL
        if stmt.union_next is not None:
            is_all, next_stmt = stmt.union_next
            _, next_rows, _ = self._exec_select_top(
                next_stmt, join_strategy=join_strategy, view_mode=view_mode, telemetry=telemetry
            )
            # 统一列名对齐到首个 SELECT 的列
            aligned_next = []
            for nr in next_rows:
                vals = list(nr.values())
                aligned_next.append({cols[i]: vals[i] if i < len(vals) else None for i in range(len(cols))})
            rows = rows + aligned_next
            if not is_all:
                seen = set()
                dedup = []
                for r in rows:
                    key = tuple(sorted((k, str(v)) for k, v in r.items()))
                    if key not in seen:
                        seen.add(key)
                        dedup.append(r)
                rows = dedup

        return cols, rows, explain

    def _exec_select_single(
        self,
        stmt: SelectStmt,
        join_strategy: str = "AUTO",
        telemetry: Optional[Dict[str, Any]] = None,
        outer_row: Optional[Dict[str, Any]] = None,
        view_mode: Optional[str] = None,
        optimizer_mode: str = "RBO",
    ) -> Tuple[List[str], List[Dict[str, Any]], ExplainNode]:
        if telemetry is None:
            telemetry = {"rows_scanned": 0, "rtree_pruning_ratios": [], "join_stats": []}
        trace = telemetry.setdefault("trace", [])

        # 修复：RBO 分支未定义 cbo_meta 导致 UnboundLocalError
        cbo_meta: Dict[str, Any] = {}
        if optimizer_mode.upper() == "CBO":
            if not hasattr(self, "cbo_optimizer"):
                self.cbo_optimizer = CBOOptimizer(self.catalog)
            explain, scan_plans, residual_where, eff_join, cbo_meta = self.cbo_optimizer.optimize(
                stmt, join_override=join_strategy, view_mode=view_mode
            )
            telemetry["cbo_meta"] = cbo_meta
        else:
            explain, scan_plans, residual_where, eff_join = self.optimizer.optimize(
                stmt, join_override=join_strategy, view_mode=view_mode
            )

        if stmt.from_table is None:
            ctx_rows = [{}]
        else:
            left_alias = stmt.from_table.alias or stmt.from_table.name
            ctx_rows = self._traced_scan(scan_plans[left_alias], telemetry, trace)

            join_clauses = stmt.joins
            planned_aliases = cbo_meta.get("recommended_join_order", [])
            if (
                optimizer_mode.upper() == "CBO"
                and stmt.joins
                and len(planned_aliases) == len(stmt.joins) + 1
                and set(planned_aliases) == set(scan_plans)
                and planned_aliases[0] == left_alias
            ):
                clauses_by_alias = {
                    clause.table.alias or clause.table.name: clause
                    for clause in stmt.joins
                }
                join_clauses = [clauses_by_alias[alias] for alias in planned_aliases[1:]]

            for j_clause in join_clauses:
                r_alias = j_clause.table.alias or j_clause.table.name
                right_rows = self._traced_scan(scan_plans[r_alias], telemetry, trace)
                left_in = len(ctx_rows)
                t_join = time.perf_counter()
                ctx_rows, j_stat = self._execute_join_step(
                    ctx_rows, right_rows, j_clause.on_cond, j_clause.join_type, eff_join, r_alias, scan_plans[r_alias].table_name
                )
                telemetry["join_stats"].append(j_stat)
                trace.append({
                    "kind": "join",
                    "operator": f"{j_stat.get('strategy', eff_join)} JOIN",
                    "alias": r_alias,
                    "table": scan_plans[r_alias].table_name,
                    "join_type": j_clause.join_type,
                    "rows_in": [left_in, len(right_rows)],
                    "rows_out": len(ctx_rows),
                    "comparisons": j_stat.get("comparisons"),
                    "build_side": j_stat.get("build_side"),
                    "ms": round((time.perf_counter() - t_join) * 1000, 3),
                })

            # 应用剩余 WHERE 条件（跨表/子查询）
            if residual_where:
                t_filter = time.perf_counter()
                filter_in = len(ctx_rows)
                sub_cache: Dict[int, Any] = {}
                semi_cache: Dict[int, Any] = {}
                outer_aliases = set(scan_plans.keys())
                filtered = []
                for row in ctx_rows:
                    merged = dict(outer_row, **row) if outer_row else row
                    ok = all(
                        self._truthy(
                            self._eval_expr(
                                pred,
                                merged,
                                sub_cache=sub_cache,
                                semi_cache=semi_cache,
                                outer_aliases=outer_aliases,
                            )
                        )
                        for pred in residual_where
                    )
                    if ok:
                        filtered.append(row)
                ctx_rows = filtered
                trace.append({
                    "kind": "filter",
                    "operator": "Filter",
                    "predicates": len(residual_where),
                    "rows_in": [filter_in],
                    "rows_out": len(ctx_rows),
                    "ms": round((time.perf_counter() - t_filter) * 1000, 3),
                })

        cols, final_rows = self._finish_select_pipeline(stmt, ctx_rows, telemetry, outer_row)
        return cols, final_rows, explain

    def _traced_scan(
        self, plan: ScanPlan, telemetry: Dict[str, Any], trace: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """执行单表扫描并记录访问路径、索引命中行数、谓词过滤后行数与耗时。"""
        before_scanned = telemetry["rows_scanned"]
        before_prune = len(telemetry["rtree_pruning_ratios"])
        t0 = time.perf_counter()
        rows = self._execute_scan(plan, telemetry)
        prune = telemetry["rtree_pruning_ratios"][before_prune:]
        schema = self.catalog.tables.get(plan.table_name.upper())
        trace.append({
            "kind": "scan",
            "operator": plan.access_path,
            "alias": plan.alias,
            "table": plan.table_name,
            "index": plan.index_name,
            "pushed_predicates": len(plan.pushed_predicates),
            "table_rows": len(self.catalog.scan_table_with_rids(plan.table_name)) if schema and plan.access_path != "FullTableScan" else None,
            "rows_in": [telemetry["rows_scanned"] - before_scanned],
            "rows_out": len(rows),
            "pruning_ratio": prune[0] if prune else None,
            "ms": round((time.perf_counter() - t0) * 1000, 3),
        })
        return rows

    def _execute_scan(self, plan: ScanPlan, telemetry: Dict[str, Any]) -> List[Dict[str, Any]]:
        t_key = plan.table_name.upper()
        candidate_rids: Optional[List[Tuple[int, int]]] = None

        # 利用自主索引加速扫描
        if plan.access_path == "HashIndexLookup" and plan.index_name:
            h_idx = self.hash_indexes.get(plan.index_name) or self.hash_indexes.get(f"HASH_PK_{t_key}")
            if h_idx:
                for p in plan.pushed_predicates:
                    if isinstance(p, BinaryOpExpr) and p.op == "=" and isinstance(p.right, LiteralExpr):
                        candidate_rids = h_idx.lookup(p.right.value)
                        break

        elif plan.access_path == "BPlusTreeScan" and plan.index_name:
            bt = self.btree_indexes.get(plan.index_name)
            if bt:
                for p in plan.pushed_predicates:
                    if isinstance(p, BinaryOpExpr) and isinstance(p.right, LiteralExpr):
                        v = p.right.value
                        if p.op == "=":
                            candidate_rids = bt.search_eq(v)
                        elif p.op == ">":
                            candidate_rids = bt.search_range(low=v, include_low=False)
                        elif p.op == ">=":
                            candidate_rids = bt.search_range(low=v, include_low=True)
                        elif p.op == "<":
                            candidate_rids = bt.search_range(high=v, include_high=False)
                        elif p.op == "<=":
                            candidate_rids = bt.search_range(high=v, include_high=True)
                        break
                    elif isinstance(p, BetweenExpr) and isinstance(p.low, LiteralExpr) and isinstance(p.high, LiteralExpr):
                        candidate_rids = bt.search_range(low=p.low.value, high=p.high.value)
                        break

        elif plan.access_path == "RTreeSpatialScan" and plan.index_name:
            rt = self.rtree_indexes.get(plan.index_name)
            if rt:
                for p in plan.pushed_predicates:
                    if isinstance(p, BinaryOpExpr) and isinstance(p.left, FuncCallExpr):
                        # 尝试从常量参数提取查询矩形
                        for arg in p.left.args:
                            if isinstance(arg, FuncCallExpr) and "SDO_GEOMETRY" in arg.name:
                                q_geom = self._eval_expr(arg, {})
                                cands, rstats = rt.range_query(q_geom)
                                candidate_rids = cands
                                telemetry["rtree_pruning_ratios"].append(rstats["pruning_ratio"])
                                break
                        if candidate_rids is not None:
                            break

        if candidate_rids is not None:
            raw_items = []
            for rid in candidate_rids:
                row = self.catalog.read_row_by_rid(rid)
                if row is not None:
                    raw_items.append((rid, row))
        else:
            raw_items = self.catalog.scan_table_with_rids(t_key)

        telemetry["rows_scanned"] += len(raw_items)
        out: List[Dict[str, Any]] = []
        for _, row in raw_items:
            ctx = self._make_row_context(t_key, plan.alias, row)
            if all(self._truthy(self._eval_expr(pred, ctx)) for pred in plan.pushed_predicates):
                out.append(ctx)
        return out

    def _execute_join_step(
        self,
        left_rows: List[Dict[str, Any]],
        right_rows: List[Dict[str, Any]],
        on_cond: Expr,
        join_type: str,
        strategy: str,
        right_alias: str,
        right_table: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        left_key_fn = None
        right_key_fn = None
        right_key_map = None

        if isinstance(on_cond, BinaryOpExpr) and on_cond.op == "=":
            if isinstance(on_cond.left, ColumnRefExpr) and isinstance(on_cond.right, ColumnRefExpr):
                l_ref, r_ref = on_cond.left, on_cond.right
                # 判断哪一侧属于 right_alias
                if r_ref.table == right_alias or (r_ref.table is None and l_ref.table != right_alias):
                    lk_name = f"{l_ref.table}.{l_ref.column}" if l_ref.table else l_ref.column
                    rk_name = f"{r_ref.table}.{r_ref.column}" if r_ref.table else r_ref.column
                else:
                    lk_name = f"{r_ref.table}.{r_ref.column}" if r_ref.table else r_ref.column
                    rk_name = f"{l_ref.table}.{l_ref.column}" if l_ref.table else l_ref.column

                left_key_fn = lambda r, k=lk_name: r.get(k)
                right_key_fn = lambda r, k=rk_name: r.get(k)

                if strategy == "NL":
                    # 为 Index Nested Loop Join 构建或利用索引键映射
                    right_key_map = {}
                    for rr in right_rows:
                        rv = rr.get(rk_name)
                        if rv is not None:
                            right_key_map.setdefault(rv, []).append(rr)

        def pred_fn(merged: Dict[str, Any]) -> bool:
            return self._truthy(self._eval_expr(on_cond, merged))

        return execute_join(
            left_rows=left_rows,
            right_rows=right_rows,
            pred_fn=pred_fn,
            strategy=strategy,
            join_type=join_type,
            left_key_fn=left_key_fn,
            right_key_fn=right_key_fn,
            right_key_map=right_key_map,
        )

    def _finish_select_pipeline(
        self,
        stmt: SelectStmt,
        ctx_rows: List[Dict[str, Any]],
        telemetry: Dict[str, Any],
        outer_row: Optional[Dict[str, Any]],
    ) -> Tuple[List[str], List[Dict[str, Any]]]:
        has_agg = bool(stmt.group_by) or any(self._contains_agg(it.expr) for it in stmt.items)

        if has_agg:
            groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
            if stmt.group_by:
                for row in ctx_rows:
                    key = tuple(self._eval_expr(g, row) for g in stmt.group_by)
                    groups.setdefault(key, []).append(row)
            else:
                groups[()] = ctx_rows

            projected: List[Dict[str, Any]] = []
            for _, grp_rows in groups.items():
                rep = grp_rows[0] if grp_rows else {}
                if stmt.having is not None:
                    if not self._truthy(self._eval_expr(stmt.having, rep, group_rows=grp_rows)):
                        continue
                out_row: Dict[str, Any] = {}
                for idx, it in enumerate(stmt.items):
                    col_name = self._derive_col_name(it, idx)
                    out_row[col_name] = self._eval_expr(it.expr, rep, group_rows=grp_rows)
                projected.append(out_row)
        else:
            # 预先计算窗口函数 (ROW_NUMBER / RANK / DENSE_RANK)
            win_values: Dict[int, Dict[int, Any]] = {}
            for idx, it in enumerate(stmt.items):
                if isinstance(it.expr, WindowFuncExpr):
                    win_values[idx] = self._compute_window_func(it.expr, ctx_rows)

            projected = []
            for r_idx, row in enumerate(ctx_rows):
                merged = dict(outer_row, **row) if outer_row else row
                out_row = {}
                for idx, it in enumerate(stmt.items):
                    if isinstance(it.expr, StarExpr):
                        target_alias = it.expr.table
                        for k, v in row.items():
                            if "." not in k:
                                if target_alias is None:
                                    out_row[k] = v
                            elif target_alias and k.startswith(f"{target_alias}."):
                                out_row[k.split(".", 1)[1]] = v
                    elif isinstance(it.expr, WindowFuncExpr):
                        col_name = self._derive_col_name(it, idx)
                        out_row[col_name] = win_values[idx].get(r_idx)
                    else:
                        col_name = self._derive_col_name(it, idx)
                        out_row[col_name] = self._eval_expr(it.expr, merged)
                projected.append(out_row)

        if stmt.distinct:
            seen = set()
            dedup = []
            for r in projected:
                k = tuple((col, str(val)) for col, val in r.items())
                if k not in seen:
                    seen.add(k)
                    dedup.append(r)
            projected = dedup

        if stmt.order_by:
            paired = list(zip(projected, ctx_rows if not has_agg else projected))
            for ob in reversed(stmt.order_by):
                def sort_key(pair: Tuple[Dict[str, Any], Dict[str, Any]], ob_item=ob) -> Tuple[int, Any]:
                    proj_r, full_r = pair
                    val = None
                    if isinstance(ob_item.expr, ColumnRefExpr):
                        if ob_item.expr.column in proj_r:
                            val = proj_r[ob_item.expr.column]
                        elif ob_item.expr.table and f"{ob_item.expr.table}.{ob_item.expr.column}" in full_r:
                            val = full_r[f"{ob_item.expr.table}.{ob_item.expr.column}"]
                        elif ob_item.expr.column in full_r:
                            val = full_r[ob_item.expr.column]
                    if val is None:
                        val = self._eval_expr(ob_item.expr, full_r)
                    return (1, "") if val is None else (0, val)

                paired.sort(key=sort_key, reverse=ob.desc)
            projected = [p[0] for p in paired]

        if stmt.limit is not None:
            projected = projected[: stmt.limit]

        cols = list(projected[0].keys()) if projected else [
            self._derive_col_name(it, i) for i, it in enumerate(stmt.items) if not isinstance(it.expr, StarExpr)
        ]
        return cols, projected

    def _compute_window_func(
        self, win: WindowFuncExpr, ctx_rows: List[Dict[str, Any]]
    ) -> Dict[int, Any]:
        """计算分区窗口函数：ROW_NUMBER / RANK / DENSE_RANK。"""
        partitions: Dict[Tuple[Any, ...], List[int]] = {}
        for i, row in enumerate(ctx_rows):
            pkey = tuple(self._eval_expr(e, row) for e in win.partition_by) if win.partition_by else ()
            partitions.setdefault(pkey, []).append(i)

        results: Dict[int, Any] = {}
        fn = win.func_name.upper()
        for _, indices in partitions.items():
            ordered = list(indices)
            if win.order_by:
                for ob in reversed(win.order_by):
                    def _k(row_idx: int, ob_item=ob) -> Tuple[int, Any]:
                        v = self._eval_expr(ob_item.expr, ctx_rows[row_idx])
                        return (1, "") if v is None else (0, v)
                    ordered.sort(key=_k, reverse=ob.desc)

            prev_order_key = None
            rank_val = 0
            dense_rank_val = 0
            for pos, row_idx in enumerate(ordered, start=1):
                cur_order_key = tuple(self._eval_expr(ob.expr, ctx_rows[row_idx]) for ob in win.order_by)
                if pos == 1 or cur_order_key != prev_order_key:
                    rank_val = pos
                    dense_rank_val += 1
                    prev_order_key = cur_order_key
                if fn == "ROW_NUMBER":
                    results[row_idx] = pos
                elif fn == "RANK":
                    results[row_idx] = rank_val
                elif fn == "DENSE_RANK":
                    results[row_idx] = dense_rank_val
                else:
                    results[row_idx] = pos
        return results

    def _derive_col_name(self, item: SelectItem, idx: int) -> str:
        if item.alias:
            return item.alias.upper()
        if isinstance(item.expr, ColumnRefExpr):
            return item.expr.column.upper()
        if isinstance(item.expr, FuncCallExpr):
            return item.expr.name.upper()
        if isinstance(item.expr, WindowFuncExpr):
            return item.expr.func_name.upper()
        return f"COL_{idx + 1}"

    def _contains_agg(self, expr: Expr) -> bool:
        if isinstance(expr, FuncCallExpr):
            if expr.name.upper() in ("COUNT", "SUM", "AVG", "MIN", "MAX"):
                return True
            return any(self._contains_agg(a) for a in expr.args)
        if isinstance(expr, BinaryOpExpr):
            return self._contains_agg(expr.left) or self._contains_agg(expr.right)
        return False

    def _make_row_context(self, table_name: str, alias: str, row: Dict[str, Any]) -> Dict[str, Any]:
        ctx: Dict[str, Any] = {}
        for k, v in row.items():
            uk = k.upper()
            ctx[uk] = v
            ctx[f"{alias}.{uk}"] = v
            if table_name != alias:
                ctx[f"{table_name}.{uk}"] = v
        return ctx

    def _truthy(self, val: Any) -> bool:
        if val is None or val is False:
            return False
        if isinstance(val, str) and val.upper() == "FALSE":
            return False
        return bool(val)

    def _eval_expr(
        self,
        expr: Expr,
        row: Dict[str, Any],
        group_rows: Optional[List[Dict[str, Any]]] = None,
        sub_cache: Optional[Dict[int, Any]] = None,
        semi_cache: Optional[Dict[int, Any]] = None,
        outer_aliases: Optional[set] = None,
    ) -> Any:
        if isinstance(expr, LiteralExpr):
            return expr.value

        if isinstance(expr, CaseWhenExpr):
            for cond, res_expr in expr.whens:
                if self._truthy(self._eval_expr(cond, row, group_rows, sub_cache, semi_cache, outer_aliases)):
                    return self._eval_expr(res_expr, row, group_rows, sub_cache, semi_cache, outer_aliases)
            if expr.else_expr is not None:
                return self._eval_expr(expr.else_expr, row, group_rows, sub_cache, semi_cache, outer_aliases)
            return None

        if isinstance(expr, ColumnRefExpr):
            if expr.table:
                if expr.column in ("NEXTVAL", "CURRVAL") and expr.table in self.catalog.sequences:
                    seq = self.catalog.sequences[expr.table]
                    return seq.nextval() if expr.column == "NEXTVAL" else seq.currval()
                key = f"{expr.table}.{expr.column}"
                if key in row:
                    return row[key]
            if expr.column == "SYSDATE":
                return datetime.date.today().isoformat()
            return row.get(expr.column)

        if isinstance(expr, UnaryOpExpr):
            v = self._eval_expr(expr.operand, row, group_rows, sub_cache, semi_cache, outer_aliases)
            if expr.op == "-":
                return -v if v is not None else None
            if expr.op == "NOT":
                return not self._truthy(v)

        if isinstance(expr, IsNullExpr):
            v = self._eval_expr(expr.expr, row, group_rows, sub_cache, semi_cache, outer_aliases)
            return (v is not None) if expr.negated else (v is None)

        if isinstance(expr, InListExpr):
            v = self._eval_expr(expr.expr, row, group_rows, sub_cache, semi_cache, outer_aliases)
            vals = [self._eval_expr(i, row, group_rows) for i in expr.items]
            res = v in vals if v is not None else False
            return (not res) if expr.negated else res

        if isinstance(expr, BetweenExpr):
            v = self._eval_expr(expr.expr, row, group_rows)
            lo = self._eval_expr(expr.low, row, group_rows)
            hi = self._eval_expr(expr.high, row, group_rows)
            if v is None or lo is None or hi is None:
                return False
            res = lo <= v <= hi
            return (not res) if expr.negated else res

        if isinstance(expr, InSubqueryExpr):
            v = self._eval_expr(expr.expr, row, group_rows)
            return eval_in_subquery(
                expr,
                v,
                lambda sub, o_row: self._exec_select_top(sub, outer_row=o_row)[1],
                outer_row=row,
                cache=sub_cache,
            )

        if isinstance(expr, ScalarSubqueryExpr):
            return eval_scalar_subquery(
                expr,
                lambda sub, o_row: self._exec_select_top(sub, outer_row=o_row)[1],
                outer_row=row,
                cache=sub_cache,
            )

        if isinstance(expr, ExistsExpr):
            return eval_exists_subquery(
                expr,
                row,
                lambda sub, o_row: self._exec_select_top(sub, outer_row=o_row)[1],
                semijoin_cache=semi_cache,
                outer_aliases=outer_aliases,
            )

        if isinstance(expr, BinaryOpExpr):
            if expr.op == "AND":
                return self._truthy(self._eval_expr(expr.left, row, group_rows, sub_cache, semi_cache, outer_aliases)) and self._truthy(
                    self._eval_expr(expr.right, row, group_rows, sub_cache, semi_cache, outer_aliases)
                )
            if expr.op == "OR":
                return self._truthy(self._eval_expr(expr.left, row, group_rows, sub_cache, semi_cache, outer_aliases)) or self._truthy(
                    self._eval_expr(expr.right, row, group_rows, sub_cache, semi_cache, outer_aliases)
                )
            lv = self._eval_expr(expr.left, row, group_rows, sub_cache, semi_cache, outer_aliases)
            rv = self._eval_expr(expr.right, row, group_rows, sub_cache, semi_cache, outer_aliases)
            if lv is None or rv is None:
                return False
            if expr.op == "=":
                return lv == rv
            if expr.op in ("!=", "<>"):
                return lv != rv
            if expr.op == "<":
                return lv < rv
            if expr.op == "<=":
                return lv <= rv
            if expr.op == ">":
                return lv > rv
            if expr.op == ">=":
                return lv >= rv
            if expr.op == "+":
                return lv + rv
            if expr.op == "-":
                return lv - rv
            if expr.op == "*":
                return lv * rv
            if expr.op == "/":
                return lv / rv if rv != 0 else None
            if expr.op in ("LIKE", "NOT LIKE"):
                pat = "^" + re.escape(str(rv)).replace("%", ".*").replace("_", ".") + "$"
                matched = bool(re.match(pat, str(lv), re.I))
                return (not matched) if expr.op == "NOT LIKE" else matched

        if isinstance(expr, FuncCallExpr):
            return self._eval_func(expr, row, group_rows)

        return None

    def _eval_func(
        self,
        expr: FuncCallExpr,
        row: Dict[str, Any],
        group_rows: Optional[List[Dict[str, Any]]] = None,
    ) -> Any:
        fn = expr.name.upper()
        # 聚合函数
        if fn in ("COUNT", "SUM", "AVG", "MIN", "MAX"):
            rows = group_rows if group_rows is not None else [row]
            if fn == "COUNT":
                if expr.args and isinstance(expr.args[0], StarExpr):
                    return len(rows)
                vals = [self._eval_expr(expr.args[0], r) for r in rows]
                return sum(1 for v in vals if v is not None)
            vals = [self._eval_expr(expr.args[0], r) for r in rows]
            nums = [v for v in vals if v is not None]
            if not nums:
                return 0 if fn == "SUM" else None
            if fn == "SUM":
                return round(sum(nums), 4)
            if fn == "AVG":
                return round(sum(nums) / len(nums), 4)
            if fn == "MIN":
                return min(nums)
            if fn == "MAX":
                return max(nums)

        # 空间构造器
        if fn == "SDO_POINT_TYPE":
            args = [self._eval_expr(a, row) for a in expr.args]
            return (float(args[0]), float(args[1]), float(args[2]) if len(args) > 2 and args[2] is not None else None)
        if fn in ("SDO_ELEM_INFO_ARRAY", "SDO_ORDINATE_ARRAY"):
            return [self._eval_expr(a, row) for a in expr.args]
        if fn == "SDO_GEOMETRY":
            args = [self._eval_expr(a, row) for a in expr.args]
            gtype = int(args[0])
            srid = int(args[1]) if len(args) > 1 and args[1] is not None else 4326
            pt = args[2] if len(args) > 2 else None
            elem = args[3] if len(args) > 3 else None
            ords = args[4] if len(args) > 4 else None
            return SDOGeometry(gtype, srid, pt, elem, ords).to_dict()

        # 空间拓扑与几何算法 (兼容 SDO_* 与 ST_*)
        args = [self._eval_expr(a, row) for a in expr.args]
        if fn in ("SDO_CONTAINS", "ST_CONTAINS"):
            return sdo_contains(args[0], args[1])
        if fn == "SDO_RELATE":
            mask = str(args[2]) if len(args) > 2 else "mask=ANYINTERACT"
            return sdo_relate(args[0], args[1], mask)
        if fn in ("SDO_INTERSECTS", "ST_INTERSECTS"):
            return sdo_intersects(args[0], args[1])
        if fn in ("SDO_WITHIN_DISTANCE", "ST_DWITHIN"):
            return sdo_within_distance(args[0], args[1], float(args[2]))
        if fn in ("SDO_DISTANCE", "ST_DISTANCE"):
            return round(sdo_distance(args[0], args[1]), 6)
        if fn in ("SDO_AREA", "ST_AREA"):
            return round(sdo_area(args[0]), 6)
        if fn in ("SDO_CENTROID", "ST_CENTROID"):
            return sdo_centroid(args[0]).to_dict()
        if fn in ("SDO_CONVEX_HULL", "ST_CONVEXHULL"):
            return sdo_convex_hull(args).to_dict()
        if fn in ("SDO_HAVERSINE", "ST_HAVERSINE"):
            return round(sdo_haversine_distance(args[0], args[1]), 2)
        if fn in ("SDO_SIMPLIFY", "ST_SIMPLIFY"):
            return sdo_simplify(args[0], float(args[1])).to_dict()
        if fn in ("SDO_BUFFER", "ST_BUFFER"):
            qsegs = int(args[2]) if len(args) > 2 else 16
            return sdo_buffer(args[0], float(args[1]), quad_segs=qsegs).to_dict()
        if fn in ("SDO_RELATE_MATRIX", "DE9IM"):
            return relate_matrix(args[0], args[1])
        if fn == "MORTON_ENCODE":
            bits = int(args[2]) if len(args) > 2 else 16
            return morton_encode(int(args[0]), int(args[1]), bits=bits)
        if fn == "HILBERT_ENCODE":
            bits = int(args[2]) if len(args) > 2 else 16
            return hilbert_encode(int(args[0]), int(args[1]), bits=bits)
        if fn in ("SDO_NN", "SDO_KNN"):
            # SDO_NN(layer_or_pt, target_pt, k)
            k = int(args[2]) if len(args) > 2 else 3
            pt_g = SDOGeometry.from_any(args[1])
            pts = pt_g.get_points()
            if pts:
                res = self.knn_companies(pts[0][0], pts[0][1], k=k)
                return res
            return []
        if fn == "ROUND":
            val = float(args[0]) if args[0] is not None else 0.0
            nd = int(args[1]) if len(args) > 1 else 0
            return round(val, nd)

        raise ValueError(f"不支持的 SQL 函数: {fn}")

    # --- 高层 CRUD 与空间分析服务方法 ---
    def nextval(self, seq_name: str = "XIU_GLOBAL_ID_SEQ") -> int:
        key = seq_name.upper()
        if key not in self.catalog.sequences:
            raise ValueError(f"序列 {key} 不存在")
        val = self.catalog.sequences[key].nextval()
        self.catalog.save()
        return val

    def insert_row(self, table_name: str, data: Dict[str, Any]) -> Tuple[int, int]:
        t_key = table_name.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，禁止写入")
        validated = self.catalog.normalize_and_validate_row(t_key, data, is_update=False)
        rid = self.catalog.insert_row_physical(t_key, validated)
        self._index_insert(t_key, rid, validated)
        self._invalidate_cbo_stats(t_key)
        return rid

    def update_row_by_pk(self, table_name: str, pk_values: Dict[str, Any], updates: Dict[str, Any]) -> Dict[str, Any]:
        t_key = table_name.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，禁止修改")
        schema = self.catalog.tables[t_key]
        pk_upper = {k.upper(): v for k, v in pk_values.items()}
        for rid, row in self.catalog.scan_table_with_rids(t_key):
            if all(str(row.get(c)) == str(pk_upper.get(c)) for c in schema.primary_key):
                new_data = dict(row)
                for k, v in updates.items():
                    new_data[k.upper()] = v
                validated = self.catalog.normalize_and_validate_row(
                    t_key, new_data, is_update=True, ignore_rid=rid
                )
                self._index_delete(t_key, rid, row)
                new_rid = self.catalog.update_row_physical(t_key, rid, validated)
                self._index_insert(t_key, new_rid, validated)
                self._invalidate_cbo_stats(t_key)
                return validated
        raise KeyError(f"在 {t_key} 中未找到主键 {pk_values} 对应的记录")

    def delete_row_by_pk(self, table_name: str, pk_values: Dict[str, Any]) -> bool:
        t_key = table_name.upper()
        if t_key in self.catalog.views:
            raise ReadOnlyViewError(f"视图 {t_key} 为只读视图，禁止删除")
        schema = self.catalog.tables[t_key]
        pk_upper = {k.upper(): v for k, v in pk_values.items()}
        for rid, row in self.catalog.scan_table_with_rids(t_key):
            if all(str(row.get(c)) == str(pk_upper.get(c)) for c in schema.primary_key):
                self.catalog.check_delete_referential_integrity(t_key, row)
                self.catalog.delete_row_physical(rid)
                self._index_delete(t_key, rid, row)
                self._invalidate_cbo_stats(t_key)
                return True
        raise KeyError(f"在 {t_key} 中未找到主键 {pk_values} 对应的记录")

    def _invalidate_cbo_stats(self, table_name: str) -> None:
        """写入后清除该表统计，避免 CBO 使用过期基数或直方图。"""
        cbo = getattr(self, "cbo_optimizer", None)
        if cbo is not None:
            cbo.stats_cache.pop(table_name.upper(), None)

    def get_table_rows(self, table_name: str) -> List[Dict[str, Any]]:
        t_key = table_name.upper()
        if t_key in self.catalog.views:
            res = self.execute(f"SELECT * FROM {t_key}")
            return res["rows"]
        return [row for _, row in self.catalog.scan_table_with_rids(t_key)]

    def knn_companies(self, lon: float, lat: float, k: int = 3) -> List[Dict[str, Any]]:
        """基于 R-Tree 分支限界检索距离目标点最近的 K 家 OPC 企业。"""
        rt = self.rtree_indexes.get("S2_COMPANY_SIDX")
        if rt is None or rt.size == 0:
            return []
        hits = rt.knn_search((lon, lat), k=k)
        out = []
        for h in hits:
            row = self.catalog.read_row_by_rid(h["rid"])
            if row:
                out.append(
                    {
                        "company_id": row["COMPANY_ID"],
                        "company_name": row["COMPANY_NAME"],
                        "ai_direction": row.get("AI_DIRECTION"),
                        "area_id": row["AREA_ID"],
                        "distance": h["distance"],
                        "geom": row["GEOM"],
                    }
                )
        return out

    def buffer_analysis(self, lon: float, lat: float, radius: float) -> Dict[str, Any]:
        """缓冲区分析：R-Tree MBR 粗过滤 + 精确欧氏距离验算命中企业与客户。"""
        center = SDOGeometry.point(lon, lat)
        from geocoredb.spatial.sdo_geometry import BoundingBox

        q_mbr = BoundingBox(lon - radius, lat - radius, lon + radius, lat + radius)

        hit_companies = []
        rt_comp = self.rtree_indexes.get("S2_COMPANY_SIDX")
        pruning_comp = 0.0
        if rt_comp and rt_comp.size > 0:
            cands, stats = rt_comp.range_query(q_mbr)
            pruning_comp = stats["pruning_ratio"]
            for rid in cands:
                row = self.catalog.read_row_by_rid(rid)
                if row and sdo_within_distance(row["GEOM"], center, radius) == "TRUE":
                    d = round(sdo_distance(row["GEOM"], center), 6)
                    hit_companies.append({**row, "distance": d})

        hit_customers = []
        rt_cust = self.rtree_indexes.get("S2_CUSTOMER_SIDX")
        pruning_cust = 0.0
        if rt_cust and rt_cust.size > 0:
            cands, stats = rt_cust.range_query(q_mbr)
            pruning_cust = stats["pruning_ratio"]
            for rid in cands:
                row = self.catalog.read_row_by_rid(rid)
                if row and sdo_within_distance(row["GEOM"], center, radius) == "TRUE":
                    d = round(sdo_distance(row["GEOM"], center), 6)
                    hit_customers.append({**row, "distance": d})

        return {
            "center": [lon, lat],
            "radius": radius,
            "companies": hit_companies,
            "customers": hit_customers,
            "pruning_ratio": round((pruning_comp + pruning_cust) / 2, 4),
        }

    def area_convex_hulls(self) -> List[Dict[str, Any]]:
        """片区凸包覆盖评估：利用 Andrew 单调链生成各服务片区内实际点群的最小凸包及覆盖率。"""
        areas = self.get_table_rows("S2_SERVICE_AREA")
        companies = self.get_table_rows("S2_OPC_COMPANY")
        customers = self.get_table_rows("S2_CUSTOMER")

        results = []
        for area in areas:
            aid = area["AREA_ID"]
            a_geom = SDOGeometry.from_any(area["GEOM"])
            a_pts = a_geom.get_points()
            area_val = shoelace_area(a_pts)
            cx, cy = polygon_centroid(a_pts)

            pts_in_area: List[Tuple[float, float]] = []
            for comp in companies:
                if comp["AREA_ID"] == aid:
                    pts_in_area.extend(SDOGeometry.from_any(comp["GEOM"]).get_points())
            for cust in customers:
                if cust["AREA_ID"] == aid:
                    pts_in_area.extend(SDOGeometry.from_any(cust["GEOM"]).get_points())

            hull = andrew_convex_hull(pts_in_area) if len(pts_in_area) >= 3 else pts_in_area
            hull_area = shoelace_area(hull) if len(hull) >= 3 else 0.0
            coverage = round(min(1.0, hull_area / area_val), 4) if area_val > 0 else 0.0
            results.append(
                {
                    "area_id": aid,
                    "area_name": area["AREA_NAME"],
                    "area_level": area["AREA_LEVEL"],
                    "shoelace_area": round(area_val, 6),
                    "centroid": [round(cx, 6), round(cy, 6)],
                    "point_count": len(pts_in_area),
                    "hull_coords": [[round(x, 6), round(y, 6)] for x, y in hull],
                    "hull_area": round(hull_area, 6),
                    "coverage_ratio": coverage,
                    "coverage_pct": round(coverage * 100, 2),
                }
            )
        return results

    def audit_cross_area_orders(self) -> Dict[str, Any]:
        """跨区越界订单审计：检查 S2_AI_ORDER 客户点位是否落在产品 S2_PRODUCT_AREA 允许的服务片区多边形内。"""
        orders = self.get_table_rows("S2_AI_ORDER")
        customers = {c["CUSTOMER_ID"]: c for c in self.get_table_rows("S2_CUSTOMER")}
        products = {p["PRODUCT_ID"]: p for p in self.get_table_rows("S2_AI_PRODUCT")}
        areas = {a["AREA_ID"]: a for a in self.get_table_rows("S2_SERVICE_AREA")}
        pa_rows = self.get_table_rows("S2_PRODUCT_AREA")

        allowed_areas_by_prod: Dict[int, List[int]] = {}
        for pa in pa_rows:
            allowed_areas_by_prod.setdefault(pa["PRODUCT_ID"], []).append(pa["AREA_ID"])

        violations = []
        compliant_count = 0
        for o in orders:
            cust = customers.get(o["CUSTOMER_ID"])
            prod = products.get(o["PRODUCT_ID"])
            if not cust or not prod:
                continue
            allowed_aids = allowed_areas_by_prod.get(o["PRODUCT_ID"], [])
            in_any_allowed = False
            for aid in allowed_aids:
                area_obj = areas.get(aid)
                if area_obj and sdo_contains(area_obj["GEOM"], cust["GEOM"]) == "TRUE":
                    in_any_allowed = True
                    break

            if not in_any_allowed:
                cust_pts = SDOGeometry.from_any(cust["GEOM"]).get_points()
                violations.append(
                    {
                        "order_id": o["ORDER_ID"],
                        "order_date": o["ORDER_DATE"],
                        "amount": o["AMOUNT"],
                        "product_id": prod["PRODUCT_ID"],
                        "product_name": prod["PRODUCT_NAME"],
                        "customer_id": cust["CUSTOMER_ID"],
                        "customer_name": cust["CUSTOMER_NAME"],
                        "customer_area_id": cust["AREA_ID"],
                        "allowed_area_ids": allowed_aids,
                        "customer_coord": list(cust_pts[0]) if cust_pts else None,
                        "reason": "客户空间坐标未落入该产品 S2_PRODUCT_AREA 授权的任意服务片区多边形内",
                    }
                )
            else:
                compliant_count += 1

        return {
            "total_orders": len(orders),
            "compliant_orders": compliant_count,
            "violation_count": len(violations),
            "violations": violations,
        }
