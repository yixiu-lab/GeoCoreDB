"""双模式视图引擎：模式1 视图消解法 (AST 合并重写) vs 模式2 临时数据表法 (物化再过滤)。"""

from __future__ import annotations

import copy
from typing import Dict, Optional

from geocoredb.query.parser import (
    BetweenExpr,
    CaseWhenExpr, WindowFuncExpr,
    BinaryOpExpr,
    ColumnRefExpr,
    Expr,
    FuncCallExpr,
    InListExpr,
    IsNullExpr,
    OrderByItem,
    SelectItem,
    SelectStmt,
    StarExpr,
    UnaryOpExpr,
    parse_sql,
)
from geocoredb.storage.catalog import SystemCatalog


class ReadOnlyViewError(PermissionError):
    """尝试对只读视图执行 INSERT/UPDATE/DELETE 时抛出的异常。"""


def _build_view_column_map(view_stmt: SelectStmt) -> Dict[str, Expr]:
    """建立视图输出列名到其底层 AST 表达式的映射表。"""
    col_map: Dict[str, Expr] = {}
    for item in view_stmt.items:
        if item.alias:
            col_map[item.alias.upper()] = item.expr
        elif isinstance(item.expr, ColumnRefExpr):
            col_map[item.expr.column.upper()] = item.expr
    return col_map


def _rewrite_expr(expr: Optional[Expr], col_map: Dict[str, Expr], view_alias: Optional[str]) -> Optional[Expr]:
    if expr is None:
        return None
    if isinstance(expr, ColumnRefExpr):
        if expr.table is None or (view_alias and expr.table == view_alias):
            mapped = col_map.get(expr.column.upper())
            if mapped is not None:
                return copy.deepcopy(mapped)
        return expr
    if isinstance(expr, CaseWhenExpr):
        return CaseWhenExpr([(_rewrite_expr(c, col_map, view_alias), _rewrite_expr(v, col_map, view_alias))
                             for c,v in expr.whens], _rewrite_expr(expr.else_expr, col_map, view_alias))
    if isinstance(expr, WindowFuncExpr):
        return WindowFuncExpr(expr.func_name,
            [_rewrite_expr(a, col_map, view_alias) for a in expr.args],
            [_rewrite_expr(a, col_map, view_alias) for a in expr.partition_by],
            [OrderByItem(_rewrite_expr(ob.expr, col_map, view_alias), ob.desc) for ob in expr.order_by])
    if isinstance(expr, BinaryOpExpr):
        return BinaryOpExpr(
            expr.op,
            _rewrite_expr(expr.left, col_map, view_alias),  # type: ignore[arg-type]
            _rewrite_expr(expr.right, col_map, view_alias),  # type: ignore[arg-type]
        )
    if isinstance(expr, UnaryOpExpr):
        return UnaryOpExpr(expr.op, _rewrite_expr(expr.operand, col_map, view_alias))  # type: ignore[arg-type]
    if isinstance(expr, FuncCallExpr):
        return FuncCallExpr(
            expr.name,
            [_rewrite_expr(a, col_map, view_alias) for a in expr.args],  # type: ignore[misc]
            expr.schema_prefix,
        )
    if isinstance(expr, InListExpr):
        return InListExpr(
            _rewrite_expr(expr.expr, col_map, view_alias),  # type: ignore[arg-type]
            [_rewrite_expr(i, col_map, view_alias) for i in expr.items],  # type: ignore[misc]
            expr.negated,
        )
    if isinstance(expr, BetweenExpr):
        return BetweenExpr(
            _rewrite_expr(expr.expr, col_map, view_alias),  # type: ignore[arg-type]
            _rewrite_expr(expr.low, col_map, view_alias),  # type: ignore[arg-type]
            _rewrite_expr(expr.high, col_map, view_alias),  # type: ignore[arg-type]
            expr.negated,
        )
    if isinstance(expr, IsNullExpr):
        return IsNullExpr(
            _rewrite_expr(expr.expr, col_map, view_alias),  # type: ignore[arg-type]
            expr.negated,
        )
    return expr


def resolve_view_ast(outer_stmt: SelectStmt, catalog: SystemCatalog) -> Optional[SelectStmt]:
    """
    模式 1（视图消解法 RESOLUTION）：
    将视图定义 SQL 的 AST 与外层查询 AST 合并重写，直接下推至基表执行。
    若外层查询不引用视图则返回 None。
    """
    if outer_stmt.from_table is None:
        return None
    v_name = outer_stmt.from_table.name.upper()
    if v_name not in catalog.views:
        return None

    view_def = catalog.views[v_name]
    view_stmt: SelectStmt = parse_sql(view_def.sql_text)
    col_map = _build_view_column_map(view_stmt)
    view_alias = outer_stmt.from_table.alias or v_name

    # 重写外层 SELECT 列表
    new_items = []
    for it in outer_stmt.items:
        if isinstance(it.expr, StarExpr):
            for v_it in view_stmt.items:
                new_items.append(copy.deepcopy(v_it))
        else:
            rewritten = _rewrite_expr(it.expr, col_map, view_alias)
            alias = it.alias
            if alias is None and isinstance(it.expr, ColumnRefExpr):
                alias = it.expr.column
            new_items.append(SelectItem(rewritten, alias))  # type: ignore[arg-type]

    # 合并 WHERE 条件
    rewritten_outer_where = _rewrite_expr(outer_stmt.where, col_map, view_alias)
    if view_stmt.where is not None and rewritten_outer_where is not None:
        merged_where: Optional[Expr] = BinaryOpExpr("AND", copy.deepcopy(view_stmt.where), rewritten_outer_where)
    else:
        merged_where = rewritten_outer_where or copy.deepcopy(view_stmt.where)

    new_group_by = [_rewrite_expr(g, col_map, view_alias) for g in outer_stmt.group_by]
    new_having = _rewrite_expr(outer_stmt.having, col_map, view_alias)
    new_order = [
        OrderByItem(_rewrite_expr(ob.expr, col_map, view_alias), ob.desc)  # type: ignore[arg-type]
        for ob in outer_stmt.order_by
    ]

    return SelectStmt(
        items=new_items,
        from_table=copy.deepcopy(view_stmt.from_table),
        joins=copy.deepcopy(view_stmt.joins) + copy.deepcopy(outer_stmt.joins),
        where=merged_where,
        group_by=new_group_by,  # type: ignore[arg-type]
        having=new_having,
        order_by=new_order,
        limit=outer_stmt.limit,
        distinct=outer_stmt.distinct,
        hints=list(outer_stmt.hints),
        union_next=outer_stmt.union_next,
    )
