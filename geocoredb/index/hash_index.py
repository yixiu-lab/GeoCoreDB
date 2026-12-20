"""动态可扩展散列索引：FNV-1a 哈希 + 拉链分桶 + 负载因子触发桶倍增 Rehashing。"""

from __future__ import annotations

from typing import Any, List, Tuple


def fnv1a_hash(key: Any) -> int:
    """自主实现的 64 位 FNV-1a 哈希函数。"""
    data = str(key).encode("utf-8")
    h = 0xCBF29CE484222325
    prime = 0x100000001B3
    for byte in data:
        h ^= byte
        h = (h * prime) & 0xFFFFFFFFFFFFFFFF
    return h


class DynamicHashIndex:
    """支持负载因子监控与自动 Rehashing 的动态散列索引。"""

    def __init__(self, initial_buckets: int = 16, load_factor: float = 0.75):
        self.bucket_count = max(4, initial_buckets)
        self.load_factor_threshold = load_factor
        self.buckets: List[List[Tuple[Any, Any]]] = [[] for _ in range(self.bucket_count)]
        self.size = 0
        self.rehash_count = 0

    def _bucket_idx(self, key: Any) -> int:
        return fnv1a_hash(key) % self.bucket_count

    def _rehash(self) -> None:
        """桶数量倍增并重新散列全部键值对。"""
        old_buckets = self.buckets
        self.bucket_count *= 2
        self.buckets = [[] for _ in range(self.bucket_count)]
        self.rehash_count += 1
        for bucket in old_buckets:
            for k, rid in bucket:
                idx = self._bucket_idx(k)
                self.buckets[idx].append((k, rid))

    def insert(self, key: Any, rid: Any) -> None:
        if key is None:
            return
        if (self.size + 1) / self.bucket_count > self.load_factor_threshold:
            self._rehash()
        idx = self._bucket_idx(key)
        bucket = self.buckets[idx]
        if (key, rid) not in bucket:
            bucket.append((key, rid))
            self.size += 1

    def lookup(self, key: Any) -> List[Any]:
        """O(1) 等值定位，返回匹配 key 的全部 RID。"""
        if key is None:
            return []
        idx = self._bucket_idx(key)
        return [rid for k, rid in self.buckets[idx] if k == key]

    def delete(self, key: Any, rid: Any) -> bool:
        if key is None:
            return False
        idx = self._bucket_idx(key)
        bucket = self.buckets[idx]
        for i, (k, r) in enumerate(bucket):
            if k == key and r == rid:
                bucket.pop(i)
                self.size -= 1
                return True
        return False

    def clear(self) -> None:
        self.buckets = [[] for _ in range(self.bucket_count)]
        self.size = 0

    def stats(self) -> dict:
        return {
            "size": self.size,
            "bucket_count": self.bucket_count,
            "load_factor": round(self.size / self.bucket_count, 4),
            "rehash_count": self.rehash_count,
        }
