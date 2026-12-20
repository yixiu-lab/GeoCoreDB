"""Opt-in A kernel: zero edits to shared database.py, query/ or server.py.

Use this GeoCoreDB subclass for CLOCK selection and persisted runtime indexes.
One process owns the file. Table data retain the upstream WAL semantics; an
index checkpoint is not a multi-statement transaction or a backup.
"""

from __future__ import annotations

from dataclasses import asdict
import zlib
import math
from functools import wraps
from threading import RLock

from geocoredb.database import GeoCoreDB as BaseGeoCoreDB
from geocoredb.ddl_executor import OracleDDLExecutor
from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.hash_index import DynamicHashIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.query.optimizer import RBOOptimizer
from geocoredb.storage.buffer_pool import create_buffer_pool
from geocoredb.storage.catalog import SystemCatalog
from geocoredb.storage.index_store import IndexPageStore
from geocoredb.storage.pager import SlottedPagePager


def synchronized(method):
    @wraps(method)
    def run(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return run


class GeoCoreDB(BaseGeoCoreDB):
    def __init__(
        self,
        db_path="geocore.gcdb",
        buffer_pool_capacity=128,
        buffer_policy="CLOCK",
        rtree_strategy="STR",
    ):
        if rtree_strategy.upper() not in ("STR", "QUADRATIC", "RSTAR"):
            raise ValueError("rtree_strategy must be STR, QUADRATIC or RSTAR")
        self.rtree_strategy = rtree_strategy.upper()
        self._lock = RLock()
        self.db_path = str(db_path)
        self.pager = SlottedPagePager(self.db_path)
        self._closed = False
        self._failed = False
        try:
            self.buffer_pool = create_buffer_pool(self.pager, buffer_pool_capacity, buffer_policy)
            self.catalog = SystemCatalog(self.buffer_pool)
            self.ddl_executor = OracleDDLExecutor(self.catalog)
            self.optimizer = RBOOptimizer(self.catalog)
            self.index_store = IndexPageStore(self.catalog)
            self.btree_indexes = {}
            self.hash_indexes = {}
            self.rtree_indexes = {}
            self.startup = {"mode": "rebuilt", "reason": "no valid checkpoint"}
            try:
                state = self.index_store.load()
                if state is not None:
                    self._restore(state)
                    self.startup = {"mode": "restored", "reason": "validated index checkpoint"}
                else:
                    self.rebuild_all_indexes()
            except (ValueError, KeyError, TypeError, IndexError, RuntimeError, zlib.error) as exc:
                self.startup = {"mode": "rebuilt", "reason": str(exc)}
                self.rebuild_all_indexes()
        except BaseException:
            self.pager._file.close()
            raise

    def _schema(self):
        return {
            "indexes": {k: asdict(v) for k, v in self.catalog.indexes.items()},
            "tables": {
                k: {"pk": v.primary_key, "pages": v.page_ids}
                for k, v in self.catalog.tables.items()
            },
        }

    def _restore(self, state):
        if (
            not isinstance(state, dict)
            or state.get("version") != 1
            or state.get("schema") != self._schema()
            or state.get("build_strategy") != self.rtree_strategy
        ):
            raise ValueError("Index checkpoint schema mismatch")
        self.btree_indexes = {k: BPlusTreeIndex.from_snapshot(v) for k, v in state["btree"].items()}
        self.rtree_indexes = {k: RTreeIndex.from_snapshot(v) for k, v in state["rtree"].items()}
        self.hash_indexes = {}
        for name, spec in state["hash"].items():
            count, threshold = spec["bucket_count"], spec["threshold"]
            if (
                type(count) is not int
                or not 4 <= count <= 1048576
                or count & (count - 1)
                or type(threshold) not in (int, float)
                or not math.isfinite(threshold)
                or not 0 < threshold <= 1
                or not isinstance(spec["items"], list)
            ):
                raise ValueError("Invalid hash snapshot parameters")
            h = DynamicHashIndex(spec["bucket_count"], spec["threshold"])
            for key, rid in spec["items"]:
                if (
                    type(key) not in (int, float, str, bool)
                    or (type(key) is float and not math.isfinite(key))
                    or not isinstance(rid, list)
                    or len(rid) != 2
                    or any(type(v) is not int or v < 0 for v in rid)
                ):
                    raise ValueError("Invalid hash key/RID")
                h.insert(key, tuple(rid))
            if h.size != spec.get("size", h.size):
                raise ValueError("Hash snapshot cardinality mismatch")
            h.rehash_count = spec.get("rehash_count", 0)
            self.hash_indexes[name] = h
        expected_b = {k for k, v in self.catalog.indexes.items() if v.index_type == "BTREE"}
        expected_r = {k for k, v in self.catalog.indexes.items() if v.index_type == "RTREE"}
        expected_h = {k for k, v in self.catalog.indexes.items() if v.index_type == "HASH"}
        expected_h |= {
            f"HASH_PK_{k}" for k, v in self.catalog.tables.items() if len(v.primary_key) == 1
        }
        if (
            set(self.btree_indexes) != expected_b
            or set(self.rtree_indexes) != expected_r
            or set(self.hash_indexes) != expected_h
        ):
            raise ValueError("Index checkpoint has missing indexes")

        # Physical RIDs are table-scoped. Validate membership without reading
        # table rows; a valid-looking tree must not point into another table.
        def valid_rid(rid, table):
            return (
                isinstance(rid, tuple)
                and len(rid) == 2
                and all(type(v) is int for v in rid)
                and rid[0] in self.catalog.tables[table].page_ids
                and 0 <= rid[1] < 1020
            )

        for name, index in self.btree_indexes.items():
            table = self.catalog.indexes[name].table_name
            if any(not valid_rid(rid, table) for rid in index.search_range()):
                raise ValueError("B+ snapshot has invalid physical RID")
        for name, index in self.hash_indexes.items():
            definition = self.catalog.indexes.get(name)
            table = definition.table_name if definition else name[len("HASH_PK_") :]
            if any(not valid_rid(rid, table) for bucket in index.buckets for _, rid in bucket):
                raise ValueError("Hash snapshot has invalid physical RID")
        for name, index in self.rtree_indexes.items():
            stack = [index.root]
            while stack:
                node = stack.pop()
                for entry in node.entries:
                    if node.is_leaf:
                        if not valid_rid(entry.rid, self.catalog.indexes[name].table_name):
                            raise ValueError("R-tree snapshot has invalid physical RID")
                    else:
                        stack.append(entry.child)

    @synchronized
    def rebuild_all_indexes(self):
        self.index_store.invalidate()
        # Retain upstream hash/B+ semantics; STR construction replaces only R-tree.
        # Build all structures in one scan per table (no duplicate R-tree pass).
        self.btree_indexes.clear()
        self.hash_indexes.clear()
        self.rtree_indexes.clear()
        for table, schema in self.catalog.tables.items():
            definitions = [(k, d) for k, d in self.catalog.indexes.items() if d.table_name == table]
            if not definitions and len(schema.primary_key) != 1:
                continue
            rows = self.catalog.scan_table_with_rids(table)
            if len(schema.primary_key) == 1:
                h = DynamicHashIndex()
                for rid, row in rows:
                    h.insert(row.get(schema.primary_key[0]), rid)
                self.hash_indexes[f"HASH_PK_{table}"] = h
            for name, definition in definitions:
                col = definition.columns[0]
                items = [(row[col], rid) for rid, row in rows if row.get(col) is not None]
                if definition.index_type == "BTREE":
                    index = BPlusTreeIndex(order=16)
                    index.bulk_load(items)
                    self.btree_indexes[name] = index
                elif definition.index_type == "RTREE":
                    index = RTreeIndex(
                        strategy="rstar" if self.rtree_strategy == "RSTAR" else "quadratic"
                    )
                    if self.rtree_strategy == "STR":
                        index.bulk_load(items)
                    else:
                        for geom, rid in items:
                            index.insert(geom, rid)
                    self.rtree_indexes[name] = index
                elif definition.index_type == "HASH":
                    index = DynamicHashIndex()
                    for key, rid in items:
                        index.insert(key, rid)
                    self.hash_indexes[name] = index

    @synchronized
    def checkpoint_indexes(self):
        if self._failed:
            raise RuntimeError("Cannot checkpoint indexes after a failed recovery")
        # Invalidate first: a crash while flushing table pages must not expose
        # a formerly clean checkpoint against partly updated table data.
        self.index_store.invalidate()
        self.buffer_pool.flush_all()
        self.catalog.save()
        state = {
            "version": 1,
            "schema": self._schema(),
            "build_strategy": self.rtree_strategy,
            "btree": {k: v.to_snapshot() for k, v in self.btree_indexes.items()},
            "rtree": {k: v.to_snapshot() for k, v in self.rtree_indexes.items()},
            "hash": {
                k: {
                    "bucket_count": v.bucket_count,
                    "threshold": v.load_factor_threshold,
                    "size": v.size,
                    "rehash_count": v.rehash_count,
                    "items": [item for bucket in v.buckets for item in bucket],
                }
                for k, v in self.hash_indexes.items()
            },
        }
        return self.index_store.save(state)

    @synchronized
    def execute(self, sql, *args, **kwargs):
        if self._failed:
            raise RuntimeError("Database requires close and reopen after a failed recovery")
        # SELECT can advance sequences (NEXTVAL): invalidating is conservative.
        if not sql.lstrip().upper().startswith("SELECT") or "NEXTVAL" in sql.upper():
            return self._mutate(super().execute, sql, *args, **kwargs)
        return super().execute(sql, *args, **kwargs)

    def _mutate(self, operation, *args, **kwargs):
        if self._failed:
            raise RuntimeError("Database requires close and reopen after a failed recovery")
        self.index_store.invalidate()
        try:
            return operation(*args, **kwargs)
        except Exception as original:
            # Upstream UPDATE removes old index entries before physical writes.
            # If a write fails, reconstruct indexes from the remaining table
            # state, rather than silently leaving false-negative searches.
            try:
                self.rebuild_all_indexes()
            except Exception as recovery_error:
                self._failed = True
                raise RuntimeError(
                    "Mutation failed and index recovery failed; close and reopen the database"
                ) from recovery_error
            raise original

    @synchronized
    def execute_script(self, *args, **kwargs):
        return self._mutate(super().execute_script, *args, **kwargs)

    @synchronized
    def insert_row(self, *args, **kwargs):
        return self._mutate(super().insert_row, *args, **kwargs)

    @synchronized
    def update_row_by_pk(self, *args, **kwargs):
        return self._mutate(super().update_row_by_pk, *args, **kwargs)

    @synchronized
    def delete_row_by_pk(self, *args, **kwargs):
        return self._mutate(super().delete_row_by_pk, *args, **kwargs)

    @synchronized
    def close(self):
        if self._closed:
            return
        if self._failed:
            self.index_store.invalidate()
            self.buffer_pool.flush_all()
        else:
            self.checkpoint_indexes()
        self.pager.close()
        self._closed = True

    @synchronized
    def get_table_rows(self, *args, **kwargs):
        return super().get_table_rows(*args, **kwargs)

    @synchronized
    def nextval(self, *args, **kwargs):
        return super().nextval(*args, **kwargs)

    @synchronized
    def knn_companies(self, *args, **kwargs):
        return super().knn_companies(*args, **kwargs)

    @synchronized
    def buffer_analysis(self, *args, **kwargs):
        return super().buffer_analysis(*args, **kwargs)

    @synchronized
    def area_convex_hulls(self, *args, **kwargs):
        return super().area_convex_hulls(*args, **kwargs)

    @synchronized
    def audit_cross_area_orders(self, *args, **kwargs):
        return super().audit_cross_area_orders(*args, **kwargs)

    def _eval_func(self, expr, row, group_rows=None):
        from geocoredb.spatial.gis_algorithms import (
            sdo_buffer,
            sdo_haversine_distance,
            sdo_simplify,
        )

        fn = expr.name.upper()
        if fn in (
            "SDO_BUFFER",
            "ST_BUFFER",
            "SDO_HAVERSINE_DISTANCE",
            "SDO_SIMPLIFY",
            "ST_SIMPLIFY",
        ):
            args = [self._eval_expr(arg, row, group_rows) for arg in expr.args]
            if fn in ("SDO_BUFFER", "ST_BUFFER"):
                result = sdo_buffer(*args)
            elif fn in ("SDO_SIMPLIFY", "ST_SIMPLIFY"):
                result = sdo_simplify(*args)
            else:
                return sdo_haversine_distance(*args)
            return result.to_dict()
        return super()._eval_func(expr, row, group_rows)
