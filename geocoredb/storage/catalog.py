"""系统目录、Sequence 持久化管理器、USER_SDO_GEOM_METADATA 与完整性约束校验器。"""

from __future__ import annotations

import datetime
import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.storage.buffer_pool import LRUBufferPool


class IntegrityConstraintError(ValueError):
    """违反主外键、唯一性、非空或 CHECK 约束时抛出的异常。"""


@dataclass
class ColumnDef:
    name: str
    data_type: str  # NUMBER, VARCHAR2, DATE, TIMESTAMP, SDO_GEOMETRY
    length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None
    nullable: bool = True
    default_expr: Optional[str] = None


@dataclass
class ForeignKeyDef:
    name: str
    columns: List[str]
    ref_table: str
    ref_columns: List[str]


@dataclass
class CheckConstraintDef:
    name: str
    expr: str


@dataclass
class UniqueConstraintDef:
    name: str
    columns: List[str]


@dataclass
class TableSchema:
    name: str
    columns: List[ColumnDef]
    primary_key: List[str] = field(default_factory=list)
    pk_name: Optional[str] = None
    foreign_keys: List[ForeignKeyDef] = field(default_factory=list)
    unique_constraints: List[UniqueConstraintDef] = field(default_factory=list)
    check_constraints: List[CheckConstraintDef] = field(default_factory=list)
    page_ids: List[int] = field(default_factory=list)

    @property
    def domain(self) -> str:
        upper = self.name.upper()
        if upper.startswith("S2_"):
            return "S2"
        if upper.startswith("XIU_"):
            return "XIU"
        return "SYSTEM"

    def get_column(self, col_name: str) -> Optional[ColumnDef]:
        target = col_name.upper()
        for c in self.columns:
            if c.name.upper() == target:
                return c
        return None


@dataclass
class ViewDef:
    name: str
    sql_text: str
    read_only: bool = True


@dataclass
class SequenceDef:
    name: str
    start_with: int = 1
    increment_by: int = 1
    current_val: Optional[int] = None

    def nextval(self) -> int:
        if self.current_val is None:
            self.current_val = self.start_with
        else:
            self.current_val += self.increment_by
        return self.current_val

    def currval(self) -> int:
        if self.current_val is None:
            raise ValueError(f"序列 {self.name} 尚未调用 NEXTVAL")
        return self.current_val


@dataclass
class IndexDef:
    name: str
    table_name: str
    columns: List[str]
    index_type: str  # BTREE, HASH, RTREE


@dataclass
class SdoGeomMetadata:
    table_name: str
    column_name: str
    diminfo: List[Dict[str, Any]]
    srid: int = 4326


def _strip_quotes(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    return val


def _eval_check_condition(expr: str, row: Dict[str, Any]) -> bool:
    """递归求值 Oracle CHECK 约束表达式（支持 OR/AND/括号/IN/IS NULL/比较运算）。"""
    expr = expr.strip()
    # 剥离最外层成对括号
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        balanced = True
        for i, ch in enumerate(expr):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(expr) - 1:
                    balanced = False
                    break
        if balanced:
            expr = expr[1:-1].strip()
        else:
            break

    # 按顶层 OR 拆分
    or_parts = _split_top_level(expr, "OR")
    if len(or_parts) > 1:
        return any(_eval_check_condition(p, row) for p in or_parts)

    # 按顶层 AND 拆分
    and_parts = _split_top_level(expr, "AND")
    if len(and_parts) > 1:
        return all(_eval_check_condition(p, row) for p in and_parts)

    # IS NOT NULL / IS NULL
    m_not_null = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+IS\s+NOT\s+NULL$", expr, re.I)
    if m_not_null:
        return row.get(m_not_null.group(1).upper()) is not None

    m_null = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+IS\s+NULL$", expr, re.I)
    if m_null:
        return row.get(m_null.group(1).upper()) is None

    # col IN ('a', 'b', ...)
    m_in = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+IN\s*\((.+)\)$", expr, re.I | re.S)
    if m_in:
        col = m_in.group(1).upper()
        val = row.get(col)
        if val is None:
            return False
        items = [_parse_literal(x) for x in _split_csv(m_in.group(2))]
        return val in items

    # 比较运算: <=, >=, <>, !=, =, <, >
    m_cmp = re.match(
        r"^([A-Za-z_][A-Za-z0-9_]*)\s*(<=|>=|<>|!=|=|<|>)\s*(.+)$",
        expr,
        re.I | re.S,
    )
    if m_cmp:
        left_name = m_cmp.group(1).upper()
        op = m_cmp.group(2)
        right_raw = m_cmp.group(3).strip()
        left_val = row.get(left_name)
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", right_raw) and right_raw.upper() in row:
            right_val = row.get(right_raw.upper())
        else:
            right_val = _parse_literal(right_raw)
        if left_val is None or right_val is None:
            return False
        if op == "=":
            return left_val == right_val
        if op in ("!=", "<>"):
            return left_val != right_val
        if op == "<":
            return left_val < right_val
        if op == "<=":
            return left_val <= right_val
        if op == ">":
            return left_val > right_val
        if op == ">=":
            return left_val >= right_val

    return True


def _split_top_level(expr: str, keyword: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    in_quote = False
    i = 0
    last = 0
    kw_len = len(keyword)
    while i < len(expr):
        ch = expr[i]
        if ch == "'":
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif depth == 0 and expr[i : i + kw_len].upper() == keyword:
                before_ok = i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] == "_")
                after_ok = (i + kw_len == len(expr)) or not (
                    expr[i + kw_len].isalnum() or expr[i + kw_len] == "_"
                )
                if before_ok and after_ok:
                    parts.append(expr[last:i].strip())
                    i += kw_len
                    last = i
                    continue
        i += 1
    parts.append(expr[last:].strip())
    return [p for p in parts if p]


def _split_csv(text: str) -> List[str]:
    items: List[str] = []
    cur: List[str] = []
    in_quote = False
    depth = 0
    for ch in text:
        if ch == "'":
            in_quote = not in_quote
            cur.append(ch)
        elif not in_quote:
            if ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth -= 1
                cur.append(ch)
            elif ch == "," and depth == 0:
                items.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        items.append(tail)
    return items


def _parse_literal(token: str) -> Any:
    t = token.strip()
    if t.upper() == "NULL":
        return None
    if t.startswith("'") and t.endswith("'"):
        return _strip_quotes(t)
    try:
        if "." in t:
            return float(t)
        return int(t)
    except ValueError:
        return t


class SystemCatalog:
    """系统目录与完整性约束管理器，持久化存储在 .gcdb 文件内部溢出页链中。"""

    def __init__(self, buffer_pool: LRUBufferPool):
        self.bp = buffer_pool
        self.tables: Dict[str, TableSchema] = {}
        self.views: Dict[str, ViewDef] = {}
        self.sequences: Dict[str, SequenceDef] = {}
        self.indexes: Dict[str, IndexDef] = {}
        self.sdo_metadata: List[SdoGeomMetadata] = []
        # Optional A-kernel checkpoint; unknown to legacy readers, never table data.
        self.index_checkpoint: Optional[Dict[str, Any]] = None
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        pager = self.bp.pager
        if pager.catalog_page_id == 0 or pager.catalog_size == 0:
            return
        raw = pager.read_overflow_blob(pager.catalog_page_id, pager.catalog_size)
        if not raw:
            return
        data = json.loads(raw.decode("utf-8"))
        self.index_checkpoint = data.get("index_checkpoint")
        if not isinstance(self.index_checkpoint, dict):
            self.index_checkpoint = None

        for t_name, t_dict in data.get("tables", {}).items():
            cols = [ColumnDef(**c) for c in t_dict["columns"]]
            fks = [ForeignKeyDef(**fk) for fk in t_dict.get("foreign_keys", [])]
            uqs = [UniqueConstraintDef(**uq) for uq in t_dict.get("unique_constraints", [])]
            cks = [CheckConstraintDef(**ck) for ck in t_dict.get("check_constraints", [])]
            self.tables[t_name] = TableSchema(
                name=t_dict["name"],
                columns=cols,
                primary_key=t_dict.get("primary_key", []),
                pk_name=t_dict.get("pk_name"),
                foreign_keys=fks,
                unique_constraints=uqs,
                check_constraints=cks,
                page_ids=t_dict.get("page_ids", []),
            )
            # 恢复 FSM 近似空闲字节
            for pid in self.tables[t_name].page_ids:
                sp = self.bp.fetch_page(pid)
                self.bp.unpin_page(pid, is_dirty=False)
                pager.update_fsm(pid, sp.free_space())

        for v_name, v_dict in data.get("views", {}).items():
            self.views[v_name] = ViewDef(**v_dict)

        for s_name, s_dict in data.get("sequences", {}).items():
            self.sequences[s_name] = SequenceDef(**s_dict)

        for i_name, i_dict in data.get("indexes", {}).items():
            self.indexes[i_name] = IndexDef(**i_dict)

        self.sdo_metadata = [SdoGeomMetadata(**m) for m in data.get("sdo_metadata", [])]

    def invalidate_index_checkpoint(self) -> None:
        """Durably retire cached indexes before any physical table write."""
        if self.index_checkpoint and self.index_checkpoint.get("valid"):
            self.index_checkpoint = {**self.index_checkpoint, "valid": False}
            self.save()

    def save(self, preserve_index_checkpoint: bool = False) -> None:
        """将系统目录序列化并持久化到单文件 .gcdb 溢出页链中。"""
        # Legacy GeoCoreDB also writes through this catalog: it must not leave
        # the opt-in kernel's previously valid index checkpoint stale.
        if self.index_checkpoint and not preserve_index_checkpoint:
            self.index_checkpoint = {**self.index_checkpoint, "valid": False}
        payload = {
            "tables": {
                k: {
                    "name": v.name,
                    "columns": [asdict(c) for c in v.columns],
                    "primary_key": v.primary_key,
                    "pk_name": v.pk_name,
                    "foreign_keys": [asdict(fk) for fk in v.foreign_keys],
                    "unique_constraints": [asdict(uq) for uq in v.unique_constraints],
                    "check_constraints": [asdict(ck) for ck in v.check_constraints],
                    "page_ids": v.page_ids,
                }
                for k, v in self.tables.items()
            },
            "views": {k: asdict(v) for k, v in self.views.items()},
            "sequences": {k: asdict(s) for k, s in self.sequences.items()},
            "indexes": {k: asdict(idx) for k, idx in self.indexes.items()},
            "sdo_metadata": [asdict(m) for m in self.sdo_metadata],
            "index_checkpoint": self.index_checkpoint,
        }
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        start_pid = self.bp.pager.write_overflow_blob(raw)
        self.bp.pager.set_catalog_location(start_pid, len(raw))
        self.bp.pager._file.flush()
        os.fsync(self.bp.pager._file.fileno())

    # --- 对象注册接口 ---
    def create_table(self, schema: TableSchema) -> None:
        key = schema.name.upper()
        schema.name = key
        if key in self.tables:
            raise ValueError(f"表 {key} 已存在")
        self.tables[key] = schema
        self.save()

    def create_or_replace_view(self, view: ViewDef) -> None:
        key = view.name.upper()
        view.name = key
        self.views[key] = view
        self.save()

    def create_sequence(self, seq: SequenceDef) -> None:
        key = seq.name.upper()
        seq.name = key
        if key in self.sequences:
            raise ValueError(f"序列 {key} 已存在")
        self.sequences[key] = seq
        self.save()

    def register_index(self, idx: IndexDef) -> None:
        key = idx.name.upper()
        idx.name = key
        idx.table_name = idx.table_name.upper()
        idx.columns = [c.upper() for c in idx.columns]
        self.indexes[key] = idx
        self.save()

    def add_sdo_metadata(self, meta: SdoGeomMetadata) -> None:
        meta.table_name = meta.table_name.upper()
        meta.column_name = meta.column_name.upper()
        # 去重更新
        self.sdo_metadata = [
            m
            for m in self.sdo_metadata
            if not (m.table_name == meta.table_name and m.column_name == meta.column_name)
        ]
        self.sdo_metadata.append(meta)
        self.save()

    # --- 表行物理读写与全表扫描 ---
    def scan_table_with_rids(self, table_name: str) -> List[Tuple[Tuple[int, int], Dict[str, Any]]]:
        """通过 LRU 缓冲池扫描表的所有槽页，返回 [((page_id, slot_id), row_dict), ...]。"""
        schema = self.tables[table_name.upper()]
        rows: List[Tuple[Tuple[int, int], Dict[str, Any]]] = []
        for pid in schema.page_ids:
            sp = self.bp.fetch_page(pid)
            try:
                for sid, payload in sp.iter_active_slots():
                    row = json.loads(payload.decode("utf-8"))
                    rows.append(((pid, sid), row))
            finally:
                self.bp.unpin_page(pid, is_dirty=False)
        return rows

    def read_row_by_rid(self, rid: Tuple[int, int]) -> Optional[Dict[str, Any]]:
        """按物理 RID (page_id, slot_id) 从缓冲池精准读取单条记录。"""
        pid, sid = rid
        sp = self.bp.fetch_page(pid)
        try:
            payload = sp.read_record(sid)
            if payload is None:
                return None
            return json.loads(payload.decode("utf-8"))
        finally:
            self.bp.unpin_page(pid, is_dirty=False)

    def normalize_and_validate_row(
        self,
        table_name: str,
        raw_row: Dict[str, Any],
        is_update: bool = False,
        ignore_rid: Optional[Tuple[int, int]] = None,
    ) -> Dict[str, Any]:
        """类型转换、默认值填充、以及主外键/UNIQUE/CHECK/NOT NULL 完整性约束校验。"""
        t_key = table_name.upper()
        if t_key not in self.tables:
            raise ValueError(f"表 {t_key} 不存在")
        schema = self.tables[t_key]

        row: Dict[str, Any] = {}
        upper_input = {k.upper(): v for k, v in raw_row.items()}

        for col in schema.columns:
            c_name = col.name.upper()
            val = upper_input.get(c_name, None)
            if val is None and not is_update and col.default_expr is not None:
                val = self._eval_default(col.default_expr)
            val = self._coerce_value(col, val)
            if not col.nullable and val is None:
                raise IntegrityConstraintError(f"表 {t_key} 字段 {c_name} 违反 NOT NULL 约束")
            row[c_name] = val

        # CHECK 约束
        for ck in schema.check_constraints:
            if not _eval_check_condition(ck.expr, row):
                raise IntegrityConstraintError(f"表 {t_key} 违反 CHECK 约束 {ck.name}: ({ck.expr})")

        existing = self.scan_table_with_rids(t_key)

        # PRIMARY KEY 唯一性
        if schema.primary_key:
            pk_tuple = tuple(row[c] for c in schema.primary_key)
            if any(v is None for v in pk_tuple):
                raise IntegrityConstraintError(f"表 {t_key} 主键 {schema.primary_key} 不能为空")
            for rid, ex_row in existing:
                if ignore_rid is not None and rid == ignore_rid:
                    continue
                if tuple(ex_row.get(c) for c in schema.primary_key) == pk_tuple:
                    raise IntegrityConstraintError(
                        f"表 {t_key} 违反主键约束 {schema.pk_name or ''}: 重复键值 {pk_tuple}"
                    )

        # UNIQUE 约束
        for uq in schema.unique_constraints:
            uq_tuple = tuple(row[c] for c in uq.columns)
            if all(v is None for v in uq_tuple):
                continue
            for rid, ex_row in existing:
                if ignore_rid is not None and rid == ignore_rid:
                    continue
                if tuple(ex_row.get(c) for c in uq.columns) == uq_tuple:
                    raise IntegrityConstraintError(
                        f"表 {t_key} 违反唯一约束 {uq.name}: 重复键值 {uq_tuple}"
                    )

        # FOREIGN KEY 参照完整性
        for fk in schema.foreign_keys:
            fk_tuple = tuple(row[c] for c in fk.columns)
            if all(v is None for v in fk_tuple):
                continue
            ref_rows = self.scan_table_with_rids(fk.ref_table)
            found = any(tuple(r.get(rc) for rc in fk.ref_columns) == fk_tuple for _, r in ref_rows)
            if not found:
                raise IntegrityConstraintError(
                    f"表 {t_key} 违反外键约束 {fk.name}: {fk.columns}={fk_tuple} 在 {fk.ref_table}({fk.ref_columns}) 中不存在"
                )

        return row

    def check_delete_referential_integrity(
        self, table_name: str, target_row: Dict[str, Any]
    ) -> None:
        """删除拦截：检查所有子表及自引用外键，若存在引用则拒绝删除。"""
        t_key = table_name.upper()
        for child_name, child_schema in self.tables.items():
            for fk in child_schema.foreign_keys:
                if fk.ref_table.upper() == t_key:
                    ref_tuple = tuple(target_row.get(rc) for rc in fk.ref_columns)
                    child_rows = self.scan_table_with_rids(child_name)
                    for _, crow in child_rows:
                        if tuple(crow.get(fc) for fc in fk.columns) == ref_tuple:
                            # 自引用时排除自身
                            if child_name == t_key and target_row == crow:
                                continue
                            raise IntegrityConstraintError(
                                f"参照完整性删除拦截：{child_name} 存在外键 {fk.name} 引用 {t_key}({ref_tuple})"
                            )

    def _eval_default(self, expr: str) -> Any:
        u = expr.strip().upper()
        if u == "SYSDATE":
            return datetime.date.today().isoformat()
        return _parse_literal(expr)

    def _coerce_value(self, col: ColumnDef, val: Any) -> Any:
        if val is None:
            return None
        dt = col.data_type.upper()
        if dt == "NUMBER":
            if col.scale and col.scale > 0:
                return round(float(val), col.scale)
            if isinstance(val, bool):
                return int(val)
            if isinstance(val, float) and val.is_integer():
                return int(val)
            if isinstance(val, str):
                return float(val) if "." in val else int(val)
            return val
        if dt in ("DATE", "TIMESTAMP"):
            s = str(val).strip()
            if s.upper().startswith("DATE "):
                s = _strip_quotes(s[5:].strip())
            return s
        if dt == "SDO_GEOMETRY":
            return val
        return str(val)

    def insert_row_physical(self, table_name: str, row: Dict[str, Any]) -> Tuple[int, int]:
        """将已校验的行写入 Slotted-Page，返回物理 RID (page_id, slot_id)。"""
        self.invalidate_index_checkpoint()
        t_key = table_name.upper()
        schema = self.tables[t_key]
        payload = json.dumps(row, ensure_ascii=False).encode("utf-8")

        pid = self.bp.pager.find_page_with_space(len(payload), schema.page_ids)
        if pid is not None:
            sp = self.bp.fetch_page(pid)
            sid = sp.insert_record(payload)
            if sid is not None:
                self.bp.unpin_page(pid, is_dirty=True, updated_page=sp)
                return (pid, sid)
            self.bp.unpin_page(pid, is_dirty=False)

        # 分配新槽页
        sp = self.bp.new_page()
        new_pid = sp.page_id
        sid = sp.insert_record(payload)
        if sid is None:
            self.bp.unpin_page(new_pid, is_dirty=False)
            raise ValueError(f"单条记录过长({len(payload)}B)，超出 4KB 页容量")
        self.bp.unpin_page(new_pid, is_dirty=True, updated_page=sp)
        schema.page_ids.append(new_pid)
        self.save()
        return (new_pid, sid)

    def update_row_physical(
        self, table_name: str, rid: Tuple[int, int], new_row: Dict[str, Any]
    ) -> Tuple[int, int]:
        """更新物理槽页记录；若页内空间不足则删除旧槽并迁移至新页。"""
        self.invalidate_index_checkpoint()
        pid, sid = rid
        payload = json.dumps(new_row, ensure_ascii=False).encode("utf-8")
        sp = self.bp.fetch_page(pid)
        ok = sp.update_record(sid, payload)
        if ok:
            self.bp.unpin_page(pid, is_dirty=True, updated_page=sp)
            return (pid, sid)
        sp.delete_record(sid)
        self.bp.unpin_page(pid, is_dirty=True, updated_page=sp)
        return self.insert_row_physical(table_name, new_row)

    def delete_row_physical(self, rid: Tuple[int, int]) -> bool:
        self.invalidate_index_checkpoint()
        pid, sid = rid
        sp = self.bp.fetch_page(pid)
        ok = sp.delete_record(sid)
        self.bp.unpin_page(pid, is_dirty=ok, updated_page=sp)
        return ok

    def get_table_physical_stats(self, table_name: str) -> Dict[str, Any]:
        """获取指定表的 Slotted-Page 物理页统计信息。"""
        t_key = table_name.upper()
        schema = self.tables[t_key]
        pages_info = []
        total_rows = 0
        total_used = 0
        total_free = 0
        for pid in schema.page_ids:
            sp = self.bp.fetch_page(pid)
            st = sp.stats()
            self.bp.unpin_page(pid, is_dirty=False)
            pages_info.append(st)
            total_rows += st["active_slots"]
            total_used += st["used_bytes"]
            total_free += st["free_bytes"]
        return {
            "table_name": t_key,
            "page_count": len(schema.page_ids),
            "row_count": total_rows,
            "total_used_bytes": total_used,
            "total_free_bytes": total_free,
            "pages": pages_info,
        }
