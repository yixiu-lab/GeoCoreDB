"""模仿 Oracle Spatial 的 SDOGeometry 数据结构及 WKT/GeoJSON/二进制编解码。"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class BoundingBox:
    """二维最小外包矩形 (MBR)。"""

    min_x: float
    min_y: float
    max_x: float
    max_y: float

    def intersects(self, other: BoundingBox) -> bool:
        return not (
            self.max_x < other.min_x
            or other.max_x < self.min_x
            or self.max_y < other.min_y
            or other.max_y < self.min_y
        )

    def contains_point(self, x: float, y: float) -> bool:
        return self.min_x <= x <= self.max_x and self.min_y <= y <= self.max_y

    def area(self) -> float:
        return max(0.0, self.max_x - self.min_x) * max(0.0, self.max_y - self.min_y)

    def union(self, other: BoundingBox) -> BoundingBox:
        return BoundingBox(
            min(self.min_x, other.min_x),
            min(self.min_y, other.min_y),
            max(self.max_x, other.max_x),
            max(self.max_y, other.max_y),
        )

    def mindist_to_point(self, px: float, py: float) -> float:
        """计算点到 MBR 的最小欧氏距离（用于 R-Tree 分支限界 KNN 搜索）。"""
        dx = 0.0
        if px < self.min_x:
            dx = self.min_x - px
        elif px > self.max_x:
            dx = px - self.max_x
        dy = 0.0
        if py < self.min_y:
            dy = self.min_y - py
        elif py > self.max_y:
            dy = py - self.max_y
        return (dx * dx + dy * dy) ** 0.5


class SDOGeometry:
    """Oracle Spatial SDO_GEOMETRY 兼容封装（支持 2001 点、2002 线、2003 面）。"""

    def __init__(
        self,
        sdo_gtype: int,
        sdo_srid: Optional[int] = 4326,
        sdo_point: Optional[Tuple[float, float, Optional[float]]] = None,
        sdo_elem_info: Optional[List[int]] = None,
        sdo_ordinates: Optional[List[float]] = None,
    ):
        self.sdo_gtype = int(sdo_gtype)
        self.sdo_srid = int(sdo_srid) if sdo_srid is not None else 4326
        self.sdo_point = tuple(sdo_point) if sdo_point is not None else None
        self.sdo_elem_info = list(sdo_elem_info) if sdo_elem_info is not None else None
        self.sdo_ordinates = (
            [float(x) for x in sdo_ordinates] if sdo_ordinates is not None else None
        )

    @classmethod
    def point(cls, x: float, y: float, srid: int = 4326) -> SDOGeometry:
        return cls(2001, srid, (float(x), float(y), None), None, None)

    @classmethod
    def linestring(cls, coords: List[Tuple[float, float]], srid: int = 4326) -> SDOGeometry:
        flat: List[float] = []
        for x, y in coords:
            flat.extend([float(x), float(y)])
        return cls(2002, srid, None, [1, 2, 1], flat)

    @classmethod
    def polygon(cls, ring: List[Tuple[float, float]], srid: int = 4326) -> SDOGeometry:
        pts = [(float(x), float(y)) for x, y in ring]
        if pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        flat: List[float] = []
        for x, y in pts:
            flat.extend([x, y])
        return cls(2003, srid, None, [1, 1003, 1], flat)

    def get_points(self) -> List[Tuple[float, float]]:
        """提取所有二维坐标点列表。"""
        if self.sdo_gtype == 2001 and self.sdo_point is not None:
            return [(float(self.sdo_point[0]), float(self.sdo_point[1]))]
        if self.sdo_ordinates:
            pts: List[Tuple[float, float]] = []
            for i in range(0, len(self.sdo_ordinates) - 1, 2):
                pts.append((float(self.sdo_ordinates[i]), float(self.sdo_ordinates[i + 1])))
            return pts
        return []

    def get_rings(self):
        """Decode linear exterior/interior rings (Oracle 1003/2003)."""
        if self.sdo_gtype != 2003:
            raise ValueError("Ring extraction requires a polygon")
        info, ords = self.sdo_elem_info or [1, 1003, 1], self.sdo_ordinates or []
        if len(info) % 3:
            raise ValueError("Invalid SDO_ELEM_INFO")
        rings = []
        for i in range(0, len(info), 3):
            offset, etype, interpretation = info[i : i + 3]
            if etype != (1003 if i == 0 else 2003) or interpretation != 1:
                raise ValueError("Only one linear exterior ring with linear holes is supported")
            end = info[i + 3] - 1 if i + 3 < len(info) else len(ords)
            if (
                offset < 1
                or offset % 2 != 1
                or end <= offset
                or end > len(ords)
                or (end - offset + 1) % 2
            ):
                raise ValueError("Invalid polygon ring offset")
            ring = [(ords[j], ords[j + 1]) for j in range(offset - 1, end, 2)]
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Polygon rings must be closed and contain four coordinates")
            rings.append(ring)
        return rings

    def mbr(self) -> BoundingBox:
        """计算几何体的最小外包矩形。"""
        pts = self.get_points()
        if not pts:
            return BoundingBox(0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return BoundingBox(min(xs), min(ys), max(xs), max(ys))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "__type__": "SDO_GEOMETRY",
            "sdo_gtype": self.sdo_gtype,
            "sdo_srid": self.sdo_srid,
            "sdo_point": list(self.sdo_point) if self.sdo_point is not None else None,
            "sdo_elem_info": self.sdo_elem_info,
            "sdo_ordinates": self.sdo_ordinates,
        }

    @classmethod
    def from_any(cls, obj: Any) -> SDOGeometry:
        if isinstance(obj, cls):
            return obj
        if isinstance(obj, dict):
            if "sdo_gtype" in obj:
                pt = tuple(obj["sdo_point"]) if obj.get("sdo_point") is not None else None
                return cls(
                    obj["sdo_gtype"],
                    obj.get("sdo_srid", 4326),
                    pt,
                    obj.get("sdo_elem_info"),
                    obj.get("sdo_ordinates"),
                )
            if "type" in obj and "coordinates" in obj:
                return cls.from_geojson(obj)
        if isinstance(obj, str):
            return cls.from_wkt(obj)
        raise ValueError(f"无法将 {type(obj)} 解析为 SDOGeometry")

    def to_wkt(self) -> str:
        pts = self.get_points()
        if self.sdo_gtype == 2001 and pts:
            return f"POINT ({pts[0][0]} {pts[0][1]})"
        if self.sdo_gtype == 2002:
            coord_str = ", ".join(f"{x} {y}" for x, y in pts)
            return f"LINESTRING ({coord_str})"
        if self.sdo_gtype == 2003:
            rings = [
                "(" + ", ".join(f"{x} {y}" for x, y in ring) + ")" for ring in self.get_rings()
            ]
            return "POLYGON (" + ", ".join(rings) + ")"
        return "GEOMETRY EMPTY"

    @classmethod
    def from_wkt(cls, wkt: str, srid: int = 4326) -> SDOGeometry:
        s = wkt.strip()
        m_pt = re.match(r"^POINT\s*\(\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\)$", s, re.I)
        if m_pt:
            return cls.point(float(m_pt.group(1)), float(m_pt.group(2)), srid=srid)
        m_line = re.match(r"^LINESTRING\s*\((.+)\)$", s, re.I)
        if m_line:
            pts = [
                tuple(map(float, pair.strip().split()[:2])) for pair in m_line.group(1).split(",")
            ]
            return cls.linestring([(p[0], p[1]) for p in pts], srid=srid)
        m_poly = re.match(r"^POLYGON\s*\(\((.+)\)\)$", s, re.I)
        if m_poly:
            rings = re.split(r"\)\s*,\s*\(", m_poly.group(1))
            coordinates = [
                [tuple(map(float, pair.strip().split()[:2])) for pair in ring.split(",")]
                for ring in rings
            ]
            return cls.from_geojson({"type": "Polygon", "coordinates": coordinates}, srid=srid)
        raise ValueError(f"不支持的 WKT 格式: {wkt}")

    def to_geojson(self) -> Dict[str, Any]:
        pts = self.get_points()
        if self.sdo_gtype == 2001 and pts:
            return {"type": "Point", "coordinates": [pts[0][0], pts[0][1]]}
        if self.sdo_gtype == 2002:
            return {"type": "LineString", "coordinates": [[x, y] for x, y in pts]}
        if self.sdo_gtype == 2003:
            return {
                "type": "Polygon",
                "coordinates": [[[x, y] for x, y in ring] for ring in self.get_rings()],
            }
        return {"type": "GeometryCollection", "geometries": []}

    @classmethod
    def from_geojson(cls, gj: Dict[str, Any], srid: int = 4326) -> SDOGeometry:
        gtype = gj.get("type", "").upper()
        coords = gj.get("coordinates", [])
        if gtype == "POINT":
            return cls.point(coords[0], coords[1], srid=srid)
        if gtype == "LINESTRING":
            return cls.linestring([(c[0], c[1]) for c in coords], srid=srid)
        if gtype == "POLYGON":
            flat, info = [], []
            for i, ring in enumerate(coords):
                pts = [(float(c[0]), float(c[1])) for c in ring]
                if len(pts) < 3:
                    raise ValueError("Polygon ring needs three vertices")
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                info.extend([len(flat) + 1, 1003 if i == 0 else 2003, 1])
                for point in pts:
                    flat.extend(point)
            return cls(2003, srid, None, info, flat)
        raise ValueError(f"不支持的 GeoJSON 类型: {gtype}")

    def to_bytes(self) -> bytes:
        """二进制紧凑序列化，便于底层页存储与字节流交换。"""
        has_pt = 1 if self.sdo_point is not None else 0
        elem = self.sdo_elem_info or []
        ords = self.sdo_ordinates or []
        header = struct.pack(
            "<II B H H", self.sdo_gtype, self.sdo_srid, has_pt, len(elem), len(ords)
        )
        parts = [header]
        if has_pt and self.sdo_point is not None:
            z = (
                float(self.sdo_point[2])
                if len(self.sdo_point) > 2 and self.sdo_point[2] is not None
                else 0.0
            )
            parts.append(struct.pack("<ddd", float(self.sdo_point[0]), float(self.sdo_point[1]), z))
        if elem:
            parts.append(struct.pack(f"<{len(elem)}i", *elem))
        if ords:
            parts.append(struct.pack(f"<{len(ords)}d", *ords))
        return b"".join(parts)

    @classmethod
    def from_bytes(cls, data: bytes) -> SDOGeometry:
        gtype, srid, has_pt, n_elem, n_ords = struct.unpack_from("<II B H H", data, 0)
        offset = struct.calcsize("<II B H H")
        pt = None
        if has_pt:
            x, y, z = struct.unpack_from("<ddd", data, offset)
            offset += 24
            pt = (x, y, None if z == 0.0 else z)
        elem = None
        if n_elem > 0:
            elem = list(struct.unpack_from(f"<{n_elem}i", data, offset))
            offset += 4 * n_elem
        ords = None
        if n_ords > 0:
            ords = list(struct.unpack_from(f"<{n_ords}d", data, offset))
        return cls(gtype, srid, pt, elem, ords)

    def __repr__(self) -> str:
        return f"SDOGeometry(gtype={self.sdo_gtype}, srid={self.sdo_srid}, wkt={self.to_wkt()})"
