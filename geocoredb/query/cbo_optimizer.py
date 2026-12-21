"""CBO 基于代价的查询优化器：表统计信息、等宽直方图、选择率估算与动态规划多表连接重排。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.query.optimizer import ExplainNode, RBOOptimizer, ScanPlan, split_conjuncts, collect_referenced_tables
from geocoredb.query.parser import (
    BetweenExpr,
    BinaryOpExpr,
    ColumnRefExpr,
    Expr,
    LiteralExpr,
    SelectStmt,
    StarExpr,
    ExistsExpr, InSubqueryExpr, ScalarSubqueryExpr,
)
from geocoredb.storage.catalog import SystemCatalog


@dataclass
class ColumnStats:
    """单列统计信息与等宽直方图。"""

    ndv: int  # 不同值个数 (Number of Distinct Values)
    null_frac: float
    min_val: Any = None
    max_val: Any = None
    histogram: List[Tuple[float, float, int]] = field(default_factory=list)  # (lo, hi, count)


@dataclass
class TableStats:
    """单表统计信息。"""

    table_name: str
    row_count: int
    page_count: int
    columns: Dict[str, ColumnStats] = field(default_factory=dict)


class CBOOptimizer:
    """基于代价的查询优化器（Cost-Based Optimizer），支持与 RBO 同台对比。"""

    def __init__(self, catalog: SystemCatalog, hist_buckets: int = 8):
        self.catalog = catalog
        self.hist_buckets = hist_buckets
        self.rbo = RBOOptimizer(catalog)
        self.stats_cache: Dict[str, TableStats] = {}

    def analyze_table(self, table_name: str) -> TableStats:
        """采集单表行数、页数、各列 NDV 与数值等宽直方图。"""
        t_key = table_name.upper()
        schema = self.catalog.tables[t_key]
        rows = [r for _, r in self.catalog.scan_table_with_rids(t_key)]
        n = len(rows)
        col_stats: Dict[str, ColumnStats] = {}

        for col in schema.columns:
            cname = col.name.upper()
            vals = [r.get(cname) for r in rows]
            non_null = [v for v in vals if v is not None]
            null_frac = (n - len(non_null)) / n if n > 0 else 0.0
            try:
                ndv = len(set(non_null))
            except TypeError:
                ndv = len({str(v) for v in non_null})

            min_v = None
            max_v = None
            hist: List[Tuple[float, float, int]] = []
            nums = [float(v) for v in non_null if isinstance(v, (int, float))]
            if nums:
                min_v = min(nums)
                max_v = max(nums)
                if max_v > min_v:
                    step = (max_v - min_v) / self.hist_buckets
                    counts = [0] * self.hist_buckets
                    for x in nums:
                        idx = min(self.hist_buckets - 1, int((x - min_v) / step))
                        counts[idx] += 1
                    for i in range(self.hist_buckets):
                        hist.append((min_v + i * step, min_v + (i + 1) * step, counts[i]))
                else:
                    hist.append((min_v, max_v, len(nums)))
            col_stats[cname] = ColumnStats(
                ndv=max(1, ndv),
                null_frac=round(null_frac, 4),
                min_val=min_v,
                max_val=max_v,
                histogram=hist,
            )

        ts = TableStats(
            table_name=t_key,
            row_count=n,
            page_count=max(1, len(schema.page_ids)),
            columns=col_stats,
        )
        self.stats_cache[t_key] = ts
        return ts

    def analyze_all(self) -> Dict[str, TableStats]:
        """采集系统目录中全部表的统计信息。"""
        for t_name in self.catalog.tables:
            self.analyze_table(t_name)
        return self.stats_cache

    def estimate_selectivity(self, table_name: str, predicates: List[Expr]) -> float:
        """基于 NDV 与等宽直方图估算合取谓词的联合选择率。"""
        if not predicates:
            return 1.0
        t_key = table_name.upper()
        ts = self.stats_cache.get(t_key) or self.analyze_table(t_key)
        sel = 1.0
        for p in predicates:
            sel *= self._single_pred_sel(ts, p)
        return max(0.01, min(1.0, sel))

    def _single_pred_sel(self, ts: TableStats, p: Expr) -> float:
        if isinstance(p, BinaryOpExpr) and isinstance(p.left, ColumnRefExpr) and isinstance(p.right, LiteralExpr):
            col = p.left.column.upper()
            cs = ts.columns.get(col)
            if cs is None:
                return 0.3
            if p.op == "=":
                return 1.0 / max(1, cs.ndv)
            if p.op in (">", ">=", "<", "<=") and isinstance(p.right.value, (int, float)) and cs.histogram:
                val = float(p.right.value)
                total = max(1, sum(b[2] for b in cs.histogram))
                matched = 0.0
                for lo, hi, cnt in cs.histogram:
                    if p.op in (">", ">="):
                        if lo >= val:
                            matched += cnt
                        elif hi > val and hi > lo:
                            matched += cnt * ((hi - val) / (hi - lo))
                    else:
                        if hi <= val:
                            matched += cnt
                        elif lo < val and hi > lo:
                            matched += cnt * ((val - lo) / (hi - lo))
                return max(0.02, min(1.0, matched / total))
            return 0.33
        if isinstance(p, BetweenExpr) and isinstance(p.expr, ColumnRefExpr):
            return 0.25
        return 0.5

    def estimate_join_cost(
        self, left_rows: float, right_rows: float, strategy: str
    ) -> Tuple[float, str]:
        """估算 Hash / Sort-Merge / Nested-Loop 三种连接算子的 CPU + I/O 代价。"""
        n = max(1.0, left_rows)
        m = max(1.0, right_rows)
        cost_hash = 1.2 * (n + m)
        cost_merge = 1.5 * (n * math.log2(n + 1) + m * math.log2(m + 1))
        cost_nl = 0.8 * n * math.log2(m + 1) if m > 10 else 0.6 * n * m

        if strategy == "HASH":
            return cost_hash, "HASH"
        if strategy == "MERGE":
            return cost_merge, "MERGE"
        if strategy == "NL":
            return cost_nl, "NL"

        # AUTO: 选择代价最低的连接算子
        best = min(
            [(cost_hash, "HASH"), (cost_merge, "MERGE"), (cost_nl, "NL")],
            key=lambda x: x[0],
        )
        return best

    def optimize(
        self,
        stmt: SelectStmt,
        join_override: str = "AUTO",
        view_mode: Optional[str] = None,
    ) -> Tuple[ExplainNode, Dict[str, ScanPlan], List[Expr], str, Dict[str, Any]]:
        """执行 CBO 代价优化，返回带真实行数/代价估算的 Explain 树及最优连接策略。"""
        self.stats_cache.clear()  # statistics must reflect writes since the previous statement
        _, scan_plans, residual_where, rbo_join = self.rbo.optimize(
            stmt, join_override=join_override, view_mode=view_mode
        )

        # 收集每个扫描节点的基数与扫描代价
        scan_entries: List[Tuple[str, float, ExplainNode]] = []
        for alias, sp in scan_plans.items():
            ts = self.stats_cache.get(sp.table_name) or self.analyze_table(sp.table_name)
            sel = self.estimate_selectivity(sp.table_name, sp.pushed_predicates)
            est_rows = max(1.0, ts.row_count * sel)
            if sp.access_path == "FullTableScan":
                scan_cost = ts.page_count * 1.0 + ts.row_count * 0.1
            elif sp.access_path == "HashIndexLookup":
                scan_cost = 1.2 + est_rows * 0.05
            elif sp.access_path == "RTreeSpatialScan":
                scan_cost = math.log2(ts.row_count + 2) * 1.5 + est_rows * 0.15
            else:  # BPlusTreeScan
                scan_cost = math.log2(ts.row_count + 2) + est_rows * 0.08

            node = ExplainNode(
                f"CBO::{sp.access_path}",
                f"table={sp.table_name} (alias={alias}), est_rows={est_rows:.1f}/{ts.row_count}, sel={sel:.2f}",
                round(scan_cost, 2),
            )
            scan_entries.append((alias, est_rows, node))

        chosen_join = join_override.upper() if join_override.upper() != "AUTO" else rbo_join
        join_order: List[str] = []

        if not scan_entries:
            root = ExplainNode("CBO::DualScan", "常量求值", 0.5)
            total_est_rows = 1.0
        elif len(scan_entries) == 1:
            _, total_est_rows, root = scan_entries[0]
            join_order = [scan_entries[0][0]]
        else:
            # Enumerate left-deep join orders; preserve semantics when reordering is unsafe.
            order, reorder_reason = self.choose_join_order(stmt, scan_entries, scan_plans, chosen_join)
            by_alias = {entry[0]: entry for entry in scan_entries}
            ordered = [by_alias[a] for a in order]
            join_order = [x[0] for x in ordered]
            cur_rows = ordered[0][1]
            root = ordered[0][2]
            if chosen_join == "AUTO":
                # One strategy is executed for this statement; compare total costs.
                chosen_join = min(("HASH", "MERGE", "NL"), key=lambda st: sum(
                    self.estimate_join_cost(ordered[i-1][1], ordered[i][1], st)[0]
                    for i in range(1, len(ordered))))
            best_strat_overall = chosen_join

            joined_aliases = [ordered[0][0]]
            for alias, r_rows, r_node in ordered[1:]:
                j_cost, best_strat = self.estimate_join_cost(cur_rows, r_rows, chosen_join)
                best_strat_overall = best_strat
                out_rows, _ = self.join_cardinality(joined_aliases, alias, cur_rows, r_rows, stmt, scan_plans)
                joined_aliases.append(alias)
                root = ExplainNode(
                    f"CBO::{best_strat}Join",
                    f"join_alias={alias}, in=({cur_rows:.1f}x{r_rows:.1f}), est_out={out_rows:.1f}",
                    round(root.cost_estimate + r_node.cost_estimate + j_cost, 2),
                    [root, r_node],
                )
                cur_rows = out_rows
            total_est_rows = cur_rows
            chosen_join = best_strat_overall

        if residual_where:
            root = ExplainNode(
                "CBO::Filter",
                f"residual_preds={len(residual_where)}",
                round(root.cost_estimate + total_est_rows * 0.05, 2),
                [root],
            )
        if stmt.group_by:
            root = ExplainNode(
                "CBO::HashAggregate",
                f"group_keys={len(stmt.group_by)}",
                round(root.cost_estimate + total_est_rows * 0.2, 2),
                [root],
            )
        if stmt.order_by:
            root = ExplainNode(
                "CBO::Sort",
                f"order_keys={len(stmt.order_by)}",
                round(root.cost_estimate + total_est_rows * math.log2(total_est_rows + 2) * 0.05, 2),
                [root],
            )
        root = ExplainNode(
            f"CBO::Project{f' ({view_mode})' if view_mode else ''}",
            f"cols={len(stmt.items)}, est_rows={total_est_rows:.1f}",
            round(root.cost_estimate + 0.5, 2),
            [root],
        )

        cbo_meta = {
            "optimizer": "CBO",
            "estimated_total_cost": root.cost_estimate,
            "estimated_rows": round(total_est_rows, 1),
            "recommended_join_order": join_order,
            "selected_join_strategy": chosen_join,
            "reorder_reason": reorder_reason if len(scan_entries) > 1 else "single table",
            "search": "left-deep subset DP (<=10 tables), greedy thereafter",
        }
        return root, scan_plans, residual_where, chosen_join, cbo_meta


    def can_reorder(self, stmt):
        """Outer joins, unqualified columns and subqueries retain SQL order."""
        if any(j.join_type != "INNER" for j in stmt.joins):
            return False
        def safe(obj):
            if isinstance(obj, (ExistsExpr, InSubqueryExpr, ScalarSubqueryExpr)):
                return False
            if isinstance(obj, StarExpr):
                return False
            if isinstance(obj, ColumnRefExpr):
                return obj.table is not None
            if isinstance(obj, (list, tuple)):
                return all(safe(x) for x in obj)
            if is_dataclass(obj):
                return all(safe(getattr(obj, f.name)) for f in fields(obj))
            return True
        # ORDER BY output aliases are evaluated after joining and do not affect safety.
        output_names = {it.alias or (it.expr.column if isinstance(it.expr, ColumnRefExpr) else "") for it in stmt.items}
        order_safe = all(safe(ob.expr) or (isinstance(ob.expr, ColumnRefExpr) and ob.expr.table is None and ob.expr.column in output_names) for ob in stmt.order_by)
        return order_safe and safe(stmt.items) and safe(stmt.where) and safe(stmt.joins) and safe(stmt.group_by) and safe(stmt.having)

    def join_cardinality(self, left_aliases, right_alias, left_rows, right_rows, stmt, plans):
        selectivity = 1.0
        connected = False
        for j in stmt.joins:
            for pred in split_conjuncts(j.on_cond):
                refs = collect_referenced_tables(pred)
                if right_alias in refs and refs <= set(left_aliases) | {right_alias} and refs & set(left_aliases):
                    connected = True
                    if (isinstance(pred, BinaryOpExpr) and pred.op == "="
                            and isinstance(pred.left, ColumnRefExpr) and isinstance(pred.right, ColumnRefExpr)):
                        ndvs = []
                        for ref in (pred.left, pred.right):
                            stats = self.stats_cache[plans[ref.table].table_name]
                            cs = stats.columns.get(ref.column)
                            ndvs.append(cs.ndv if cs else 10)
                        selectivity *= 1 / max(ndvs)
                    else:
                        selectivity *= 0.3
        return max(1.0, left_rows * right_rows * selectivity), connected

    def choose_join_order(self, stmt, entries, plans, strategy):
        original = [x[0] for x in entries]
        if not self.can_reorder(stmt):
            return original, "preserved: outer join, star, unqualified column or subquery"
        n = len(entries)
        # dp[subset] = (cost, estimated rows, alias order)
        dp = {1 << i: (e[2].cost_estimate, e[1], [e[0]]) for i, e in enumerate(entries)}
        if n > 10:
            order = [min(entries, key=lambda e: e[1])[0]]
            remaining = set(original) - set(order)
            rows = next(e[1] for e in entries if e[0] == order[0])
            while remaining:
                choices = []
                for alias, nr, node in entries:
                    if alias not in remaining:
                        continue
                    out, linked = self.join_cardinality(order, alias, rows, nr, stmt, plans)
                    cost, _ = self.estimate_join_cost(rows, nr, strategy)
                    choices.append((not linked, cost + out, alias, out))
                _, _, alias, rows = min(choices)
                order.append(alias)
                remaining.remove(alias)
            return order, "greedy cost search"
        for size in range(1, n):
            for mask, (cost, rows, order) in list(dp.items()):
                if mask.bit_count() != size:
                    continue
                for i, (alias, nr, node) in enumerate(entries):
                    if mask & (1 << i):
                        continue
                    out, linked = self.join_cardinality(order, alias, rows, nr, stmt, plans)
                    step, _ = self.estimate_join_cost(rows, nr, strategy)
                    candidate = (cost + node.cost_estimate + step + out, out, order + [alias])
                    target = mask | (1 << i)
                    if target not in dp or candidate[0] < dp[target][0]:
                        dp[target] = candidate
        return dp[(1 << n) - 1][2], "minimum estimated cost over left-deep orders"
