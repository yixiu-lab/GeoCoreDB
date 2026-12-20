"""嵌套子查询执行器：非相关子查询自底向上物化求值 + 相关子查询 Semi-Join 去相关重写。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from geocoredb.query.parser import (
    BinaryOpExpr,
    ColumnRefExpr,
    ExistsExpr,
    Expr,
    InSubqueryExpr,
    ScalarSubqueryExpr,
    SelectItem,
    SelectStmt,
)


def try_extract_semijoin_correlation(
    subquery: SelectStmt, outer_aliases: set
) -> Optional[Tuple[str, Optional[str], str, Optional[str], str]]:
    """
    尝试识别相关 EXISTS / NOT EXISTS 子查询中的等值关联条件，
    例如: WHERE p.company_id = c.company_id -> 可重写为 Semi-Join / Anti-Join。
    返回 (sub_table, sub_alias, sub_col, outer_alias, outer_col) 或 None。
    """
    if subquery.from_table is None or subquery.joins or subquery.where is None:
        return None
    sub_alias = subquery.from_table.alias or subquery.from_table.name
    if isinstance(subquery.where, BinaryOpExpr) and subquery.where.op == "=":
        l, r = subquery.where.left, subquery.where.right
        if isinstance(l, ColumnRefExpr) and isinstance(r, ColumnRefExpr):
            if l.table == sub_alias and (r.table in outer_aliases):
                return (subquery.from_table.name, sub_alias, l.column, r.table, r.column)
            if r.table == sub_alias and (l.table in outer_aliases):
                return (subquery.from_table.name, sub_alias, r.column, l.table, l.column)
    return None


def eval_in_subquery(
    expr: InSubqueryExpr,
    left_val: Any,
    run_select_fn: Callable[[SelectStmt, Optional[Dict[str, Any]]], List[Dict[str, Any]]],
    outer_row: Optional[Dict[str, Any]] = None,
    cache: Optional[Dict[int, set]] = None,
) -> bool:
    """非相关 IN / NOT IN 子查询：自底向上物化为集合后匹配。"""
    key = id(expr)
    if cache is not None and key in cache:
        val_set = cache[key]
    else:
        sub_rows = run_select_fn(expr.subquery, outer_row)
        val_set = set()
        for row in sub_rows:
            if row:
                first_val = next(iter(row.values()))
                if first_val is not None:
                    val_set.add(first_val)
        if cache is not None:
            cache[key] = val_set

    if left_val is None:
        return False
    in_set = left_val in val_set
    return (not in_set) if expr.negated else in_set


def eval_scalar_subquery(
    expr: ScalarSubqueryExpr,
    run_select_fn: Callable[[SelectStmt, Optional[Dict[str, Any]]], List[Dict[str, Any]]],
    outer_row: Optional[Dict[str, Any]] = None,
    cache: Optional[Dict[int, Any]] = None,
) -> Any:
    """标量子查询（如 > (SELECT AVG(amount) FROM ...)）自底向上求值。"""
    key = id(expr)
    if cache is not None and key in cache:
        return cache[key]
    sub_rows = run_select_fn(expr.subquery, outer_row)
    val = None
    if sub_rows and sub_rows[0]:
        val = next(iter(sub_rows[0].values()))
    if cache is not None:
        cache[key] = val
    return val


def eval_exists_subquery(
    expr: ExistsExpr,
    outer_row: Dict[str, Any],
    run_select_fn: Callable[[SelectStmt, Optional[Dict[str, Any]]], List[Dict[str, Any]]],
    semijoin_cache: Optional[Dict[int, Tuple[str, set]]] = None,
    outer_aliases: Optional[set] = None,
) -> bool:
    """
    相关子查询 EXISTS / NOT EXISTS：
    若满足等值关联条件，自动采用 Semi-Join / Anti-Join 去相关集合查表；
    否则回退到元组迭代求值。
    """
    if semijoin_cache is not None and outer_aliases:
        key = id(expr)
        if key not in semijoin_cache:
            corr = try_extract_semijoin_correlation(expr.subquery, outer_aliases)
            if corr is not None:
                sub_table, sub_alias, sub_col, outer_alias, outer_col = corr
                # 物化子表全部连接键（Semi-Join 去相关）
                bare_sub = SelectStmt(
                    items=[SelectItem(ColumnRefExpr(sub_alias, sub_col))],
                    from_table=expr.subquery.from_table,
                )
                sub_rows = run_select_fn(bare_sub, None)
                key_set = set()
                for sr in sub_rows:
                    v = sr.get(f"{sub_alias}.{sub_col}")
                    if v is None:
                        v = sr.get(sub_col)
                    if v is not None:
                        key_set.add(v)
                outer_key_name = f"{outer_alias}.{outer_col}" if outer_alias else outer_col
                semijoin_cache[key] = (outer_key_name, key_set)
            else:
                semijoin_cache[key] = ("", set())

        outer_key_name, key_set = semijoin_cache[key]
        if outer_key_name:
            ov = outer_row.get(outer_key_name)
            if ov is None and "." in outer_key_name:
                ov = outer_row.get(outer_key_name.split(".", 1)[1])
            found = ov in key_set
            return (not found) if expr.negated else found

    # 元组迭代求值
    sub_rows = run_select_fn(expr.subquery, outer_row)
    found = len(sub_rows) > 0
    return (not found) if expr.negated else found
