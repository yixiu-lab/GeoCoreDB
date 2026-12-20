"""GeoCoreDB 空间引擎：SDOGeometry 与自主计算几何算法库。"""

from geocoredb.spatial.sdo_geometry import SDOGeometry, BoundingBox
from geocoredb.spatial.gis_algorithms import (
    andrew_convex_hull,
    geometries_intersect,
    geometry_distance,
    point_in_polygon,
    polygon_centroid,
    sdo_area,
    sdo_centroid,
    sdo_contains,
    sdo_convex_hull,
    sdo_distance,
    sdo_intersects,
    sdo_relate,
    sdo_within_distance,
    shoelace_area,
)

__all__ = [
    "SDOGeometry",
    "BoundingBox",
    "point_in_polygon",
    "geometries_intersect",
    "geometry_distance",
    "shoelace_area",
    "polygon_centroid",
    "andrew_convex_hull",
    "sdo_contains",
    "sdo_relate",
    "sdo_intersects",
    "sdo_within_distance",
    "sdo_distance",
    "sdo_area",
    "sdo_centroid",
    "sdo_convex_hull",
]
