"""RBO 规则优化器：谓词下推、投影下推、访问路径选择与可视化 Explain Tree 生成。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from geocoredb.query.parser import (
    BetweenExpr,
    CaseWhenExpr, WindowFuncExpr,
    BinaryOpExpr,
    ColumnRefExpr,
    ExistsExpr,
    Expr,
    FuncCallExpr,
    InListExpr,
    InSubqueryExpr,
    IsNullExpr,
    LiteralExpr,
    ScalarSubqueryExpr,
    SelectStmt,
    StarExpr,
    UnaryOpExpr,
)
from geocoredb.storage.catalog import SystemCatalog


@dataclass
class ExplainNode:
    """可视化执行计划树节点。"""

    operator: str
    details: str
    cost_estimate: float = 1.0
    children: List[ExplainNode] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "operator": self.operator,
            "details": self.details,
            "cost_estimate": round(self.cost_estimate, 2),
            "children": [c.to_dict() for c in self.children],
        }


def split_conjuncts(expr: Optional[Expr]) -> List[Expr]:
    """将 WHERE 表达式按顶层 AND 拆分为合取项列表，便于谓词下推。"""
    if expr is None:
        return []
    if isinstance(expr, BinaryOpExpr) and expr.op == "AND":
        return split_conjuncts(expr.left) + split_conjuncts(expr.right)
    return [expr]


def collect_referenced_tables(expr: Expr) -> Set[Optional[str]]:
    """收集表达式引用的表别名（None 表示未限定前缀的列）。"""
    if isinstance(expr, CaseWhenExpr):
        refs = set()
        for cond, val in expr.whens:
            refs |= collect_referenced_tables(cond) | collect_referenced_tables(val)
        if expr.else_expr is not None:
            refs |= collect_referenced_tables(expr.else_expr)
        return refs
    if isinstance(expr, WindowFuncExpr):
        refs = set()
        for child in expr.args + expr.partition_by + [ob.expr for ob in expr.order_by]:
            refs |= collect_referenced_tables(child)
        return refs
    if isinstance(expr, ColumnRefExpr):
        return {expr.table}
    if isinstance(expr, BinaryOpExpr):
        return collect_referenced_tables(expr.left) | collect_referenced_tables(expr.right)
    if isinstance(expr, UnaryOpExpr):
        return collect_referenced_tables(expr.operand)
    if isinstance(expr, FuncCallExpr):
        s: Set[Optional[str]] = set()
        for a in expr.args:
            s |= collect_referenced_tables(a)
        return s
    if isinstance(expr, InListExpr):
        s = collect_referenced_tables(expr.expr)
        for it in expr.items:
            s |= collect_referenced_tables(it)
        return s
    if isinstance(expr, InSubqueryExpr):
        return collect_referenced_tables(expr.expr)
    if isinstance(expr, BetweenExpr):
        return (
            collect_referenced_tables(expr.expr)
            | collect_referenced_tables(expr.low)
            | collect_referenced_tables(expr.high)
        )
    if isinstance(expr, IsNullExpr):
        return collect_referenced_tables(expr.expr)
    if isinstance(expr, (ExistsExpr, ScalarSubqueryExpr)):
        return {None, "__SUBQUERY__"}
    return set()


def _collect_projected_cols(stmt: SelectStmt) -> Dict[str, Set[str]]:
    """投影下推：收集各表别名实际需要读取的字段集合。"""
    cols_by_alias: Dict[str, Set[str]] = {}

    def walk(ex: Optional[Expr]) -> None:
        if ex is None:
            return
        if isinstance(ex, CaseWhenExpr):
            for cond, val in ex.whens:
                walk(cond)
                walk(val)
            walk(ex.else_expr)
        elif isinstance(ex, WindowFuncExpr):
            for child in ex.args + ex.partition_by + [ob.expr for ob in ex.order_by]:
                walk(child)
        elif isinstance(ex, ColumnRefExpr):
            key = ex.table or "__DEFAULT__"
            cols_by_alias.setdefault(key, set()).add(ex.column)
        elif isinstance(ex, StarExpr):
            key = ex.table or "__DEFAULT__"
            cols_by_alias.setdefault(key, set()).add("*")
        elif isinstance(ex, BinaryOpExpr):
            walk(ex.left)
            walk(ex.right)
        elif isinstance(ex, UnaryOpExpr):
            walk(ex.operand)
        elif isinstance(ex, FuncCallExpr):
            for a in ex.args:
                walk(a)
        elif isinstance(ex, InListExpr):
            walk(ex.expr)
        elif isinstance(ex, BetweenExpr):
            walk(ex.expr)
            walk(ex.low)
            walk(ex.high)
        elif isinstance(ex, IsNullExpr):
            walk(ex.expr)

    for it in stmt.items:
        walk(it.expr)
    walk(stmt.where)
    for j in stmt.joins:
        walk(j.on_cond)
    for g in stmt.group_by:
        walk(g)
    walk(stmt.having)
    for ob in stmt.order_by:
        walk(ob.expr)
    return cols_by_alias


@dataclass
class ScanPlan:
    table_name: str
    alias: str
    access_path: str  # RTreeSpatialScan, HashIndexLookup, BPlusTreeScan, FullTableScan
    index_name: Optional[str] = None
    pushed_predicates: List[Expr] = field(default_factory=list)
    projected_columns: List[str] = field(default_factory=list)


class RBOOptimizer:
    """基于规则的查询优化器（RBO）。"""

    def __init__(self, catalog: SystemCatalog):
        self.catalog = catalog

    def optimize(
        self,
        stmt: SelectStmt,
        join_override: str = "AUTO",
        view_mode: Optional[str] = None,
    ) -> Tuple[ExplainNode, Dict[str, ScanPlan], List[Expr], str]:
        """生成物理执行计划树、各表下推谓词/访问路径以及选定的连接策略。"""
        # 1. 解析 Hint 与连接策略
        effective_join = join_override.upper()
        if effective_join == "AUTO":
            for h in stmt.hints:
                if h == "USE_HASH":
                    effective_join = "HASH"
                elif h == "USE_MERGE":
                    effective_join = "MERGE"
                elif h == "USE_NL":
                    effective_join = "NL"

        # 2. 收集表别名
        table_refs = []
        if stmt.from_table:
            table_refs.append(stmt.from_table)
        for j in stmt.joins:
            table_refs.append(j.table)

        single_table_mode = len(table_refs) == 1
        conjuncts = split_conjuncts(stmt.where)
        pushed: Dict[str, List[Expr]] = {}
        residual_where: List[Expr] = []

        for c in conjuncts:
            refs = collect_referenced_tables(c)
            if "__SUBQUERY__" in refs:
                residual_where.append(c)
                continue
            clean_refs = {r for r in refs if r is not None}
            if single_table_mode and table_refs:
                alias_key = table_refs[0].alias or table_refs[0].name
                pushed.setdefault(alias_key, []).append(c)
            elif len(clean_refs) == 1 and None not in refs:
                target_alias = next(iter(clean_refs))
                pushed.setdefault(target_alias, []).append(c)
            else:
                residual_where.append(c)

        proj_map = _collect_projected_cols(stmt)

        # 3. 为每张表选择最优访问路径
        scan_plans: Dict[str, ScanPlan] = {}
        scan_nodes: List[ExplainNode] = []
        for tref in table_refs:
            alias = tref.alias or tref.name
            preds = pushed.get(alias, [])
            pcols = sorted(proj_map.get(alias, set()) | proj_map.get("__DEFAULT__", set()))
            access_path, idx_name = self._choose_access_path(tref.name, preds)
            sp = ScanPlan(
                table_name=tref.name,
                alias=alias,
                access_path=access_path,
                index_name=idx_name,
                pushed_predicates=preds,
                projected_columns=pcols,
            )
            scan_plans[alias] = sp

            cost = 2.0 if access_path != "FullTableScan" else 15.0
            detail_parts = [f"table={tref.name}"]
            if alias != tref.name:
                detail_parts.append(f"alias={alias}")
            if idx_name:
                detail_parts.append(f"index={idx_name}")
            if preds:
                detail_parts.append(f"pushed_filters={len(preds)}")
            if pcols and "*" not in pcols:
                detail_parts.append(f"proj=[{','.join(pcols[:5])}{'...' if len(pcols)>5 else ''}]")
            scan_nodes.append(ExplainNode(access_path, ", ".join(detail_parts), cost))

        # 4. 组装 Join -> Filter -> Aggregate -> Sort -> Project 树
        if not scan_nodes:
            root = ExplainNode("DualConstantScan", "无 FROM 表常量求值", 1.0)
        elif len(scan_nodes) == 1:
            root = scan_nodes[0]
        else:
            root = scan_nodes[0]
            j_label = {
                "HASH": "HashJoinOperator",
                "MERGE": "SortMergeJoinOperator",
                "NL": "NestedLoopJoinOperator",
                "AUTO": "HashJoinOperator (Auto)",
            }.get(effective_join, "HashJoinOperator")
            for idx, right_node in enumerate(scan_nodes[1:]):
                j_clause = stmt.joins[idx]
                root = ExplainNode(
                    j_label,
                    f"{j_clause.join_type} JOIN {j_clause.table.name}",
                    root.cost_estimate + right_node.cost_estimate + 5.0,
                    [root, right_node],
                )

        if residual_where:
            root = ExplainNode(
                "Filter",
                f"residual_predicates={len(residual_where)}",
                root.cost_estimate + 2.0,
                [root],
            )
        if stmt.group_by or any(
            isinstance(it.expr, FuncCallExpr)
            and it.expr.name in ("COUNT", "SUM", "AVG", "MIN", "MAX")
            for it in stmt.items
        ):
            root = ExplainNode(
                "HashAggregate",
                f"group_by={len(stmt.group_by)}",
                root.cost_estimate + 3.0,
                [root],
            )
        if stmt.order_by:
            root = ExplainNode(
                "Sort",
                f"order_cols={len(stmt.order_by)}",
                root.cost_estimate + 2.0,
                [root],
            )
        proj_label = "Project"
        if view_mode:
            proj_label = f"Project (ViewMode={view_mode})"
        root = ExplainNode(
            proj_label,
            f"columns={len(stmt.items)}",
            root.cost_estimate + 0.5,
            [root],
        )
        return root, scan_plans, residual_where, effective_join

    def _choose_access_path(self, table_name: str, preds: List[Expr]) -> Tuple[str, Optional[str]]:
        t_key = table_name.upper()
        table_indexes = [idx for idx in self.catalog.indexes.values() if idx.table_name == t_key]
        schema = self.catalog.tables.get(t_key)

        for p in preds:
            # 空间谓词 -> RTreeSpatialScan
            if isinstance(p, BinaryOpExpr) and isinstance(p.left, FuncCallExpr):
                fn = p.left.name.upper()
                if fn in (
                    "SDO_CONTAINS", "ST_CONTAINS",
                    "SDO_RELATE", "SDO_INTERSECTS", "ST_INTERSECTS",
                    "SDO_WITHIN_DISTANCE", "ST_DWITHIN",
                ):
                    for idx in table_indexes:
                        if idx.index_type == "RTREE":
                            return "RTreeSpatialScan", idx.name

            # 等值或范围谓词 -> Hash / B+Tree
            if isinstance(p, BinaryOpExpr) and isinstance(p.left, ColumnRefExpr) and isinstance(p.right, LiteralExpr):
                col = p.left.column.upper()
                if p.op == "=":
                    for idx in table_indexes:
                        if idx.index_type == "HASH" and col in idx.columns:
                            return "HashIndexLookup", idx.name
                    if schema and schema.primary_key == [col]:
                        return "HashIndexLookup", f"PK_{t_key}"
                    for idx in table_indexes:
                        if idx.index_type == "BTREE" and col in idx.columns:
                            return "BPlusTreeScan", idx.name
                elif p.op in (">", ">=", "<", "<="):
                    for idx in table_indexes:
                        if idx.index_type == "BTREE" and col in idx.columns:
                            return "BPlusTreeScan", idx.name

            if isinstance(p, BetweenExpr) and isinstance(p.expr, ColumnRefExpr):
                col = p.expr.column.upper()
                for idx in table_indexes:
                    if idx.index_type == "BTREE" and col in idx.columns:
                        return "BPlusTreeScan", idx.name

        return "FullTableScan", None
