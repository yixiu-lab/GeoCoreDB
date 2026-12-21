"""高级空间分析与图路径算法库：DBSCAN 密度聚类、K-Means++ 选址聚类、Bowyer-Watson Delaunay 三角剖分、Dijkstra & A* 最短路径。"""

from __future__ import annotations

import heapq
import math
import random
from typing import Any, Dict, List, Optional, Tuple

from geocoredb.spatial.gis_algorithms import haversine_distance

Point2D = Tuple[float, float]


def _dist(a: Point2D, b: Point2D, metric: str = "euclidean") -> float:
    if metric == "haversine":
        return haversine_distance(a, b)
    return math.hypot(a[0] - b[0], a[1] - b[1])


def dbscan_cluster(
    points: List[Point2D],
    eps: float = 0.08,
    min_pts: int = 3,
    metric: str = "euclidean",
) -> Dict[str, Any]:
    """
    DBSCAN 空间密度聚类算法：
    发现高密度空间簇与离群噪声点（label=-1），支持平面欧氏距离或 Haversine 球面距离（米）。
    """
    n = len(points)
    labels = [-2] * n  # -2=未访问, -1=噪声, >=0=簇编号
    cluster_id = 0

    # 对平面欧氏距离构建均匀网格。eps × eps 的格子只需检查本格和周围
    # 8 格作为候选，再以精确欧氏距离复核；边界点不会因网格划分漏检。
    use_grid = (
        metric != "haversine"
        and math.isfinite(eps)
        and eps > 0
        and all(math.isfinite(x) and math.isfinite(y) for x, y in points)
    )
    grid: Dict[Tuple[int, int], List[int]] = {}
    if use_grid:
        for idx, (x, y) in enumerate(points):
            cell = (math.floor(x / eps), math.floor(y / eps))
            grid.setdefault(cell, []).append(idx)

    distance_checks = 0

    def region_query(idx: int) -> List[int]:
        nonlocal distance_checks
        p = points[idx]
        if use_grid:
            cell_x, cell_y = math.floor(p[0] / eps), math.floor(p[1] / eps)
            candidates = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    candidates.extend(grid.get((cell_x + dx, cell_y + dy), ()))
            candidates.sort()
        else:
            candidates = range(n)
        neighbors = []
        for j in candidates:
            distance_checks += 1
            if _dist(p, points[j], metric) <= eps:
                neighbors.append(j)
        return neighbors

    for i in range(n):
        if labels[i] != -2:
            continue
        neighbors = region_query(i)
        if len(neighbors) < min_pts:
            labels[i] = -1
            continue

        labels[i] = cluster_id
        queue = list(neighbors)
        queued = set(neighbors)
        q_pos = 0
        while q_pos < len(queue):
            nb = queue[q_pos]
            q_pos += 1
            if labels[nb] == -1:
                labels[nb] = cluster_id
            if labels[nb] != -2:
                continue
            labels[nb] = cluster_id
            nb_neighbors = region_query(nb)
            if len(nb_neighbors) >= min_pts:
                for neighbor in nb_neighbors:
                    if neighbor not in queued:
                        queue.append(neighbor)
                        queued.add(neighbor)
        cluster_id += 1

    clusters: Dict[int, List[int]] = {}
    noise_indices: List[int] = []
    for idx, lb in enumerate(labels):
        if lb == -1:
            noise_indices.append(idx)
        else:
            clusters.setdefault(lb, []).append(idx)

    cluster_summaries = []
    for cid, idxs in sorted(clusters.items()):
        cx = sum(points[i][0] for i in idxs) / len(idxs)
        cy = sum(points[i][1] for i in idxs) / len(idxs)
        cluster_summaries.append(
            {
                "cluster_id": cid,
                "size": len(idxs),
                "member_indices": idxs,
                "centroid": [round(cx, 6), round(cy, 6)],
            }
        )

    return {
        "algorithm": "DBSCAN",
        "eps": eps,
        "min_pts": min_pts,
        "metric": metric,
        "neighbor_search": "uniform_grid" if use_grid else "linear_scan",
        "distance_checks": distance_checks,
        "cluster_count": len(cluster_summaries),
        "noise_count": len(noise_indices),
        "labels": labels,
        "clusters": cluster_summaries,
        "noise_indices": noise_indices,
    }


def kmeans_plus_plus(
    points: List[Point2D],
    k: int = 4,
    max_iter: int = 100,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    K-Means++ 空间选址聚类：
    采用 D^2 加权概率初始化中心点 + Lloyd 迭代收敛，返回推荐站点中心与 SSE。
    """
    n = len(points)
    if n == 0:
        return {"algorithm": "K-MEANS++", "k": 0, "centers": [], "labels": [], "sse": 0.0, "iterations": 0}
    k = max(1, min(k, n))
    rng = random.Random(seed)

    # Step 1: K-Means++ 概率初始化
    centers: List[Point2D] = [points[rng.randrange(n)]]
    while len(centers) < k:
        d2 = []
        for p in points:
            min_sq = min((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 for c in centers)
            d2.append(min_sq)
        total = sum(d2)
        if total <= 1e-15:
            centers.append(points[rng.randrange(n)])
            continue
        r = rng.random() * total
        acc = 0.0
        chosen = points[-1]
        for p, w in zip(points, d2):
            acc += w
            if acc >= r:
                chosen = p
                break
        centers.append(chosen)

    # Step 2: Lloyd 迭代
    labels = [0] * n
    iterations = 0
    for it in range(1, max_iter + 1):
        iterations = it
        changed = False
        for i, p in enumerate(points):
            best_c = min(range(k), key=lambda c: (p[0] - centers[c][0]) ** 2 + (p[1] - centers[c][1]) ** 2)
            if labels[i] != best_c:
                labels[i] = best_c
                changed = True

        new_centers: List[Point2D] = []
        for c in range(k):
            members = [points[i] for i in range(n) if labels[i] == c]
            if members:
                new_centers.append(
                    (
                        sum(m[0] for m in members) / len(members),
                        sum(m[1] for m in members) / len(members),
                    )
                )
            else:
                new_centers.append(centers[c])
        centers = new_centers
        if not changed:
            break

    sse = sum(
        (points[i][0] - centers[labels[i]][0]) ** 2 + (points[i][1] - centers[labels[i]][1]) ** 2
        for i in range(n)
    )
    return {
        "algorithm": "K-MEANS++",
        "k": k,
        "iterations": iterations,
        "sse": round(sse, 6),
        "centers": [[round(c[0], 6), round(c[1], 6)] for c in centers],
        "labels": labels,
    }


def _in_circumcircle(p: Point2D, a: Point2D, b: Point2D, c: Point2D) -> bool:
    """判断点 p 是否严格落入三角形 (a, b, c) 的外接圆内部。"""
    ax, ay = a[0] - p[0], a[1] - p[1]
    bx, by = b[0] - p[0], b[1] - p[1]
    cx, cy = c[0] - p[0], c[1] - p[1]
    det = (
        (ax * ax + ay * ay) * (bx * cy - cx * by)
        - (bx * bx + by * by) * (ax * cy - cx * ay)
        + (cx * cx + cy * cy) * (ax * by - bx * ay)
    )
    # 保证 (a, b, c) 为逆时针方向
    orient = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if orient < 0:
        det = -det
    return det > 1e-12


def delaunay_triangulation(points: List[Point2D]) -> Dict[str, Any]:
    """
    Bowyer-Watson 增量 Delaunay 三角剖分算法（满足空外接圆准则，与 Voronoi 互为对偶）。
    返回三角形顶点索引列表与去重无向边列表。
    """
    n = len(points)
    if n < 3:
        edges = [[0, 1]] if n == 2 else []
        return {"algorithm": "BOWYER-WATSON-DELAUNAY", "triangles": [], "edges": edges, "triangle_count": 0, "edge_count": len(edges)}

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    dx = max(max_x - min_x, 1e-3)
    dy = max(max_y - min_y, 1e-3)
    delta = max(dx, dy) * 20.0
    mid_x = (min_x + max_x) * 0.5
    mid_y = (min_y + max_y) * 0.5

    # 构造超级三角形顶点 (索引 n, n+1, n+2)
    all_pts = list(points) + [
        (mid_x - delta, mid_y - delta),
        (mid_x + delta, mid_y - delta),
        (mid_x, mid_y + delta),
    ]
    triangles: List[Tuple[int, int, int]] = [(n, n + 1, n + 2)]

    for idx in range(n):
        p = all_pts[idx]
        bad_tris: List[Tuple[int, int, int]] = []
        for tri in triangles:
            if _in_circumcircle(p, all_pts[tri[0]], all_pts[tri[1]], all_pts[tri[2]]):
                bad_tris.append(tri)

        edge_counts: Dict[Tuple[int, int], int] = {}
        for a, b, c in bad_tris:
            for u, v in ((a, b), (b, c), (c, a)):
                key = (u, v) if u < v else (v, u)
                edge_counts[key] = edge_counts.get(key, 0) + 1

        # 仅保留外边界边（计数为 1）
        polygon_edges = [e for e, cnt in edge_counts.items() if cnt == 1]
        bad_set = set(bad_tris)
        triangles = [t for t in triangles if t not in bad_set]
        for u, v in polygon_edges:
            triangles.append((u, v, idx))

    # 剔除包含超级三角形顶点的三角形
    final_tris = [list(t) for t in triangles if t[0] < n and t[1] < n and t[2] < n]
    edge_set = set()
    for a, b, c in final_tris:
        for u, v in ((a, b), (b, c), (c, a)):
            edge_set.add((u, v) if u < v else (v, u))
    final_edges = [list(e) for e in sorted(edge_set)]

    return {
        "algorithm": "BOWYER-WATSON-DELAUNAY",
        "triangle_count": len(final_tris),
        "edge_count": len(final_edges),
        "triangles": final_tris,
        "edges": final_edges,
    }


def shortest_path_compare(
    points: List[Point2D],
    edges: List[List[int]],
    start_idx: int,
    goal_idx: int,
    metric: str = "euclidean",
) -> Dict[str, Any]:
    """
    在空间邻接图上同台运行 Dijkstra 与 A* 最短路径算法，返回路径、总距离及各自扩展节点数对比。
    """
    n = len(points)
    adj: Dict[int, List[Tuple[int, float]]] = {i: [] for i in range(n)}
    for u, v in edges:
        w = _dist(points[u], points[v], metric)
        adj[u].append((v, w))
        adj[v].append((u, w))

    def _run(use_astar: bool) -> Dict[str, Any]:
        pq: List[Tuple[float, float, int]] = [(0.0, 0.0, start_idx)]
        g_score: Dict[int, float] = {start_idx: 0.0}
        parent: Dict[int, int] = {}
        visited = set()
        expanded = 0

        while pq:
            _, cur_g, u = heapq.heappop(pq)
            if u in visited:
                continue
            visited.add(u)
            expanded += 1
            if u == goal_idx:
                break
            for v, w in adj.get(u, []):
                ng = cur_g + w
                if ng < g_score.get(v, float("inf")):
                    g_score[v] = ng
                    parent[v] = u
                    h = _dist(points[v], points[goal_idx], metric) if use_astar else 0.0
                    heapq.heappush(pq, (ng + h, ng, v))

        if goal_idx not in g_score:
            return {"found": False, "path_indices": [], "path_coords": [], "distance": None, "nodes_expanded": expanded}

        path = []
        cur = goal_idx
        while cur != start_idx:
            path.append(cur)
            cur = parent[cur]
        path.append(start_idx)
        path.reverse()
        return {
            "found": True,
            "path_indices": path,
            "path_coords": [[round(points[i][0], 6), round(points[i][1], 6)] for i in path],
            "distance": round(g_score[goal_idx], 6),
            "nodes_expanded": expanded,
        }

    res_dijkstra = _run(use_astar=False)
    res_astar = _run(use_astar=True)
    return {
        "metric": metric,
        "start_idx": start_idx,
        "goal_idx": goal_idx,
        "dijkstra": res_dijkstra,
        "astar": res_astar,
        "nodes_saved_by_astar": max(0, res_dijkstra["nodes_expanded"] - res_astar["nodes_expanded"]),
    }
