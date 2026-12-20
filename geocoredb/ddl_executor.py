"""Oracle SQL/Spatial DDL 解析与执行器：原生兼容 oracle_schema.sql 与 xiu_platform_schema.sql。"""

from __future__ import annotations

import re
from typing import Any, List, Optional, Tuple

from geocoredb.storage.catalog import (
    CheckConstraintDef,
    ColumnDef,
    ForeignKeyDef,
    IndexDef,
    SdoGeomMetadata,
    SequenceDef,
    SystemCatalog,
    TableSchema,
    UniqueConstraintDef,
    ViewDef,
    _split_csv,
)


def split_sql_statements(script: str) -> List[str]:
    """按分号切分 SQL 脚本，正确忽略单行注释(--)、多行注释(/*...*/)及字符串字面量。"""
    stmts: List[str] = []
    cur: List[str] = []
    i = 0
    n = len(script)
    in_quote = False
    while i < n:
        ch = script[i]
        if in_quote:
            cur.append(ch)
            if ch == "'" and i + 1 < n and script[i + 1] == "'":
                cur.append(script[i + 1])
                i += 2
                continue
            if ch == "'":
                in_quote = False
            i += 1
            continue

        if ch == "'":
            in_quote = True
            cur.append(ch)
            i += 1
        elif ch == "-" and i + 1 < n and script[i + 1] == "-":
            while i < n and script[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and script[i + 1] == "*":
            i += 2
            while i + 1 < n and not (script[i] == "*" and script[i + 1] == "/"):
                i += 1
            i += 2
        elif ch == ";":
            s = "".join(cur).strip()
            if s:
                stmts.append(s)
            cur = []
            i += 1
        else:
            cur.append(ch)
            i += 1

    tail = "".join(cur).strip()
    if tail:
        stmts.append(tail)
    return stmts


class OracleDDLExecutor:
    """解析并执行 Oracle 11g / Oracle Spatial DDL 与元数据注册语句。"""

    def __init__(self, catalog: SystemCatalog):
        self.catalog = catalog

    def execute_ddl_statement(self, stmt: str) -> Optional[str]:
        """执行单条 DDL / SEQUENCE / VIEW / INDEX / SDO_METADATA 语句，若为 DML/SELECT 返回 None。"""
        s = stmt.strip()
        if not s:
            return "EMPTY"
        upper = s.upper()

        if upper == "COMMIT":
            self.catalog.save()
            return "COMMIT"

        if upper.startswith("CREATE SEQUENCE"):
            self._exec_create_sequence(s)
            return "CREATE SEQUENCE"

        if upper.startswith("CREATE TABLE"):
            self._exec_create_table(s)
            return "CREATE TABLE"

        if upper.startswith("CREATE OR REPLACE VIEW") or upper.startswith("CREATE VIEW"):
            self._exec_create_view(s)
            return "CREATE VIEW"

        if upper.startswith("CREATE INDEX"):
            self._exec_create_index(s)
            return "CREATE INDEX"

        if re.match(r"^INSERT\s+INTO\s+USER_SDO_GEOM_METADATA\b", upper):
            self._exec_sdo_metadata(s)
            return "INSERT USER_SDO_GEOM_METADATA"

        return None

    def _exec_create_sequence(self, stmt: str) -> None:
        m = re.match(r"^CREATE\s+SEQUENCE\s+([A-Za-z_][A-Za-z0-9_$]*)(.*)$", stmt, re.I | re.S)
        if not m:
            raise ValueError(f"无法解析 CREATE SEQUENCE: {stmt}")
        name = m.group(1).upper()
        rest = m.group(2)
        start_m = re.search(r"START\s+WITH\s+(\d+)", rest, re.I)
        inc_m = re.search(r"INCREMENT\s+BY\s+(\d+)", rest, re.I)
        start_val = int(start_m.group(1)) if start_m else 1
        inc_val = int(inc_m.group(1)) if inc_m else 1
        if name not in self.catalog.sequences:
            self.catalog.create_sequence(SequenceDef(name=name, start_with=start_val, increment_by=inc_val))

    def _exec_create_table(self, stmt: str) -> None:
        m = re.match(r"^CREATE\s+TABLE\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\((.*)\)$", stmt, re.I | re.S)
        if not m:
            raise ValueError(f"无法解析 CREATE TABLE: {stmt[:80]}")
        table_name = m.group(1).upper()
        body = m.group(2).strip()
        items = _split_csv(body)

        columns: List[ColumnDef] = []
        primary_key: List[str] = []
        pk_name: Optional[str] = None
        foreign_keys: List[ForeignKeyDef] = []
        unique_constraints: List[UniqueConstraintDef] = []
        check_constraints: List[CheckConstraintDef] = []

        for raw_item in items:
            item = " ".join(raw_item.split())
            u_item = item.upper()

            if u_item.startswith("CONSTRAINT ") or u_item.startswith("PRIMARY KEY") or u_item.startswith("FOREIGN KEY") or u_item.startswith("UNIQUE") or u_item.startswith("CHECK"):
                cname = None
                body_c = item
                if u_item.startswith("CONSTRAINT "):
                    cm = re.match(r"^CONSTRAINT\s+([A-Za-z_][A-Za-z0-9_$]*)\s+(.*)$", item, re.I)
                    if cm:
                        cname = cm.group(1).upper()
                        body_c = cm.group(2).strip()

                u_body = body_c.upper()
                if u_body.startswith("PRIMARY KEY"):
                    pm = re.match(r"^PRIMARY\s+KEY\s*\(([^)]+)\)", body_c, re.I)
                    if pm:
                        primary_key = [c.strip().upper() for c in pm.group(1).split(",")]
                        pk_name = cname
                elif u_body.startswith("FOREIGN KEY"):
                    fm = re.match(
                        r"^FOREIGN\s+KEY\s*\(([^)]+)\)\s+REFERENCES\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\(([^)]+)\)",
                        body_c,
                        re.I,
                    )
                    if fm:
                        cols = [c.strip().upper() for c in fm.group(1).split(",")]
                        rtbl = fm.group(2).upper()
                        rcols = [c.strip().upper() for c in fm.group(3).split(",")]
                        foreign_keys.append(ForeignKeyDef(cname or f"FK_{table_name}", cols, rtbl, rcols))
                elif u_body.startswith("UNIQUE"):
                    um = re.match(r"^UNIQUE\s*\(([^)]+)\)", body_c, re.I)
                    if um:
                        cols = [c.strip().upper() for c in um.group(1).split(",")]
                        unique_constraints.append(UniqueConstraintDef(cname or f"UQ_{table_name}", cols))
                elif u_body.startswith("CHECK"):
                    km = re.match(r"^CHECK\s*\((.*)\)$", body_c, re.I | re.S)
                    if km:
                        check_constraints.append(CheckConstraintDef(cname or f"CK_{table_name}", km.group(1).strip()))
                continue

            # 列定义解析
            col_def, col_pk, col_pk_name, col_uq = self._parse_column_def(item)
            columns.append(col_def)
            if col_pk:
                primary_key.append(col_def.name)
                if col_pk_name:
                    pk_name = col_pk_name
            if col_uq:
                unique_constraints.append(UniqueConstraintDef(f"UQ_{table_name}_{col_def.name}", [col_def.name]))

        if table_name not in self.catalog.tables:
            schema = TableSchema(
                name=table_name,
                columns=columns,
                primary_key=primary_key,
                pk_name=pk_name,
                foreign_keys=foreign_keys,
                unique_constraints=unique_constraints,
                check_constraints=check_constraints,
            )
            self.catalog.create_table(schema)

    def _parse_column_def(self, item: str) -> Tuple[ColumnDef, bool, Optional[str], bool]:
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_$]*)\s+(.*)$", item, re.I)
        if not m:
            raise ValueError(f"无法解析列定义: {item}")
        col_name = m.group(1).upper()
        rest = m.group(2).strip()

        # 识别类型: MDSYS.SDO_GEOMETRY / VARCHAR2(100 CHAR) / NUMBER(10,2) / DATE / TIMESTAMP
        data_type = "VARCHAR2"
        length = None
        precision = None
        scale = None

        tm = re.match(
            r"^(MDSYS\.SDO_GEOMETRY|SDO_GEOMETRY|VARCHAR2|NUMBER|DATE|TIMESTAMP)(?:\s*\(([^)]+)\))?(.*)$",
            rest,
            re.I,
        )
        if not tm:
            raise ValueError(f"无法识别列类型: {item}")

        raw_type = tm.group(1).upper()
        type_args = tm.group(2)
        modifiers = tm.group(3) or ""

        if "SDO_GEOMETRY" in raw_type:
            data_type = "SDO_GEOMETRY"
        elif raw_type == "NUMBER":
            data_type = "NUMBER"
            if type_args:
                parts = [p.strip() for p in type_args.split(",")]
                precision = int(parts[0])
                scale = int(parts[1]) if len(parts) > 1 else 0
        elif raw_type == "VARCHAR2":
            data_type = "VARCHAR2"
            if type_args:
                lm = re.search(r"(\d+)", type_args)
                if lm:
                    length = int(lm.group(1))
        else:
            data_type = raw_type

        u_mod = modifiers.upper()
        nullable = "NOT NULL" not in u_mod
        is_pk = "PRIMARY KEY" in u_mod
        is_uq = bool(re.search(r"\bUNIQUE\b", u_mod))

        pk_name = None
        if is_pk:
            nullable = False
            pkm = re.search(r"CONSTRAINT\s+([A-Za-z_][A-Za-z0-9_$]*)\s+PRIMARY\s+KEY", modifiers, re.I)
            if pkm:
                pk_name = pkm.group(1).upper()

        default_expr = None
        dm = re.search(r"DEFAULT\s+('(?:''|[^'])*'|SYSDATE|[A-Za-z0-9_.+-]+)", modifiers, re.I)
        if dm:
            default_expr = dm.group(1)

        col_def = ColumnDef(
            name=col_name,
            data_type=data_type,
            length=length,
            precision=precision,
            scale=scale,
            nullable=nullable,
            default_expr=default_expr,
        )
        return col_def, is_pk, pk_name, is_uq

    def _exec_create_view(self, stmt: str) -> None:
        m = re.match(
            r"^CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+([A-Za-z_][A-Za-z0-9_$]*)\s+AS\s+(.*)$",
            stmt,
            re.I | re.S,
        )
        if not m:
            raise ValueError(f"无法解析 CREATE VIEW: {stmt[:80]}")
        v_name = m.group(1).upper()
        sql_text = m.group(2).strip()
        self.catalog.create_or_replace_view(ViewDef(name=v_name, sql_text=sql_text, read_only=True))

    def _exec_create_index(self, stmt: str) -> None:
        m = re.match(
            r"^CREATE\s+INDEX\s+([A-Za-z_][A-Za-z0-9_$]*)\s+ON\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\(([^)]+)\)(.*)$",
            stmt,
            re.I | re.S,
        )
        if not m:
            raise ValueError(f"无法解析 CREATE INDEX: {stmt}")
        idx_name = m.group(1).upper()
        tbl_name = m.group(2).upper()
        cols = [c.strip().upper() for c in m.group(3).split(",")]
        tail = m.group(4).upper()
        idx_type = "RTREE" if "SPATIAL_INDEX" in tail else "BTREE"
        self.catalog.register_index(IndexDef(name=idx_name, table_name=tbl_name, columns=cols, index_type=idx_type))

    def _exec_sdo_metadata(self, stmt: str) -> None:
        m = re.search(
            r"VALUES\s*\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*MDSYS\.SDO_DIM_ARRAY\s*\((.*)\)\s*,\s*(\d+)\s*\)",
            stmt,
            re.I | re.S,
        )
        if not m:
            return
        tbl = m.group(1).upper()
        col = m.group(2).upper()
        dims_raw = m.group(3)
        srid = int(m.group(4))
        diminfo = []
        for dm in re.finditer(
            r"MDSYS\.SDO_DIM_ELEMENT\s*\(\s*'([^']+)'\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\)",
            dims_raw,
            re.I,
        ):
            diminfo.append(
                {
                    "dim_name": dm.group(1),
                    "lower_bound": float(dm.group(2)),
                    "upper_bound": float(dm.group(3)),
                    "tolerance": float(dm.group(4)),
                }
            )
        self.catalog.add_sdo_metadata(SdoGeomMetadata(table_name=tbl, column_name=col, diminfo=diminfo, srid=srid))
