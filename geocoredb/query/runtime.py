"""B-owned integration: CBO execution and page-wise Volcano scans.

The storage kernel stays untouched. Import this facade from server.py or clients.
"""
from __future__ import annotations

import copy
import json
from dataclasses import fields, is_dataclass

from geocoredb.storage.kernel import GeoCoreDB as StorageDB
from geocoredb.query.cbo_optimizer import CBOOptimizer
from geocoredb.query.optimizer import ExplainNode, split_conjuncts, collect_referenced_tables
from geocoredb.query.parser import (BinaryOpExpr, JoinClause, LiteralExpr,
    WindowFuncExpr, ExistsExpr, InSubqueryExpr, ScalarSubqueryExpr, CaseWhenExpr, UnaryOpExpr)
from geocoredb.query.volcano import SeqScanOp, FilterOp, LimitOp, HashJoinOp, ProjectOp
from geocoredb.query.parser import ColumnRefExpr, StarExpr


def contains(expr, types):
    if isinstance(expr, types):
        return True
    if isinstance(expr, (list, tuple)):
        return any(contains(x, types) for x in expr)
    if is_dataclass(expr):
        return any(contains(getattr(expr, f.name), types) for f in fields(expr))
    return False


class GeoCoreDB(StorageDB):
    """Query facade compatible with A's persistent storage subclass."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cbo_optimizer = CBOOptimizer(self.catalog)

    def _contains_agg(self, expr):
        if isinstance(expr, CaseWhenExpr):
            return any(self._contains_agg(x) for pair in expr.whens for x in pair) or (
                expr.else_expr is not None and self._contains_agg(expr.else_expr))
        if isinstance(expr, UnaryOpExpr):
            return self._contains_agg(expr.operand)
        return super()._contains_agg(expr)

    def _reorder(self, stmt, order):
        if not stmt.joins or not self.cbo_optimizer.can_reorder(stmt):
            return stmt
        result = copy.deepcopy(stmt)
        refs = {t.alias or t.name: t for t in [result.from_table] + [j.table for j in result.joins]}
        pending = [p for j in result.joins for p in split_conjuncts(j.on_cond)]
        result.from_table = refs[order[0]]
        result.joins = []
        available = {order[0]}
        for alias in order[1:]:
            available.add(alias)
            ready = [p for p in pending if collect_referenced_tables(p) <= available]
            pending = [p for p in pending if p not in ready]
            condition = LiteralExpr(True)
            for p in ready:
                condition = p if isinstance(condition, LiteralExpr) else BinaryOpExpr("AND", condition, p)
            result.joins.append(JoinClause("INNER", refs[alias], condition))
        if pending:
            raise ValueError("JOIN predicate references an unknown alias")
        return result

    def _iter_scan(self, plan, telemetry):
        # Index scans retain A's index-aware implementation. Full scans are lazy,
        # copying one page of payloads at a time so LIMIT never pins a page.
        if plan.access_path != "FullTableScan":
            yield from super()._execute_scan(plan, telemetry)
            return
        for pid in self.catalog.tables[plan.table_name].page_ids:
            page = self.buffer_pool.fetch_page(pid)
            try:
                payloads = [raw for _, raw in page.iter_active_slots()]
            finally:
                self.buffer_pool.unpin_page(pid, is_dirty=False)
            for raw in payloads:
                telemetry["rows_scanned"] += 1
                ctx = self._make_row_context(plan.table_name, plan.alias, json.loads(raw.decode("utf-8")))
                if all(self._truthy(self._eval_expr(p, ctx)) for p in plan.pushed_predicates):
                    yield ctx

    def _exec_select_single(self, stmt, join_strategy="AUTO", telemetry=None,
                            outer_row=None, view_mode=None, optimizer_mode="RBO"):
        if telemetry is None:
            telemetry = {"rows_scanned": 0, "rtree_pruning_ratios": [], "join_stats": []}
        if optimizer_mode.upper() not in ("RBO", "CBO"):
            raise ValueError("optimizer_mode must be RBO or CBO")
        meta = None
        actual = stmt
        if optimizer_mode.upper() == "CBO":
            explain, plans, residual, strategy, meta = self.cbo_optimizer.optimize(stmt, join_strategy, view_mode)
            actual = self._reorder(stmt, meta["recommended_join_order"])
            meta["executed_join_order"] = [t.alias or t.name for t in ([actual.from_table] if actual.from_table else []) + [j.table for j in actual.joins]]
        else:
            explain, plans, residual, strategy = self.optimizer.optimize(stmt, join_strategy, view_mode)
        streamable = (actual.from_table is not None and not actual.group_by
                      and not actual.having and not actual.order_by and not actual.distinct
                      and not any(self._contains_agg(it.expr) for it in actual.items)
                      and not contains(actual, (WindowFuncExpr, ExistsExpr, InSubqueryExpr, ScalarSubqueryExpr)))
        # Hash joins can stream the probe side. MERGE/NL and outer joins use
        # the existing materializing executors, with the same result semantics.
        join_keys = []
        for j in actual.joins:
            ra = j.table.alias or j.table.name
            key = next((p for p in split_conjuncts(j.on_cond)
                        if isinstance(p, BinaryOpExpr) and p.op == "="
                        and isinstance(p.left, ColumnRefExpr) and isinstance(p.right, ColumnRefExpr)
                        and p.left.table and p.right.table
                        and ((p.left.table == ra) != (p.right.table == ra))), None)
            if j.join_type != "INNER" or key is None or strategy not in ("AUTO", "HASH"):
                streamable = False
            join_keys.append(key)
        if streamable:
            alias = actual.from_table.alias or actual.from_table.name
            source = self._iter_scan(plans[alias], telemetry)
            sources = [source]
            op = SeqScanOp(source)
            join_ops = []
            for clause, key in zip(actual.joins, join_keys):
                ra = clause.table.alias or clause.table.name
                right_source = self._iter_scan(plans[ra], telemetry)
                sources.append(right_source)
                left_ref, right_ref = (key.right, key.left) if key.left.table == ra else (key.left, key.right)
                lk, rk = f"{left_ref.table}.{left_ref.column}", f"{right_ref.table}.{right_ref.column}"
                joined = HashJoinOp(op, SeqScanOp(right_source), lambda r,k=lk:r.get(k), lambda r,k=rk:r.get(k))
                join_ops.append((ra, joined))
                op = FilterOp(joined, lambda r,cond=clause.on_cond: self._truthy(self._eval_expr(cond, r)))
            op = FilterOp(op, lambda row: all(self._truthy(self._eval_expr(p, dict(outer_row or {}, **row))) for p in residual))
            op = ProjectOp(op, lambda row: self._finish_select_pipeline(actual, [row], telemetry, outer_row)[1][0])
            if actual.limit is not None:
                op = LimitOp(op, actual.limit)
            try:
                rows = op.collect_all()
            finally:
                for src in sources:
                    src.close()
            for alias, joined in join_ops:
                telemetry["join_stats"].append({"strategy":"HASH", "execution":"VOLCANO", "right_alias":alias, "tuples_produced":joined.tuples_produced})
            cols = list(rows[0]) if rows else self._finish_select_pipeline(actual, [], telemetry, outer_row)[0]
            explain = ExplainNode("VolcanoPipeline", "page scan -> hash join/filter -> projection -> LIMIT", explain.cost_estimate, [explain])
        else:
            cols, rows, rbo_explain = super()._exec_select_single(actual, strategy, telemetry, outer_row, view_mode, "RBO")
            if meta is None:
                explain = rbo_explain
        if meta is not None:
            telemetry["cbo_meta"] = meta
        return cols, rows, explain


    def _finish_select_pipeline(self, stmt, ctx_rows, telemetry, outer_row):
        # The upstream MATERIALIZATION branch builds view contexts directly;
        # apply its outer WHERE before aggregation/order/limit.
        if (stmt.from_table and stmt.from_table.name in self.catalog.views
                and stmt.where is not None):
            cache, semi = {}, {}
            ctx_rows = [r for r in ctx_rows if self._truthy(self._eval_expr(
                stmt.where, dict(outer_row or {}, **r), sub_cache=cache, semi_cache=semi))]
        columns, rows = super()._finish_select_pipeline(stmt, ctx_rows, telemetry, outer_row)
        if rows:
            return columns, rows
        # Empty frameworks still expose native table headings for SELECT *.
        columns = []
        tables = ([stmt.from_table] if stmt.from_table else []) + [j.table for j in stmt.joins]
        for i, item in enumerate(stmt.items):
            if isinstance(item.expr, StarExpr):
                for ref in tables:
                    if item.expr.table is None or item.expr.table == (ref.alias or ref.name):
                        schema = self.catalog.tables.get(ref.name)
                        if schema:
                            columns.extend(c.name for c in schema.columns if c.name not in columns)
            else:
                columns.append(self._derive_col_name(item,i))
        return columns, rows
