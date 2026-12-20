"""GeoCoreDB FastAPI 服务：完整映射 22 张表 CRUD、SQL/算法实验室与 GIS 空间分析接口。"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from geocoredb.storage.kernel import GeoCoreDB
from geocoredb.query.parser import SQLSyntaxError
from geocoredb.query.view_engine import ReadOnlyViewError
from geocoredb.spatial.analytics import (
    dbscan_cluster,
    delaunay_triangulation,
    kmeans_plus_plus,
    shortest_path_compare,
)
from geocoredb.spatial.gis_algorithms import polygon_centroid, shoelace_area, voronoi_cells
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry
from geocoredb.storage.catalog import IntegrityConstraintError

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("GEOCOREDB_PATH", os.path.join(ROOT_DIR, "geocore.gcdb"))

db: Optional[GeoCoreDB] = None


def get_db() -> GeoCoreDB:
    global db
    if db is None:
        if not os.path.exists(DB_PATH):
            from data.seed_database import seed_all

            seeded = seed_all(DB_PATH)
            seeded.close()
        db = GeoCoreDB(
            db_path=DB_PATH,
            buffer_pool_capacity=128,
            buffer_policy="LRU-K",
            rtree_strategy="RSTAR",
        )
    return db


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_db()
    yield
    if db is not None:
        db.close()


app = FastAPI(title="GeoCoreDB 自主空间数据库与双域 MIS", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = os.path.join(ROOT_DIR, "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


# --- Pydantic 请求模型 ---
class SqlRequest(BaseModel):
    sql: str
    join_strategy: str = "AUTO"
    view_mode: str = "RESOLUTION"
    optimizer_mode: str = "RBO"


class DbscanRequest(BaseModel):
    eps: float = 0.12
    min_pts: int = 3
    metric: str = "euclidean"


class KmeansRequest(BaseModel):
    k: int = 4


class ShortestPathRequest(BaseModel):
    start_idx: int = 0
    goal_idx: int = -1
    metric: str = "haversine"


class CrudWriteRequest(BaseModel):
    data: Dict[str, Any]
    auto_seq: bool = False


class CrudUpdateRequest(BaseModel):
    pk: Dict[str, Any]
    updates: Dict[str, Any]


class CrudDeleteRequest(BaseModel):
    pk: Dict[str, Any]


class BufferRequest(BaseModel):
    lon: float
    lat: float
    radius: float = 0.08


class KnnRequest(BaseModel):
    lon: float
    lat: float
    k: int = 3


@app.get("/")
def serve_index():
    index_path = os.path.join(ROOT_DIR, "static", "index.html")
    if not os.path.exists(index_path):
        return {"message": "GeoCoreDB API is running. static/index.html not found."}
    return FileResponse(index_path)


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/api/indexes")
def get_indexes_telemetry():
    eng = get_db()
    return {
        "btree": [
            {"name": k, "order": v.order, "size": v.size, "split_count": v.split_count}
            for k, v in eng.btree_indexes.items()
        ],
        "hash": [
            {"name": k, **v.stats()}
            for k, v in eng.hash_indexes.items()
        ],
        "rtree": [
            {"name": k, "size": v.size, "split_count": v.split_count, "max_entries": v.max_entries}
            for k, v in eng.rtree_indexes.items()
        ],
        "buffer_pool": eng.buffer_pool.get_stats(),
    }


@app.post("/api/buffer-pool/reset")
def reset_buffer_pool():
    eng = get_db()
    eng.buffer_pool.invalidate_all()
    eng.buffer_pool.reset_stats()
    return {"ok": True, "buffer_pool": eng.buffer_pool.get_stats()}


@app.get("/api/health")
def health():
    eng = get_db()
    return {
        "status": "ok",
        "tables": len(eng.catalog.tables),
        "views": list(eng.catalog.views.keys()),
        "sequences": list(eng.catalog.sequences.keys()),
        "buffer_pool": eng.buffer_pool.get_stats(),
    }


@app.get("/api/catalog")
def get_catalog():
    eng = get_db()
    s2_tables = []
    xiu_tables = []
    for t_name, schema in sorted(eng.catalog.tables.items()):
        pstats = eng.catalog.get_table_physical_stats(t_name)
        item = {
            "name": t_name,
            "domain": schema.domain,
            "primary_key": schema.primary_key,
            "row_count": pstats["row_count"],
            "page_count": pstats["page_count"],
            "columns": [
                {
                    "name": c.name,
                    "data_type": c.data_type,
                    "length": c.length,
                    "precision": c.precision,
                    "scale": c.scale,
                    "nullable": c.nullable,
                    "default_expr": c.default_expr,
                }
                for c in schema.columns
            ],
        }
        if schema.domain == "S2":
            s2_tables.append(item)
        else:
            xiu_tables.append(item)

    views = [
        {"name": v.name, "sql_text": v.sql_text, "read_only": v.read_only}
        for v in eng.catalog.views.values()
    ]
    sequences = [
        {
            "name": s.name,
            "start_with": s.start_with,
            "increment_by": s.increment_by,
            "current_val": s.current_val,
        }
        for s in eng.catalog.sequences.values()
    ]
    indexes = [
        {
            "name": idx.name,
            "table_name": idx.table_name,
            "columns": idx.columns,
            "index_type": idx.index_type,
        }
        for idx in eng.catalog.indexes.values()
    ]
    return {
        "s2_domain": {"tables": s2_tables, "views": views},
        "xiu_domain": {"tables": xiu_tables, "sequences": sequences},
        "indexes": indexes,
        "sdo_metadata": [
            {
                "table_name": m.table_name,
                "column_name": m.column_name,
                "srid": m.srid,
                "diminfo": m.diminfo,
            }
            for m in eng.catalog.sdo_metadata
        ],
        "buffer_pool": eng.buffer_pool.get_stats(),
    }


@app.get("/api/tables/{table_name}/schema")
def get_table_schema(table_name: str):
    eng = get_db()
    t_key = table_name.upper()
    if t_key in eng.catalog.views:
        v = eng.catalog.views[t_key]
        return {
            "name": v.name,
            "kind": "VIEW",
            "read_only": v.read_only,
            "sql_text": v.sql_text,
        }
    if t_key not in eng.catalog.tables:
        raise HTTPException(status_code=404, detail=f"表 {t_key} 不存在")
    schema = eng.catalog.tables[t_key]
    return {
        "name": schema.name,
        "kind": "TABLE",
        "domain": schema.domain,
        "primary_key": schema.primary_key,
        "pk_name": schema.pk_name,
        "columns": [vars(c) for c in schema.columns],
        "foreign_keys": [vars(fk) for fk in schema.foreign_keys],
        "unique_constraints": [vars(uq) for uq in schema.unique_constraints],
        "check_constraints": [vars(ck) for ck in schema.check_constraints],
        "indexes": [vars(idx) for idx in eng.catalog.indexes.values() if idx.table_name == t_key],
        "physical_stats": eng.catalog.get_table_physical_stats(t_key),
    }


@app.get("/api/tables/{table_name}")
def list_table_rows(table_name: str):
    eng = get_db()
    t_key = table_name.upper()
    if t_key not in eng.catalog.tables and t_key not in eng.catalog.views:
        raise HTTPException(status_code=404, detail=f"表或视图 {t_key} 不存在")
    rows = eng.get_table_rows(t_key)
    return {"table_name": t_key, "row_count": len(rows), "rows": rows}


@app.post("/api/tables/{table_name}")
def insert_table_row(table_name: str, req: CrudWriteRequest):
    eng = get_db()
    t_key = table_name.upper()
    if t_key in eng.catalog.views:
        raise HTTPException(status_code=403, detail=f"视图 {t_key} 为只读视图，禁止 INSERT")
    if t_key not in eng.catalog.tables:
        raise HTTPException(status_code=404, detail=f"表 {t_key} 不存在")

    data = {k.upper(): v for k, v in req.data.items()}
    schema = eng.catalog.tables[t_key]
    if req.auto_seq and len(schema.primary_key) == 1:
        pk_col = schema.primary_key[0]
        if data.get(pk_col) is None:
            data[pk_col] = eng.nextval("XIU_GLOBAL_ID_SEQ")

    try:
        rid = eng.insert_row(t_key, data)
        eng.buffer_pool.flush_all()
        return {"ok": True, "rid": list(rid), "data": data}
    except (IntegrityConstraintError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/tables/{table_name}")
def update_table_row(table_name: str, req: CrudUpdateRequest):
    eng = get_db()
    t_key = table_name.upper()
    if t_key in eng.catalog.views:
        raise HTTPException(status_code=403, detail=f"视图 {t_key} 为只读视图，禁止 UPDATE")
    try:
        updated = eng.update_row_by_pk(t_key, req.pk, req.updates)
        eng.buffer_pool.flush_all()
        return {"ok": True, "row": updated}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (IntegrityConstraintError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/tables/{table_name}")
def delete_table_row(table_name: str, req: CrudDeleteRequest):
    eng = get_db()
    t_key = table_name.upper()
    if t_key in eng.catalog.views:
        raise HTTPException(status_code=403, detail=f"视图 {t_key} 为只读视图，禁止 DELETE")
    try:
        eng.delete_row_by_pk(t_key, req.pk)
        eng.buffer_pool.flush_all()
        return {"ok": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except IntegrityConstraintError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/api/sequence/{seq_name}/nextval")
def sequence_nextval(seq_name: str):
    eng = get_db()
    try:
        val = eng.nextval(seq_name)
        return {"sequence": seq_name.upper(), "nextval": val}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/sql")
def execute_sql(req: SqlRequest):
    eng = get_db()
    try:
        res = eng.execute(
            req.sql,
            join_strategy=req.join_strategy,
            view_mode=req.view_mode,
            optimizer_mode=req.optimizer_mode,
        )
        return res
    except ReadOnlyViewError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (SQLSyntaxError, IntegrityConstraintError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/sql/compare-optimizers")
def compare_optimizers(req: SqlRequest):
    eng = get_db()
    results = {}
    for opt_mode in ("RBO", "CBO"):
        try:
            r = eng.execute(
                req.sql,
                join_strategy=req.join_strategy,
                view_mode=req.view_mode,
                optimizer_mode=opt_mode,
            )
            results[opt_mode] = {
                "elapsed_ms": r["elapsed_ms"],
                "row_count": r["row_count"],
                "rows_scanned": r["rows_scanned"],
                "explain_plan": r.get("explain_plan"),
                "cbo_meta": r.get("cbo_meta"),
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return results


@app.post("/api/sql/compare-joins")
def compare_joins(req: SqlRequest):
    eng = get_db()
    results = {}
    for strat in ("HASH", "MERGE", "NL"):
        try:
            r = eng.execute(req.sql, join_strategy=strat, view_mode=req.view_mode)
            results[strat] = {
                "elapsed_ms": r["elapsed_ms"],
                "row_count": r["row_count"],
                "rows_scanned": r["rows_scanned"],
                "join_stats": r.get("join_stats", []),
                "explain_plan": r.get("explain_plan"),
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return results


@app.post("/api/sql/compare-views")
def compare_views(req: SqlRequest):
    eng = get_db()
    results = {}
    for vmode in ("RESOLUTION", "MATERIALIZATION"):
        try:
            r = eng.execute(req.sql, join_strategy=req.join_strategy, view_mode=vmode)
            results[vmode] = {
                "elapsed_ms": r["elapsed_ms"],
                "row_count": r["row_count"],
                "rows_scanned": r["rows_scanned"],
                "explain_plan": r.get("explain_plan"),
                "rows": r["rows"],
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return results


# --- GIS 空间分析接口 ---
@app.get("/api/gis/overview")
def gis_overview():
    eng = get_db()
    areas_raw = eng.get_table_rows("S2_SERVICE_AREA")
    areas = []
    for a in areas_raw:
        g = SDOGeometry.from_any(a["GEOM"])
        pts = g.get_points()
        area_val = shoelace_area(pts)
        cx, cy = polygon_centroid(pts)
        areas.append(
            {
                **a,
                "rings": pts,
                "shoelace_area": round(area_val, 6),
                "centroid": [round(cx, 6), round(cy, 6)],
            }
        )
    companies = eng.get_table_rows("S2_OPC_COMPANY")
    customers = eng.get_table_rows("S2_CUSTOMER")
    products = eng.get_table_rows("S2_AI_PRODUCT")
    orders = eng.get_table_rows("S2_AI_ORDER")
    return {
        "areas": areas,
        "companies": companies,
        "customers": customers,
        "products": products,
        "orders": orders,
    }


@app.post("/api/gis/knn")
def gis_knn(req: KnnRequest):
    eng = get_db()
    hits = eng.knn_companies(req.lon, req.lat, k=req.k)
    return {"target": [req.lon, req.lat], "k": req.k, "results": hits}


@app.post("/api/gis/buffer")
def gis_buffer(req: BufferRequest):
    eng = get_db()
    return eng.buffer_analysis(req.lon, req.lat, req.radius)


@app.get("/api/gis/convex-hull")
def gis_convex_hull():
    eng = get_db()
    return {"areas": eng.area_convex_hulls()}


@app.get("/api/gis/audit-orders")
def gis_audit_orders():
    eng = get_db()
    return eng.audit_cross_area_orders()


@app.post("/api/gis/dbscan")
def gis_dbscan(req: DbscanRequest):
    eng = get_db()
    customers = eng.get_table_rows("S2_CUSTOMER")
    pts = [SDOGeometry.from_any(c["GEOM"]).get_points()[0] for c in customers]
    res = dbscan_cluster(pts, eps=req.eps, min_pts=req.min_pts, metric=req.metric)
    res["points"] = [
        {"customer_id": c["CUSTOMER_ID"], "customer_name": c["CUSTOMER_NAME"], "coord": list(pts[i]), "label": res["labels"][i]}
        for i, c in enumerate(customers)
    ]
    return res


@app.post("/api/gis/kmeans")
def gis_kmeans(req: KmeansRequest):
    eng = get_db()
    customers = eng.get_table_rows("S2_CUSTOMER")
    pts = [SDOGeometry.from_any(c["GEOM"]).get_points()[0] for c in customers]
    res = kmeans_plus_plus(pts, k=req.k)
    res["points"] = [
        {"customer_id": c["CUSTOMER_ID"], "customer_name": c["CUSTOMER_NAME"], "coord": list(pts[i]), "label": res["labels"][i]}
        for i, c in enumerate(customers)
    ]
    return res


@app.get("/api/gis/voronoi")
def gis_voronoi():
    eng = get_db()
    companies = eng.get_table_rows("S2_OPC_COMPANY")
    sites = [SDOGeometry.from_any(c["GEOM"]).get_points()[0] for c in companies]
    bounds = BoundingBox(113.50, 29.90, 115.00, 31.00)
    cells = voronoi_cells(sites, bounds, srid=4326)
    return {
        "algorithm": "VORONOI-HALF-PLANE",
        "site_count": len(sites),
        "cells": [
            {
                "company_id": companies[i]["COMPANY_ID"],
                "company_name": companies[i]["COMPANY_NAME"],
                "site": list(sites[i]),
                "polygon": [[round(x, 6), round(y, 6)] for x, y in cells[i].get_points()],
            }
            for i in range(len(cells))
        ],
    }


@app.get("/api/gis/delaunay")
def gis_delaunay():
    eng = get_db()
    companies = eng.get_table_rows("S2_OPC_COMPANY")
    pts = [SDOGeometry.from_any(c["GEOM"]).get_points()[0] for c in companies]
    res = delaunay_triangulation(pts)
    res["nodes"] = [
        {"index": i, "company_id": companies[i]["COMPANY_ID"], "company_name": companies[i]["COMPANY_NAME"], "coord": list(pts[i])}
        for i in range(len(companies))
    ]
    return res


@app.post("/api/gis/shortest-path")
def gis_shortest_path(req: ShortestPathRequest):
    eng = get_db()
    companies = eng.get_table_rows("S2_OPC_COMPANY")
    pts = [SDOGeometry.from_any(c["GEOM"]).get_points()[0] for c in companies]
    del_res = delaunay_triangulation(pts)
    goal = req.goal_idx if req.goal_idx >= 0 else len(pts) - 1
    res = shortest_path_compare(pts, del_res["edges"], req.start_idx, goal, metric=req.metric)
    res["nodes"] = [
        {"index": i, "company_id": companies[i]["COMPANY_ID"], "company_name": companies[i]["COMPANY_NAME"], "coord": list(pts[i])}
        for i in range(len(companies))
    ]
    return res
