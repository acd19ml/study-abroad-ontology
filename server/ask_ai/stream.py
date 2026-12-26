"""回答事件的暂存与续传（ask-ai-run.md 第 4.6 节；backend.md 第 9 节）。B 类。

生成中的事件写入 Redis Streams，编号从 1 起连续；断线的页面带着最后收到的编号来取后面的。结束后很快删除，平时也有过期时间：
其中可能有个人信息。用不了 Redis 时不能续传，回答照常执行并保存。
"""
from __future__ import annotations

import json
import time
from typing import Callable, Iterator

from server.redis import Store, Unavailable

SECONDS = 900  # 比一问的最长时间略长
AFTER = 30  # 结束后留给正在续传的页面取完
POLL = 0.25


class Events:
    def __init__(self, store: Store):
        self.store = store

    def _key(self, message: str) -> str:
        return self.store.key("ask", message, "events")

    def clear(self, message: str) -> None:
        try:
            self.store.call(lambda r: r.delete(self._key(message)))
        except Unavailable:
            pass

    def publisher(self, message: str) -> Callable[[int, str, dict], None]:
        key, lost = self._key(message), [False]

        def publish(n: int, kind: str, data: dict) -> None:
            if lost[0]:  # 缺了一个就不能再续传：后面的也不写
                return
            try:
                def add(r):
                    p = r.pipeline()
                    p.xadd(key, {"kind": kind, "data": json.dumps(data, ensure_ascii=False)}, id=f"{n}-0")
                    p.expire(key, AFTER if kind == "end" else SECONDS)
                    p.execute()
                self.store.call(add)
            except Unavailable:
                lost[0] = True
                self.clear(message)
        return publish

    def read(self, message: str, after: int, running: Callable[[], bool]) -> Iterator[tuple[int, str, dict]]:
        """after 之后的事件，直到结束。取不到时抛 Unavailable；正在生成却没有暂存的，同样。"""
        key, quiet = self._key(message), False
        while True:
            rows = self.store.call(lambda r: r.xrange(key, f"({after}-0" if after else "-", "+"))
            for eid, v in rows:
                after = int(eid.split("-")[0])
                yield after, v["kind"], json.loads(v["data"])
                if v["kind"] == "end":
                    return
            if not rows:
                if not self.store.call(lambda r: r.exists(key)):
                    raise Unavailable()
                if quiet:  # 已经结束，也没有新的事件
                    return
                quiet = not running()
            time.sleep(POLL)
