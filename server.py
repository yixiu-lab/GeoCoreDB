"""GeoCoreDB FastAPI 服务：完整映射 22 张表 CRUD、SQL/算法实验室与 GIS 空间分析接口。"""

from __future__ import annotations

import os
import json
from threading import RLock
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from geocoredb.query.runtime import GeoCoreDB
from geocoredb.query.workbench import WORKFLOWS, foreign_options, transition, validate_ring, export_csv, find_row
from geocoredb.query.parser import SQLSyntaxError
from geocoredb.query.view_engine import ReadOnlyViewError
from geocoredb.spatial.analytics import (
    dbscan_cluster,
    delaunay_triangulation,
    kmeans_plus_plus,
    shortest_path_compare,
)
from geocoredb.spatial.gis_algorithms import polygon_centroid, shoelace_area, voronoi_cells, sdo_buffer
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry
from geocoredb.storage.catalog import IntegrityConstraintError
from geocoredb.index.replay import capture

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("GEOCOREDB_PATH", os.path.join(ROOT_DIR, "geocore_framework.gcdb"))

db: Optional[GeoCoreDB] = None
service_lock = RLock()


def get_db() -> GeoCoreDB:
    with service_lock:
        return _get_db_unlocked()


def _get_db_unlocked() -> GeoCoreDB:
    global db
    if db is None:
        db = GeoCoreDB(
            db_path=DB_PATH,
            buffer_pool_capacity=128,
            buffer_policy="LRU-K",
            rtree_strategy="RSTAR",
        )
        if not db.catalog.tables:
            for script in ("oracle_schema.sql", "xiu_platform_schema.sql"):
                db.execute_script_file(os.path.join(ROOT_DIR, script), execute_dml=False, execute_select=False)
            db.buffer_pool.flush_all()
    return db


@asynccontextmanager
async def lifespan(app: FastAPI):
    global db
    get_db()
    try:
        yield
    finally:
        if db is not None:
            db.close()
            db = None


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
    optimizer_mode: str = "CBO"


class DbscanRequest(BaseModel):
    eps: float = Field(default=0.12, gt=0, allow_inf_nan=False)
    min_pts: int = Field(default=3, ge=1)
    metric: str = "euclidean"


class KmeansRequest(BaseModel):
    k: int = Field(default=4, ge=1)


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
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    radius: float = Field(default=0.08, gt=0, allow_inf_nan=False)


class KnnRequest(BaseModel):
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    k: int = Field(default=3, ge=1)


@app.get("/")
def serve_index():
    index_path = os.path.join(ROOT_DIR, "static", "index.html")
    if not os.path.exists(index_path):
        return {"message": "GeoCoreDB API is running. static/index.html not found."}
    return FileResponse(index_path)


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/api/indexes/replay")
def index_replay():
    eng = get_db()
    rows = eng.get_table_rows("S2_OPC_COMPANY")
    return capture(rows)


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
        "demo": os.path.basename(DB_PATH) == "wuhan_demo.gcdb",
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
            "foreign_keys": [vars(fk) for fk in schema.foreign_keys],
            "unique_constraints": [vars(uq) for uq in schema.unique_constraints],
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
        rid = insert_business_row(eng, t_key, data)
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
        updated = update_business_row(eng, t_key, req.pk, req.updates)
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
    if req.radius <= 0:
        raise HTTPException(status_code=422, detail="半径必须大于零")
    result = eng.buffer_analysis(req.lon, req.lat, req.radius)
    result["geometry"] = sdo_buffer(SDOGeometry.point(req.lon, req.lat, srid=0), req.radius).to_geojson()
    result["distance_unit"] = "degree (planar display buffer; not a metre/geodesic buffer)"
    return result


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
    if not pts:
        raise HTTPException(status_code=422, detail="暂无企业点位，请先新增空间要素")
    if req.start_idx < 0 or req.start_idx >= len(pts) or req.goal_idx >= len(pts):
        raise HTTPException(status_code=422, detail="起终点索引超出范围")
    del_res = delaunay_triangulation(pts)
    goal = req.goal_idx if req.goal_idx >= 0 else len(pts) - 1
    res = shortest_path_compare(pts, del_res["edges"], req.start_idx, goal, metric=req.metric)
    res["nodes"] = [
        {"index": i, "company_id": companies[i]["COMPANY_ID"], "company_name": companies[i]["COMPANY_NAME"], "coord": list(pts[i])}
        for i in range(len(companies))
    ]
    return res


# --- B workbench APIs ---
class PolygonRequest(BaseModel):
    area_id: int
    area_name: str
    area_level: str = "城区"
    points: List[List[float]]


class TransitionRequest(BaseModel):
    pk: Dict[str, Any]
    target: str
    expected: str


class ExportRequest(BaseModel):
    features: List[Dict[str, Any]]
    format: str = "geojson"


@app.get("/api/workflows")
def workflows():
    return {table: {"column": col, "transitions": graph} for table, (col, graph) in WORKFLOWS.items()}


@app.get("/api/tables/{table_name}/foreign-options")
def table_foreign_options(table_name: str):
    eng = get_db()
    table = table_name.upper()
    if table not in eng.catalog.tables:
        raise HTTPException(status_code=404, detail="表不存在")
    with service_lock, eng._lock:
        return foreign_options(eng, table)


@app.post("/api/workflows/{table_name}/transition")
def workflow_transition(table_name: str, req: TransitionRequest):
    eng = get_db()
    try:
        with service_lock, eng._lock:
            return transition(eng, table_name.upper(), req.pk, req.target, req.expected)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/api/gis/service-areas")
def create_service_area(req: PolygonRequest):
    try:
        ring = validate_ring(req.points)
        if not req.area_name.strip():
            raise ValueError("片区名称不可为空")
        eng = get_db()
        with service_lock, eng._lock:
            data = {"AREA_ID": req.area_id, "AREA_NAME": req.area_name.strip(), "AREA_LEVEL": req.area_level,
                    "GEOM": SDOGeometry.polygon(ring, srid=4326).to_dict()}
            rid = eng.insert_row("S2_SERVICE_AREA", data)
            eng.buffer_pool.flush_all()
        return {"ok": True, "rid": rid, "data": data}
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/gis/order-heatmap")
def order_heatmap():
    eng = get_db()
    with service_lock, eng._lock:
        customers = {r["CUSTOMER_ID"]: r for r in eng.get_table_rows("S2_CUSTOMER")}
        totals = {}
        for order in eng.get_table_rows("S2_AI_ORDER"):
            cid = order["CUSTOMER_ID"]
            total, count = totals.get(cid, (0.0, 0))
            totals[cid] = (total + float(order.get("AMOUNT") or 0), count + 1)
        points = []
        for cid, (amount, count) in totals.items():
            customer = customers.get(cid)
            if customer and customer.get("GEOM"):
                coord = SDOGeometry.from_any(customer["GEOM"]).get_points()[0]
                points.append({"customer_id": cid, "customer_name": customer["CUSTOMER_NAME"], "coord": coord,
                               "amount": round(amount, 2), "order_count": count})
    peak = max((p["amount"] for p in points), default=0)
    for p in points:
        p["weight"] = p["amount"] / peak if peak else 0
    return {"points": points, "max_amount": peak, "total_amount": round(sum(p["amount"] for p in points),2),
            "algorithm": "GROUP BY customer + sum(amount); normalized radial kernel on canvas"}


@app.post("/api/gis/export")
def export_analysis(req: ExportRequest):
    if req.format not in ("geojson", "csv"):
        raise HTTPException(status_code=400, detail="format 必须为 geojson 或 csv")
    for feature in req.features:
        if feature.get("type") != "Feature" or not isinstance(feature.get("properties", {}), dict):
            raise HTTPException(status_code=400, detail="需要 GeoJSON Feature 列表")
    if req.format == "csv":
        return Response(export_csv(req.features), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="analysis.csv"'})
    return Response(json.dumps({"type": "FeatureCollection", "features": req.features}, ensure_ascii=False, allow_nan=False),
                    media_type="application/geo+json", headers={"Content-Disposition": 'attachment; filename="analysis.geojson"'})



def insert_business_row(eng, table, data):
    with service_lock, eng._lock:
        if table != "XIU_VALIDATION_RECORD" or data.get("VALIDATION_RESULT") != "通过":
            return eng.insert_row(table, data)
        staged = dict(data, VALIDATION_RESULT="需修改")
        rid = eng.insert_row(table, staged)
        pk = {"VALIDATION_ID": data["VALIDATION_ID"]}
        try:
            transition(eng, table, pk, "通过", "需修改")
        except Exception:
            eng.delete_row_by_pk(table, pk)
            raise
        return rid


def update_business_row(eng, table, pk, updates):
    updates = {k.upper(): v for k,v in updates.items()}
    with service_lock, eng._lock:
        old = find_row(eng, table, pk)
        if old is None:
            raise ValueError("记录不存在")
        if table != "XIU_VALIDATION_RECORD" or updates.get("VALIDATION_RESULT") != "通过" or old["VALIDATION_RESULT"] == "通过":
            return eng.update_row_by_pk(table, pk, updates)
        try:
            other = {k:v for k,v in updates.items() if k != "VALIDATION_RESULT"}
            if other:
                eng.update_row_by_pk(table, pk, other)
            transition(eng, table, pk, "通过", old["VALIDATION_RESULT"])
        except Exception:
            eng.update_row_by_pk(table, pk, old)
            raise
        return find_row(eng, table, pk)
