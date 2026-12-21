"""火山模型 (Volcano Iterator Model) 流水线执行算子：支持惰性拉取与 LIMIT 早停。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional


class VolcanoOperator(ABC):
    """经典火山模型抽象算子：open() -> next() -> close()。"""

    def __init__(self):
        self.tuples_produced = 0

    @abstractmethod
    def open(self) -> None:
        pass

    @abstractmethod
    def next(self) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def close(self) -> None:
        pass

    def collect_all(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        self.open()
        try:
            while True:
                row = self.next()
                if row is None:
                    break
                out.append(row)
        finally:
            self.close()
        return out


class SeqScanOp(VolcanoOperator):
    """顺序扫描源算子。"""

    def __init__(self, source: Iterable[Dict[str, Any]]):
        super().__init__()
        self._source = source
        self._iter: Optional[Iterator[Dict[str, Any]]] = None

    def open(self) -> None:
        self.tuples_produced = 0
        self._iter = iter(self._source)

    def next(self) -> Optional[Dict[str, Any]]:
        if self._iter is None:
            return None
        try:
            row = next(self._iter)
            self.tuples_produced += 1
            return row
        except StopIteration:
            return None

    def close(self) -> None:
        self._iter = None


class FilterOp(VolcanoOperator):
    """流式过滤算子。"""

    def __init__(self, child: VolcanoOperator, predicate: Callable[[Dict[str, Any]], bool]):
        super().__init__()
        self.child = child
        self.predicate = predicate

    def open(self) -> None:
        self.tuples_produced = 0
        self.child.open()

    def next(self) -> Optional[Dict[str, Any]]:
        while True:
            row = self.child.next()
            if row is None:
                return None
            if self.predicate(row):
                self.tuples_produced += 1
                return row

    def close(self) -> None:
        self.child.close()


class ProjectOp(VolcanoOperator):
    """流式投影算子。"""

    def __init__(self, child: VolcanoOperator, projector: Callable[[Dict[str, Any]], Dict[str, Any]]):
        super().__init__()
        self.child = child
        self.projector = projector

    def open(self) -> None:
        self.tuples_produced = 0
        self.child.open()

    def next(self) -> Optional[Dict[str, Any]]:
        row = self.child.next()
        if row is None:
            return None
        self.tuples_produced += 1
        return self.projector(row)

    def close(self) -> None:
        self.child.close()


class HashJoinOp(VolcanoOperator):
    """火山模型 Hash Join：open() 阶段构建右表哈希表，next() 流式探测左表。"""

    def __init__(
        self,
        left: VolcanoOperator,
        right: VolcanoOperator,
        left_key: Callable[[Dict[str, Any]], Any],
        right_key: Callable[[Dict[str, Any]], Any],
    ):
        super().__init__()
        self.left = left
        self.right = right
        self.left_key = left_key
        self.right_key = right_key
        self._ht: Dict[Any, List[Dict[str, Any]]] = {}
        self._pending = deque()

    def open(self) -> None:
        self.tuples_produced = 0
        self._ht.clear()
        self._pending.clear()
        self.right.open()
        try:
            while True:
                r = self.right.next()
                if r is None:
                    break
                k = self.right_key(r)
                if k is not None:
                    self._ht.setdefault(k, []).append(r)
        finally:
            self.right.close()
        self.left.open()

    def next(self) -> Optional[Dict[str, Any]]:
        while not self._pending:
            lrow = self.left.next()
            if lrow is None:
                return None
            lk = self.left_key(lrow)
            matches = self._ht.get(lk, []) if lk is not None else []
            for rrow in matches:
                merged = dict(lrow)
                merged.update(rrow)
                self._pending.append(merged)
        self.tuples_produced += 1
        return self._pending.popleft()

    def close(self) -> None:
        self.left.close()
        self._ht.clear()
        self._pending.clear()


class LimitOp(VolcanoOperator):
    """支持早停的 LIMIT 算子：达到条数立即停止拉取下层算子，避免无效扫描。"""

    def __init__(self, child: VolcanoOperator, limit: int):
        super().__init__()
        self.child = child
        self.limit = max(0, limit)

    def open(self) -> None:
        self.tuples_produced = 0
        self.child.open()

    def next(self) -> Optional[Dict[str, Any]]:
        if self.tuples_produced >= self.limit:
            return None
        row = self.child.next()
        if row is None:
            return None
        self.tuples_produced += 1
        return row

    def close(self) -> None:
        self.child.close()
