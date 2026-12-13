"""实况文字环。按新路径占用的弧长开轨，超出容量的内容等下一圈。"""

from collections import deque
from dataclasses import dataclass, field
from unicodedata import east_asian_width


def _columns(path: str) -> int:
    # 等宽字体，中文占两格，另留三个字符给分隔符。
    return sum(2 if east_asian_width(c) in ("F", "W") else 1 for c in path) + 3


@dataclass
class _Ring:
    started: float
    paths: list[str] = field(default_factory=list)
    used: int = 0

    def fill(self, queue, columns, now):
        while queue:
            path, width = queue[0]
            if self.paths and self.used + width > columns:
                break
            queue.popleft()
            self.paths.append(path)
            self.used += width
            self.started = now


class PathOrbit:
    PERIOD = 6.4

    def __init__(self):
        self._known: set[str] = set()
        self._replay: deque[tuple[str, int]] = deque()
        self._pending: deque[tuple[str, int]] = deque()
        self._active: dict[int, _Ring] = {}

    def add(self, paths: tuple[str, ...]):
        for path in paths:
            key = path.casefold()
            if key not in self._known:
                self._known.add(key)
                item = (path, _columns(path))
                self._replay.append(item)
                self._pending.append(item)

    def frame(self, now: float, limit: int, columns: int) -> list[tuple[int, tuple[str, ...]]]:
        """按一圈时间内收到的路径填环。慢时合并成一圈，快时开新环。"""
        if not self._known:
            return []
        for lane in sorted(self._active, reverse=True):
            ring = self._active[lane]
            if now - ring.started >= self.PERIOD:
                del self._active[lane]
            elif lane >= limit or (ring.used > columns and len(ring.paths) > 1):
                for path in reversed(ring.paths):
                    self._pending.appendleft((path, _columns(path)))
                del self._active[lane]

        if not self._active and not self._pending:
            # 本轮新路径都已播完，只保留一条环继续轮播。
            ring = _Ring(now)
            ring.fill(self._replay, columns, now)
            self._replay.extend((path, _columns(path)) for path in ring.paths)
            self._active[0] = ring
        for lane in range(limit):
            if not self._pending:
                break
            if lane not in self._active:
                self._active[lane] = _Ring(now)
            self._active[lane].fill(self._pending, columns, now)
        return [(lane, tuple(ring.paths)) for lane, ring in sorted(self._active.items())]
