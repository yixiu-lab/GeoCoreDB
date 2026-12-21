"""SQL 词法与递归下降语法解析器（支持 Hints、JOIN、子查询、UNION ALL、SDO_/ST_ 空间函数与 DML）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


class SQLSyntaxError(SyntaxError):
    """SQL 词法或语法解析错误。"""


# --- AST 节点定义 ---
@dataclass
class Expr:
    pass


@dataclass
class LiteralExpr(Expr):
    value: Any


@dataclass
class ColumnRefExpr(Expr):
    table: Optional[str]
    column: str


@dataclass
class StarExpr(Expr):
    table: Optional[str] = None


@dataclass
class FuncCallExpr(Expr):
    name: str
    args: List[Expr]
    schema_prefix: Optional[str] = None


@dataclass
class BinaryOpExpr(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class UnaryOpExpr(Expr):
    op: str
    operand: Expr


@dataclass
class InListExpr(Expr):
    expr: Expr
    items: List[Expr]
    negated: bool = False


@dataclass
class InSubqueryExpr(Expr):
    expr: Expr
    subquery: SelectStmt
    negated: bool = False


@dataclass
class ExistsExpr(Expr):
    subquery: SelectStmt
    negated: bool = False


@dataclass
class ScalarSubqueryExpr(Expr):
    subquery: SelectStmt


@dataclass
class BetweenExpr(Expr):
    expr: Expr
    low: Expr
    high: Expr
    negated: bool = False


@dataclass
class IsNullExpr(Expr):
    expr: Expr
    negated: bool = False


@dataclass
class CaseWhenExpr(Expr):
    whens: List[Tuple[Expr, Expr]]
    else_expr: Optional[Expr] = None


@dataclass
class WindowFuncExpr(Expr):
    func_name: str  # ROW_NUMBER, RANK, DENSE_RANK
    args: List[Expr]
    partition_by: List[Expr] = field(default_factory=list)
    order_by: List[OrderByItem] = field(default_factory=list)


@dataclass
class SelectItem:
    expr: Expr
    alias: Optional[str] = None


@dataclass
class TableRef:
    name: str
    alias: Optional[str] = None


@dataclass
class JoinClause:
    join_type: str  # INNER, LEFT
    table: TableRef
    on_cond: Expr


@dataclass
class OrderByItem:
    expr: Expr
    desc: bool = False


@dataclass
class SelectStmt:
    items: List[SelectItem]
    from_table: Optional[TableRef]
    joins: List[JoinClause] = field(default_factory=list)
    where: Optional[Expr] = None
    group_by: List[Expr] = field(default_factory=list)
    having: Optional[Expr] = None
    order_by: List[OrderByItem] = field(default_factory=list)
    limit: Optional[int] = None
    distinct: bool = False
    hints: List[str] = field(default_factory=list)
    union_next: Optional[Tuple[bool, SelectStmt]] = None  # (is_all, next_select)


@dataclass
class InsertStmt:
    table: str
    columns: Optional[List[str]]
    values: List[Expr]


@dataclass
class UpdateStmt:
    table: str
    assignments: List[Tuple[str, Expr]]
    where: Optional[Expr] = None


@dataclass
class DeleteStmt:
    table: str
    where: Optional[Expr] = None


# --- 词法分析器 ---
TOKEN_SPEC = [
    ("HINT", r"/\*\+.*?\*/"),
    ("COMMENT_ML", r"/\*[\s\S]*?\*/"),
    ("COMMENT_SL", r"--[^\n]*"),
    ("WS", r"\s+"),
    ("NUMBER", r"\d+(?:\.\d+)?"),
    ("STRING", r"'(?:''|[^'])*'"),
    ("OP", r"<=|>=|<>|!=|\|\||[=<>+\-*/(),.;]"),
    ("IDENT", r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_$\u4e00-\u9fff]*"),
]
TOKEN_REGEX = re.compile("|".join(f"(?P<{n}>{p})" for n, p in TOKEN_SPEC))

KEYWORDS = {
    "SELECT", "DISTINCT", "FROM", "WHERE", "JOIN", "INNER", "LEFT", "ON",
    "AND", "OR", "NOT", "IN", "EXISTS", "BETWEEN", "LIKE", "IS", "NULL",
    "GROUP", "BY", "HAVING", "ORDER", "ASC", "DESC", "LIMIT", "AS",
    "UNION", "ALL", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE",
    "DATE", "TRUE", "FALSE", "CASE", "WHEN", "THEN", "ELSE", "END",
    "OVER", "PARTITION",
}


@dataclass
class Token:
    kind: str
    value: str
    pos: int


def tokenize(sql: str) -> Tuple[List[Token], List[str]]:
    tokens: List[Token] = []
    hints: List[str] = []
    pos = 0
    while pos < len(sql):
        m = TOKEN_REGEX.match(sql, pos)
        if not m:
            raise SQLSyntaxError(f"词法错误，位置 {pos}: {sql[pos:pos+20]!r}")
        kind = m.lastgroup
        val = m.group()
        pos = m.end()
        if kind in ("WS", "COMMENT_SL", "COMMENT_ML"):
            continue
        if kind == "HINT":
            inner = val[3:-2].strip().upper()
            hints.extend(inner.split())
            continue
        if kind == "IDENT":
            upper = val.upper()
            if upper in KEYWORDS:
                tokens.append(Token("KW", upper, m.start()))
            else:
                tokens.append(Token("IDENT", val, m.start()))
        else:
            tokens.append(Token(kind or "OP", val, m.start()))
    tokens.append(Token("EOF", "", pos))
    return tokens, hints


class _Parser:
    def __init__(self, tokens: List[Token], hints: List[str]):
        self.tokens = tokens
        self.hints = hints
        self.idx = 0

    def peek(self, offset: int = 0) -> Token:
        i = self.idx + offset
        if i >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[i]

    def advance(self) -> Token:
        tok = self.peek()
        self.idx += 1
        return tok

    def match_kw(self, kw: str) -> bool:
        t = self.peek()
        if t.kind == "KW" and t.value == kw:
            self.advance()
            return True
        return False

    def match_op(self, op: str) -> bool:
        t = self.peek()
        if t.kind == "OP" and t.value == op:
            self.advance()
            return True
        return False

    def expect_kw(self, kw: str) -> Token:
        t = self.peek()
        if t.kind == "KW" and t.value == kw:
            return self.advance()
        raise SQLSyntaxError(f"期望关键字 {kw}，实际得到 {t.value!r} (pos={t.pos})")

    def expect_op(self, op: str) -> Token:
        t = self.peek()
        if t.kind == "OP" and t.value == op:
            return self.advance()
        raise SQLSyntaxError(f"期望符号 {op!r}，实际得到 {t.value!r} (pos={t.pos})")

    def expect_ident(self) -> str:
        t = self.peek()
        if t.kind in ("IDENT", "KW"):
            self.advance()
            return t.value
        raise SQLSyntaxError(f"期望标识符，实际得到 {t.value!r} (pos={t.pos})")

    def parse(self) -> Any:
        while self.match_op(";"):
            pass
        t = self.peek()
        if t.kind == "KW" and t.value == "SELECT":
            stmt = self.parse_select()
            stmt.hints = self.hints
        elif t.kind == "KW" and t.value == "INSERT":
            stmt = self.parse_insert()
        elif t.kind == "KW" and t.value == "UPDATE":
            stmt = self.parse_update()
        elif t.kind == "KW" and t.value == "DELETE":
            stmt = self.parse_delete()
        else:
            raise SQLSyntaxError(f"不支持的 SQL 语句起始词: {t.value!r}")
        while self.match_op(";"):
            pass
        if self.peek().kind != "EOF":
            raise SQLSyntaxError(f"语句末尾存在多余符号: {self.peek().value!r}")
        return stmt

    def parse_select(self) -> SelectStmt:
        self.expect_kw("SELECT")
        distinct = self.match_kw("DISTINCT")
        items = self._parse_select_list()

        from_table: Optional[TableRef] = None
        joins: List[JoinClause] = []
        if self.match_kw("FROM"):
            from_table = self._parse_table_ref()
            while True:
                jtype = None
                if self.match_kw("JOIN"):
                    jtype = "INNER"
                elif self.match_kw("INNER"):
                    self.expect_kw("JOIN")
                    jtype = "INNER"
                elif self.match_kw("LEFT"):
                    self.match_kw("OUTER")
                    self.expect_kw("JOIN")
                    jtype = "LEFT"
                if jtype is None:
                    break
                jt = self._parse_table_ref()
                self.expect_kw("ON")
                on_cond = self.parse_expr()
                joins.append(JoinClause(jtype, jt, on_cond))

        where = self.parse_expr() if self.match_kw("WHERE") else None

        group_by: List[Expr] = []
        if self.match_kw("GROUP"):
            self.expect_kw("BY")
            group_by.append(self.parse_expr())
            while self.match_op(","):
                group_by.append(self.parse_expr())

        having = self.parse_expr() if self.match_kw("HAVING") else None

        order_by: List[OrderByItem] = []
        if self.match_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                ex = self.parse_expr()
                desc = False
                if self.match_kw("DESC"):
                    desc = True
                elif self.match_kw("ASC"):
                    desc = False
                order_by.append(OrderByItem(ex, desc))
                if not self.match_op(","):
                    break

        limit: Optional[int] = None
        if self.match_kw("LIMIT"):
            tok = self.advance()
            if tok.kind != "NUMBER":
                raise SQLSyntaxError("LIMIT 后必须跟整数")
            limit = int(float(tok.value))

        union_next = None
        if self.match_kw("UNION"):
            is_all = self.match_kw("ALL")
            next_sel = self.parse_select()
            union_next = (is_all, next_sel)

        return SelectStmt(
            items=items,
            from_table=from_table,
            joins=joins,
            where=where,
            group_by=group_by,
            having=having,
            order_by=order_by,
            limit=limit,
            distinct=distinct,
            union_next=union_next,
        )

    def _parse_select_list(self) -> List[SelectItem]:
        items: List[SelectItem] = []
        while True:
            if self.match_op("*"):
                items.append(SelectItem(StarExpr(None)))
            else:
                ex = self.parse_expr()
                alias = None
                if self.match_kw("AS"):
                    alias = self.expect_ident()
                elif self.peek().kind == "IDENT":
                    alias = self.advance().value
                items.append(SelectItem(ex, alias))
            if not self.match_op(","):
                break
        return items

    def _parse_table_ref(self) -> TableRef:
        name = self.expect_ident()
        alias = None
        if self.match_kw("AS"):
            alias = self.expect_ident()
        elif self.peek().kind == "IDENT":
            alias = self.advance().value
        return TableRef(name=name.upper(), alias=alias.upper() if alias else None)

    def parse_insert(self) -> InsertStmt:
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        table = self.expect_ident().upper()
        cols: Optional[List[str]] = None
        if self.match_op("("):
            cols = [self.expect_ident().upper()]
            while self.match_op(","):
                cols.append(self.expect_ident().upper())
            self.expect_op(")")
        self.expect_kw("VALUES")
        self.expect_op("(")
        vals = [self.parse_expr()]
        while self.match_op(","):
            vals.append(self.parse_expr())
        self.expect_op(")")
        return InsertStmt(table=table, columns=cols, values=vals)

    def parse_update(self) -> UpdateStmt:
        self.expect_kw("UPDATE")
        table = self.expect_ident().upper()
        self.expect_kw("SET")
        assigns: List[Tuple[str, Expr]] = []
        while True:
            col = self.expect_ident().upper()
            self.expect_op("=")
            val = self.parse_expr()
            assigns.append((col, val))
            if not self.match_op(","):
                break
        where = self.parse_expr() if self.match_kw("WHERE") else None
        return UpdateStmt(table=table, assignments=assigns, where=where)

    def parse_delete(self) -> DeleteStmt:
        self.expect_kw("DELETE")
        self.match_kw("FROM")
        table = self.expect_ident().upper()
        where = self.parse_expr() if self.match_kw("WHERE") else None
        return DeleteStmt(table=table, where=where)

    # --- 表达式递归下降 ---
    def parse_expr(self) -> Expr:
        return self._parse_or()

    def _parse_or(self) -> Expr:
        left = self._parse_and()
        while self.match_kw("OR"):
            right = self._parse_and()
            left = BinaryOpExpr("OR", left, right)
        return left

    def _parse_and(self) -> Expr:
        left = self._parse_not()
        while self.match_kw("AND"):
            right = self._parse_not()
            left = BinaryOpExpr("AND", left, right)
        return left

    def _parse_not(self) -> Expr:
        if self.match_kw("NOT"):
            if self.match_kw("EXISTS"):
                self.expect_op("(")
                sub = self.parse_select()
                self.expect_op(")")
                return ExistsExpr(sub, negated=True)
            return UnaryOpExpr("NOT", self._parse_not())
        if self.match_kw("EXISTS"):
            self.expect_op("(")
            sub = self.parse_select()
            self.expect_op(")")
            return ExistsExpr(sub, negated=False)
        return self._parse_comparison()

    def _parse_comparison(self) -> Expr:
        left = self._parse_add()

        if self.match_kw("IS"):
            neg = self.match_kw("NOT")
            self.expect_kw("NULL")
            return IsNullExpr(left, negated=neg)

        negated = self.match_kw("NOT")
        if self.match_kw("IN"):
            self.expect_op("(")
            if self.peek().kind == "KW" and self.peek().value == "SELECT":
                sub = self.parse_select()
                self.expect_op(")")
                return InSubqueryExpr(left, sub, negated=negated)
            items = [self.parse_expr()]
            while self.match_op(","):
                items.append(self.parse_expr())
            self.expect_op(")")
            return InListExpr(left, items, negated=negated)

        if self.match_kw("BETWEEN"):
            low = self._parse_add()
            self.expect_kw("AND")
            high = self._parse_add()
            return BetweenExpr(left, low, high, negated=negated)

        if self.match_kw("LIKE"):
            right = self._parse_add()
            op = "NOT LIKE" if negated else "LIKE"
            return BinaryOpExpr(op, left, right)

        if negated:
            raise SQLSyntaxError("NOT 关键字使用位置不合法")

        t = self.peek()
        if t.kind == "OP" and t.value in ("=", "!=", "<>", "<", "<=", ">", ">="):
            op = self.advance().value
            right = self._parse_add()
            return BinaryOpExpr(op, left, right)
        return left

    def _parse_add(self) -> Expr:
        left = self._parse_mul()
        while self.peek().kind == "OP" and self.peek().value in ("+", "-"):
            op = self.advance().value
            right = self._parse_mul()
            left = BinaryOpExpr(op, left, right)
        return left

    def _parse_mul(self) -> Expr:
        left = self._parse_primary()
        while self.peek().kind == "OP" and self.peek().value in ("*", "/"):
            op = self.advance().value
            right = self._parse_primary()
            left = BinaryOpExpr(op, left, right)
        return left

    def _parse_primary(self) -> Expr:
        t = self.peek()
        if t.kind == "OP" and t.value == "-":
            self.advance()
            return UnaryOpExpr("-", self._parse_primary())

        if t.kind == "OP" and t.value == "(":
            self.advance()
            if self.peek().kind == "KW" and self.peek().value == "SELECT":
                sub = self.parse_select()
                self.expect_op(")")
                return ScalarSubqueryExpr(sub)
            ex = self.parse_expr()
            self.expect_op(")")
            return ex

        if t.kind == "NUMBER":
            self.advance()
            v = float(t.value) if "." in t.value else int(t.value)
            return LiteralExpr(v)

        if t.kind == "STRING":
            self.advance()
            return LiteralExpr(t.value[1:-1].replace("''", "'"))

        if t.kind == "KW":
            if t.value == "CASE":
                return self._parse_case_when()
            if t.value == "NULL":
                self.advance()
                return LiteralExpr(None)
            if t.value == "TRUE":
                self.advance()
                return LiteralExpr(True)
            if t.value == "FALSE":
                self.advance()
                return LiteralExpr(False)
            if t.value == "DATE" and self.peek(1).kind == "STRING":
                self.advance()
                s = self.advance().value
                return LiteralExpr(s[1:-1])

        if t.kind == "IDENT":
            name = self.advance().value
            # table.col / schema.func(...) / seq.NEXTVAL
            if self.match_op("."):
                if self.match_op("*"):
                    return StarExpr(name.upper())
                sub_name = self.expect_ident()
                if self.match_op("("):
                    args = self._parse_arg_list()
                    return FuncCallExpr(sub_name.upper(), args, schema_prefix=name.upper())
                return ColumnRefExpr(name.upper(), sub_name.upper())
            if self.match_op("("):
                args = self._parse_arg_list()
                if self.match_kw("OVER"):
                    return self._parse_window_over(name.upper(), args)
                return FuncCallExpr(name.upper(), args)
            return ColumnRefExpr(None, name.upper())

        raise SQLSyntaxError(f"无法解析的表达式符号: {t.value!r} (pos={t.pos})")

    def _parse_case_when(self) -> CaseWhenExpr:
        self.expect_kw("CASE")
        whens: List[Tuple[Expr, Expr]] = []
        base = None if self.peek().value == "WHEN" else self.parse_expr()
        while self.match_kw("WHEN"):
            cond = self.parse_expr()
            if base is not None:
                cond = BinaryOpExpr("=", base, cond)
            self.expect_kw("THEN")
            res = self.parse_expr()
            whens.append((cond, res))
        if not whens:
            raise SQLSyntaxError("CASE requires at least one WHEN")
        else_expr = self.parse_expr() if self.match_kw("ELSE") else None
        self.expect_kw("END")
        return CaseWhenExpr(whens=whens, else_expr=else_expr)

    def _parse_window_over(self, func_name: str, args: List[Expr]) -> WindowFuncExpr:
        if func_name not in ("ROW_NUMBER", "RANK", "DENSE_RANK") or args:
            raise SQLSyntaxError("Supported windows: ROW_NUMBER(), RANK(), DENSE_RANK()")
        self.expect_op("(")
        part_by: List[Expr] = []
        if self.match_kw("PARTITION"):
            self.expect_kw("BY")
            part_by.append(self.parse_expr())
            while self.match_op(","):
                part_by.append(self.parse_expr())
        order_by: List[OrderByItem] = []
        if self.match_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                ex = self.parse_expr()
                desc = False
                if self.match_kw("DESC"):
                    desc = True
                elif self.match_kw("ASC"):
                    desc = False
                order_by.append(OrderByItem(ex, desc))
                if not self.match_op(","):
                    break
        self.expect_op(")")
        return WindowFuncExpr(func_name=func_name, args=args, partition_by=part_by, order_by=order_by)

    def _parse_arg_list(self) -> List[Expr]:
        args: List[Expr] = []
        if self.match_op(")"):
            return args
        while True:
            if self.match_op("*"):
                args.append(StarExpr(None))
            else:
                args.append(self.parse_expr())
            if not self.match_op(","):
                break
        self.expect_op(")")
        return args


def parse_sql(sql: str) -> Any:
    """将单条 SQL 文本解析为 AST。"""
    tokens, hints = tokenize(sql)
    return _Parser(tokens, hints).parse()
