"""限流（backend.md 9.1、Q-290）：所有进程共用一个上限；用不了 Redis 时用本进程内的计数。B 类。"""
from __future__ import annotations

import threading
import time
import uuid
from contextlib import contextmanager

from server.redis import Store, Unavailable

SLOT_SECONDS = 600  # 占用名额的进程中断时，名额最多被占这么久；比一次调用连同重试的最长时间略长


class Counters:
    """固定时段内的次数。"""

    def __init__(self, store: Store):
        self.store = store
        self._local: dict[str, tuple[int, float]] = {}  # 键 -> (次数, 到期时间)
        self._lock = threading.Lock()

    def _take(self, key: str) -> int:
        n, until = self._local.get(key, (0, 0.0))
        return n if time.monotonic() < until else 0

    def add(self, name: str, who: str, seconds: int) -> int:
        """记一次，返回时段内的次数；时段从第一次算起。"""
        key = self.store.key("limit", name, who)

        def incr(r):
            p = r.pipeline()
            p.set(key, 0, ex=seconds, nx=True)
            p.incr(key)
            return p.execute()[1]
        try:
            return self.store.call(incr)
        except Unavailable:
            with self._lock:
                now = time.monotonic()
                self._local = {k: v for k, v in self._local.items() if v[1] > now}
                n = self._take(key) + 1
                self._local[key] = (n, self._local[key][1] if n > 1 else now + seconds)
                return n

    def count(self, name: str, who: str) -> int:
        key = self.store.key("limit", name, who)
        try:
            return int(self.store.call(lambda r: r.get(key)) or 0)
        except Unavailable:
            with self._lock:
                return self._take(key)

    def clear(self, name: str, who: str) -> None:
        key = self.store.key("limit", name, who)
        self.store.delete(key)
        with self._lock:
            self._local.pop(key, None)


# 原子地清掉过期的占用，再看还有没有名额
_ACQUIRE = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[4])
redis.call('EXPIRE', KEYS[1], ARGV[5])
return 1
"""


class Slots:
    """同时进行的个数上限，用作上下文：with slots: …。本进程内也限同样的个数，用不了 Redis 时仍有上限。"""

    def __init__(self, store: Store, name: str, limit: int):
        self.store, self.key, self.limit = store, store.key("limit", name, "slots"), limit
        self._local = threading.BoundedSemaphore(limit)

    def _acquire(self, token: str) -> bool:
        """取得共用的名额；取不到就等。返回是否占用了 Redis 中的名额。"""
        while True:
            now = time.time()
            try:
                if self.store.call(lambda r: r.eval(_ACQUIRE, 1, self.key, now, now + SLOT_SECONDS, self.limit, token, SLOT_SECONDS)):
                    return True
            except Unavailable:
                return False
            time.sleep(0.2)

    @contextmanager
    def hold(self):
        with self._local:
            token = uuid.uuid4().hex
            shared = self._acquire(token)
            try:
                yield
            finally:
                if shared:
                    try:
                        self.store.call(lambda r: r.zrem(self.key, token))
                    except Unavailable:
                        pass  # 到期后自动释放
