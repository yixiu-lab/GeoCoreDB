"""Reproducible spatial packing comparison; counts are independent of timing noise."""

from time import perf_counter
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.spatial.sdo_geometry import SDOGeometry, BoundingBox
from geocoredb.spatial.gis_algorithms import geometries_intersect


def compare_rtree_builds(items, windows, max_entries=8):
    """Same inputs/windows for quadratic insertion and STR; verify identical results.

    Candidate pruning is inherently identical for correct MBR filters. Node and
    entry visits, rather than candidate ratio, reveal the packing differences.
    """
    items, windows = list(items), list(windows)
    reference = []
    exact_hits = 0
    for window in windows:
        box = window if isinstance(window, BoundingBox) else SDOGeometry.from_any(window).mbr()
        polygon = SDOGeometry.polygon(
            [
                (box.min_x, box.min_y),
                (box.max_x, box.min_y),
                (box.max_x, box.max_y),
                (box.min_x, box.max_y),
            ]
        )
        candidates = {
            rid for geom, rid in items if SDOGeometry.from_any(geom).mbr().intersects(box)
        }
        exact = {
            rid for geom, rid in items if geometries_intersect(SDOGeometry.from_any(geom), polygon)
        }
        if not exact <= candidates:
            raise AssertionError("MBR filtering lost an exact match")
        reference.append(candidates)
        exact_hits += len(exact)
    report, baseline = {}, None
    for strategy in ("quadratic", "str", "rstar"):
        tree = RTreeIndex(
            max_entries=max_entries, strategy="rstar" if strategy == "rstar" else "quadratic"
        )
        started = perf_counter()
        if strategy == "str":
            tree.bulk_load(items)
        else:
            for geometry, rid in items:
                tree.insert(geometry, rid)
        elapsed = perf_counter() - started
        tree.validate()
        started = perf_counter()
        results = [tree.range_query(window) for window in windows]
        query_seconds = perf_counter() - started
        identities = [set(hits) for hits, _ in results]
        if identities != reference:
            raise AssertionError("R-tree result differs from independent full MBR scan")
        if baseline is not None and identities != baseline:
            raise AssertionError("R-tree construction strategies disagree")
        baseline = identities
        total = sum(stats["tested_leaf_entries"] for _, stats in results)
        report[strategy] = {
            "records": tree.size,
            "queries": len(windows),
            "build_seconds": elapsed,
            "query_seconds": query_seconds,
            "split_count": tree.split_count,
            "reinsert_count": tree.reinsert_count,
            "reinsert_events": tree.reinsert_events,
            "reinsertions_by_level": tree.reinsertions_by_level,
            "visited_nodes": sum(stats["visited_nodes"] for _, stats in results),
            "tested_entries": sum(stats["tested_entries"] for _, stats in results),
            "tested_leaf_entries": total,
            "leaf_scan_avoidance": 1.0 - total / max(1, tree.size * len(windows)),
            "candidates": sum(stats["candidates"] for _, stats in results),
            "exact_hits": exact_hits,
            "candidate_false_positive_rate": (
                1 - exact_hits / max(1, sum(stats["candidates"] for _, stats in results))
                if any(stats["candidates"] for _, stats in results)
                else 0
            ),
            "candidate_pruning_rate": 1
            - sum(len(hits) for hits, _ in results) / max(1, len(items) * len(windows)),
            "branch_pruning_rate": sum(stats["pruned_internal_entries"] for _, stats in results)
            / max(1, sum(stats["tested_internal_entries"] for _, stats in results)),
        }
    return report
