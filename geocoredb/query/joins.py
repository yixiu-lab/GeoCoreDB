"""三合一连接执行器：Hash Join、Sort-Merge Join、Nested Loop Join（含索引嵌套循环）。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple


def _merge_rows(left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(left)
    merged.update(right)
    return merged


def hash_join(
    left_rows: List[Dict[str, Any]],
    right_rows: List[Dict[str, Any]],
    left_key_fn: Callable[[Dict[str, Any]], Any],
    right_key_fn: Callable[[Dict[str, Any]], Any],
    join_type: str = "INNER",
    extra_pred: Optional[Callable[[Dict[str, Any]], bool]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Hash Join 算子：小表构建哈希表，大表探测。"""
    comparisons = 0
    out: List[Dict[str, Any]] = []

    if join_type == "LEFT":
        # LEFT JOIN 固定对右表建哈希表以保留左表未匹配行
        hash_table: Dict[Any, List[Dict[str, Any]]] = {}
        for r in right_rows:
            k = right_key_fn(r)
            if k is not None:
                hash_table.setdefault(k, []).append(r)
        for lrow in left_rows:
            lk = left_key_fn(lrow)
            matches = hash_table.get(lk, []) if lk is not None else []
            matched_any = False
            for rrow in matches:
                comparisons += 1
                merged = _merge_rows(lrow, rrow)
                if extra_pred is None or extra_pred(merged):
                    out.append(merged)
                    matched_any = True
            if not matched_any:
                out.append(dict(lrow))
        return out, {"strategy": "HASH", "comparisons": comparisons, "build_side": "right"}

    # INNER JOIN：自动选择较小表作为 Build 端
    build_left = len(left_rows) <= len(right_rows)
    if build_left:
        ht: Dict[Any, List[Dict[str, Any]]] = {}
        for lrow in left_rows:
            lk = left_key_fn(lrow)
            if lk is not None:
                ht.setdefault(lk, []).append(lrow)
        for rrow in right_rows:
            rk = right_key_fn(rrow)
            for lrow in ht.get(rk, []) if rk is not None else []:
                comparisons += 1
                merged = _merge_rows(lrow, rrow)
                if extra_pred is None or extra_pred(merged):
                    out.append(merged)
        return out, {"strategy": "HASH", "comparisons": comparisons, "build_side": "left"}

    ht_r: Dict[Any, List[Dict[str, Any]]] = {}
    for rrow in right_rows:
        rk = right_key_fn(rrow)
        if rk is not None:
            ht_r.setdefault(rk, []).append(rrow)
    for lrow in left_rows:
        lk = left_key_fn(lrow)
        for rrow in ht_r.get(lk, []) if lk is not None else []:
            comparisons += 1
            merged = _merge_rows(lrow, rrow)
            if extra_pred is None or extra_pred(merged):
                out.append(merged)
    return out, {"strategy": "HASH", "comparisons": comparisons, "build_side": "right"}


def sort_merge_join(
    left_rows: List[Dict[str, Any]],
    right_rows: List[Dict[str, Any]],
    left_key_fn: Callable[[Dict[str, Any]], Any],
    right_key_fn: Callable[[Dict[str, Any]], Any],
    join_type: str = "INNER",
    extra_pred: Optional[Callable[[Dict[str, Any]], bool]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Sort-Merge Join 算子：双端排序 + 双指针归并匹配。"""
    comparisons = 0
    out: List[Dict[str, Any]] = []

    l_sorted = sorted(
        [(left_key_fn(r), idx, r) for idx, r in enumerate(left_rows) if left_key_fn(r) is not None],
        key=lambda x: x[0],
    )
    r_sorted = sorted(
        [(right_key_fn(r), idx, r) for idx, r in enumerate(right_rows) if right_key_fn(r) is not None],
        key=lambda x: x[0],
    )

    matched_left_ids = set()
    i, j = 0, 0
    while i < len(l_sorted) and j < len(r_sorted):
        lk = l_sorted[i][0]
        rk = r_sorted[j][0]
        comparisons += 1
        if lk < rk:
            i += 1
        elif lk > rk:
            j += 1
        else:
            # 找到相等键组
            i_end = i + 1
            while i_end < len(l_sorted) and l_sorted[i_end][0] == lk:
                i_end += 1
            j_end = j + 1
            while j_end < len(r_sorted) and r_sorted[j_end][0] == rk:
                j_end += 1
            for ii in range(i, i_end):
                for jj in range(j, j_end):
                    merged = _merge_rows(l_sorted[ii][2], r_sorted[jj][2])
                    if extra_pred is None or extra_pred(merged):
                        out.append(merged)
                        matched_left_ids.add(l_sorted[ii][1])
            i = i_end
            j = j_end

    if join_type == "LEFT":
        for idx, lrow in enumerate(left_rows):
            if idx not in matched_left_ids:
                out.append(dict(lrow))

    return out, {"strategy": "MERGE", "comparisons": comparisons}


def nested_loop_join(
    left_rows: List[Dict[str, Any]],
    right_rows: List[Dict[str, Any]],
    pred_fn: Callable[[Dict[str, Any]], bool],
    join_type: str = "INNER",
    left_key_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    right_key_map: Optional[Dict[Any, List[Dict[str, Any]]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Nested Loop Join 算子（当提供索引键映射时自动退化/升级为 Index Nested Loop Join）。"""
    comparisons = 0
    out: List[Dict[str, Any]] = []
    used_index = right_key_map is not None and left_key_fn is not None

    for lrow in left_rows:
        matched = False
        if used_index and left_key_fn is not None and right_key_map is not None:
            lk = left_key_fn(lrow)
            candidates = right_key_map.get(lk, []) if lk is not None else []
        else:
            candidates = right_rows

        for rrow in candidates:
            comparisons += 1
            merged = _merge_rows(lrow, rrow)
            if pred_fn(merged):
                out.append(merged)
                matched = True
        if join_type == "LEFT" and not matched:
            out.append(dict(lrow))

    return out, {
        "strategy": "INDEX_NL" if used_index else "NL",
        "comparisons": comparisons,
    }


def execute_join(
    left_rows: List[Dict[str, Any]],
    right_rows: List[Dict[str, Any]],
    pred_fn: Callable[[Dict[str, Any]], bool],
    strategy: str = "AUTO",
    join_type: str = "INNER",
    left_key_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    right_key_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    extra_pred: Optional[Callable[[Dict[str, Any]], bool]] = None,
    right_key_map: Optional[Dict[Any, List[Dict[str, Any]]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """统一连接调度入口：AUTO / HASH / MERGE / NL。"""
    strat = strategy.upper()
    if strat == "AUTO":
        strat = "HASH" if (left_key_fn is not None and right_key_fn is not None) else "NL"

    if strat == "HASH" and left_key_fn is not None and right_key_fn is not None:
        return hash_join(left_rows, right_rows, left_key_fn, right_key_fn, join_type, extra_pred)
    if strat == "MERGE" and left_key_fn is not None and right_key_fn is not None:
        return sort_merge_join(left_rows, right_rows, left_key_fn, right_key_fn, join_type, extra_pred)
    return nested_loop_join(
        left_rows, right_rows, pred_fn, join_type, left_key_fn, right_key_map
    )
