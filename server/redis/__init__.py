"""访问 Redis 的统一出口（backend.md 第 9 节、ADR 0008）。B 类。

Redis 只用来加速和传递消息，其中的数据都能重建。没有配置、连不上或 0.1 秒内没有回应时抛 Unavailable，调用方改用自己的替代做法；
连续失败 3 次后停用 30 秒再试，避免每个请求都等待。限流在 limits.py。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

log = logging.getLogger(__name__)
TIMEOUT = 0.1
FAILURES, PAUSE = 3, 30.0


class Unavailable(Exception):
    """这次用不了 Redis。"""


class Store:
    """prefix：加在所有键和频道之前，几个环境共用一个 Redis 时互不影响。"""

    def __init__(self, url: str | None, prefix: str = "", clock: Callable[[], float] = time.monotonic):
        self.url, self.prefix, self.clock = url, prefix, clock
        self._client: Any = redis.Redis.from_url(url, socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT, retry=Retry(NoBackoff(), 0),
                                                 decode_responses=True) if url else None
        self._lock, self._failed, self._until = threading.Lock(), 0, 0.0

    @classmethod
    def from_env(cls, db_url: str) -> "Store":
        """REDIS_URL；没有配置时一律当作连不上。前缀取数据库名，与数据库对应。"""
        return cls(os.environ.get("REDIS_URL") or None, db_url.rsplit("/", 1)[-1].split("?")[0])

    def key(self, *parts: str) -> str:
        return ":".join((self.prefix, *parts))

    def call(self, fn: Callable[[Any], Any]) -> Any:
        """执行 fn(redis 连接)。"""
        if self._client is None or self.clock() < self._until:
            raise Unavailable()
        try:
            out = fn(self._client)
        except redis.RedisError as ex:  # 连不上、超时、内存写满
            with self._lock:
                self._failed += 1
                if self._failed >= FAILURES:
                    self._failed, self._until = 0, self.clock() + PAUSE
                    log.warning("Redis 连续 %s 次失败（%s），停用 %s 秒", FAILURES, type(ex).__name__, int(PAUSE))
            raise Unavailable() from ex
        self._failed = 0
        return out

    # ---------- 缓存：取不到都按没有处理 ----------

    def get(self, key: str) -> Any:
        try:
            v = self.call(lambda r: r.get(key))
        except Unavailable:
            return None
        return None if v is None else json.loads(v)

    def set(self, key: str, value: Any, seconds: int) -> None:
        try:
            self.call(lambda r: r.set(key, json.dumps(value, ensure_ascii=False), ex=seconds))
        except Unavailable:
            pass

    def delete(self, key: str) -> None:
        try:
            self.call(lambda r: r.delete(key))
        except Unavailable:
            log.warning("缓存没有删掉，到期后失效")

    def listener(self):
        """订阅用的连接：一直等消息，不设 0.1 秒的时限。没有配置时抛 Unavailable。"""
        if self.url is None:
            raise Unavailable()
        return redis.Redis.from_url(self.url, socket_connect_timeout=2, decode_responses=True, health_check_interval=15).pubsub(ignore_subscribe_messages=True)
