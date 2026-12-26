"""暂停调用（ask-ai-run.md 第 4.4 节）：连续失败后停用一段时间，到时只放行一个试探。B 类，状态只在本进程内存中。"""
from __future__ import annotations

import threading
import time
from typing import Callable

FAILURES, WINDOW, PAUSE = 5, 60.0, 60.0


class Breaker:
    def __init__(self, clock: Callable[[], float] = time.monotonic, failures: int = FAILURES, window: float = WINDOW, pause: float = PAUSE):
        self.clock, self.failures, self.window, self.pause = clock, failures, window, pause
        self._lock = threading.Lock()
        self._failed: dict[str, list[float]] = {}  # 连续失败的时刻
        self._until: dict[str, float] = {}  # 暂停到什么时候；到时放行一个试探，并顺延，免得同时放行几个

    def allow(self, key: str) -> bool:
        with self._lock:
            until, now = self._until.get(key), self.clock()
            if until is None:
                return True
            if now < until:
                return False
            self._until[key] = now + self.pause
            return True

    def ok(self, key: str) -> None:
        with self._lock:
            self._failed.pop(key, None)
            self._until.pop(key, None)

    def fail(self, key: str) -> None:
        with self._lock:
            now = self.clock()
            if key in self._until:  # 试探失败
                self._until[key] = now + self.pause
                return
            recent = [t for t in self._failed.get(key, []) if now - t < self.window] + [now]
            self._failed[key] = recent
            if len(recent) >= self.failures:
                self._until[key] = now + self.pause
                self._failed.pop(key)
