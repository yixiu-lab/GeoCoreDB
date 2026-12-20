"""Deterministic, isolated algorithm comparisons; never evicts production pages."""

import os
import random
import tempfile
import time

from geocoredb.index.benchmark import compare_rtree_builds
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry
from geocoredb.storage.buffer_pool import create_buffer_pool
from geocoredb.storage.pager import SlottedPagePager


def compare_buffers(capacity=16, seed=2026):
    if not 4 <= capacity <= 128:
        raise ValueError("capacity must be 4..128")
    rng = random.Random(seed)
    page_count = capacity * 4
    hot = max(2, capacity // 2)
    traces = {
        "hot_set": [rng.randrange(hot) for _ in range(1200)],
        "sequential": list(range(page_count)) * 12,
        "mixed_scan": sum(
            ([rng.randrange(hot) for _ in range(80)] + list(range(page_count)) for _ in range(12)),
            [],
        ),
        "skewed": rng.choices(
            range(page_count), weights=[1 / (i + 1) for i in range(page_count)], k=2400
        ),
    }
    results = []
    with tempfile.TemporaryDirectory(prefix="geocore-a-benchmark-") as tmp:
        pager = SlottedPagePager(os.path.join(tmp, "cache.gcdb"))
        try:
            pids = [pager.allocate_page() for _ in range(page_count)]
            for workload, trace in traces.items():
                for policy in ("LRU", "CLOCK", "LRU-K"):
                    pool = create_buffer_pool(pager, capacity, policy)
                    start = time.perf_counter()
                    for offset in trace:
                        page = pool.fetch_page(pids[offset])
                        pool.unpin_page(page.page_id)
                    results.append(
                        {
                            "workload": workload,
                            **pool.get_stats(),
                            "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
                        }
                    )
        finally:
            pager.close()
    return {"seed": seed, "page_count": page_count, "cold_start": True, "results": results}


def compare_spatial(seed=2026, count=1200, distribution="clustered"):
    if not 100 <= count <= 5000:
        raise ValueError("count must be 100..5000")
    rng = random.Random(seed)
    if distribution == "clustered":
        points = [(rng.gauss((i % 5) * 20, 7), rng.gauss((i % 3) * 25, 7)) for i in range(count)]
    elif distribution == "uniform":
        points = [(rng.uniform(0, 100), rng.uniform(0, 100)) for _ in range(count)]
    elif distribution == "collinear":
        points = [(100 * i / count, 50) for i in range(count)]
    elif distribution == "duplicates":
        points = [(i % 4 * 20, i % 3 * 20) for i in range(count)]
    elif distribution == "diagonal_lines":
        points = [(rng.uniform(0, 100), rng.uniform(0, 100)) for _ in range(count)]
    else:
        raise ValueError("Unknown spatial benchmark distribution")
    items = [(SDOGeometry.point(x, y, srid=3857), (i // 100, i)) for i, (x, y) in enumerate(points)]
    if distribution == "diagonal_lines":
        items = [
            (SDOGeometry.linestring([(x - 10, y - 10), (x + 10, y + 10)], srid=3857), rid)
            for (geom, rid), (x, y) in zip(items, points)
        ]
    windows = [
        BoundingBox(x, y, x + 15, y + 15)
        for x, y in [(rng.uniform(-20, 100), rng.uniform(-20, 75)) for _ in range(32)]
    ]
    return {
        "seed": seed,
        "point_count": count,
        "distribution": distribution,
        "query_count": len(windows),
        "results": compare_rtree_builds(items, windows),
    }


def main():
    """Write machine-readable measurements; no web service or real DB is used."""
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Student A reproducible buffer/R-tree experiments")
    parser.add_argument("--seeds", type=int, nargs="+", default=[2026, 17, 91])
    parser.add_argument("--count", type=int, default=1200)
    parser.add_argument("--capacity", type=int, default=16)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if len(args.seeds) > 10:
        parser.error("At most 10 seeds")
    report = {
        "buffer": [compare_buffers(args.capacity, seed) for seed in args.seeds],
        "spatial": [
            compare_spatial(seed, args.count, distribution)
            for seed in args.seeds
            for distribution in (
                "clustered",
                "uniform",
                "collinear",
                "duplicates",
                "diagonal_lines",
            )
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f'Wrote {len(report["buffer"])} buffer and {len(report["spatial"])} spatial experiments to {args.output}'
    )


if __name__ == "__main__":
    main()
