"""变化通知（模块设计 notify.md、backend.md 7.1）。B 类。

写入提交后，把有变化的表和主键经 Redis 发布给所有网页进程；网页进程按接收者的数据范围过滤后推送给浏览器，浏览器重新查询。
消息不保存，丢了由浏览器在提交后、重新连接后、切回窗口时重新查询补上。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import weakref
from typing import Any, Callable

from server.redis import Store, Unavailable

log = logging.getLogger(__name__)
Change = tuple[str | None, str | None]  # (表, 主键)；都为空表示不属于某个实例的变化，如整批同步
MISSED: Change = (None, None)  # 重新连上 Redis：期间的消息可能丢了，让所有页面重新查询

_noted: "weakref.WeakKeyDictionary[Any, list[Change]]" = weakref.WeakKeyDictionary()


def note(conn, changes: list[Change]) -> None:
    """记下这个连接上写了什么；事务可能还没提交，由提交它的地方调用 Notifier.publish。"""
    _noted.setdefault(conn, []).extend(changes)


def discard(conn) -> None:
    """事务回滚：记下的不算。"""
    _noted.pop(conn, None)


class Notifier:
    """发布和接收。每个进程一个；接收线程在第一个浏览器连接时启动。"""

    def __init__(self, store: Store):
        self.store, self.channel = store, store.key("changes")
        self._receivers: set[Callable[[Change], None]] = set()
        self._lock, self._thread = threading.Lock(), None

    def publish(self, conn) -> None:
        """提交之后调用：发布这个连接上记下的变化。发不出去只记日志。"""
        changes = list(dict.fromkeys(_noted.pop(conn, [])))
        if not changes:
            return
        try:
            self.store.call(lambda r: r.publish(self.channel, json.dumps(changes)))
        except Unavailable:
            log.info("变化通知没有发出，页面切回或提交时会重新查询")

    def subscribe(self, receive: Callable[[Change], None]) -> Callable[[], None]:
        """receive(变化) 在接收线程中调用，不能阻塞。返回取消订阅的函数。"""
        with self._lock:
            self._receivers.add(receive)
            if self._thread is None:
                self._thread = threading.Thread(target=self._listen, daemon=True, name="notify")
                self._thread.start()
        return lambda: self._receivers.discard(receive)

    def _deliver(self, change: Change) -> None:
        for receive in list(self._receivers):
            receive(change)

    def _listen(self) -> None:
        again = False
        while True:
            try:
                with self.store.listener() as sub:
                    sub.subscribe(self.channel)
                    sub.get_message(timeout=2)
                    if again:
                        self._deliver(MISSED)
                    again = True
                    while True:
                        m = sub.get_message(timeout=5)
                        if m is not None:
                            for table, pk in json.loads(m["data"]):
                                self._deliver((table, pk))
            except Unavailable:  # 没有配置 Redis
                return
            except Exception as ex:
                log.warning("接收变化通知中断（%s），稍后重连", type(ex).__name__)
                time.sleep(2)
