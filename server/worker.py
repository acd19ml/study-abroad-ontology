"""后台任务进程（模块设计 tasks.md）。B 类。

运行：uv run python -m server.worker（DATABASE_URL 指向数据库）。每分钟登记到点的定时策略，其余时间循环领取并执行任务。
发布 1 先用单线程；tasks.md 的 4 个执行线程在需要时再加。
"""
from __future__ import annotations

import time

import psycopg

from server import tasks
from server.activity import task_handler

IDLE_SECONDS = 2
SCHEDULE_EVERY = 60


def handlers(projection, registry) -> dict:
    return {"activity": task_handler(projection, registry)}


def drain(db_url: str, projection, registry, now, limit: int = 10_000) -> int:
    """执行到没有可执行的任务为止，返回执行的个数（测试与手动运行用）。now() 给当前时间。"""
    n, h = 0, handlers(projection, registry)
    with psycopg.connect(db_url, autocommit=True) as c:
        while n < limit and tasks.run_one(c, h, now()) is not None:
            n += 1
    return n


def main() -> None:
    from server.main import create_app
    st = create_app().state
    h, last = handlers(st.projection, st.registry), None
    while True:
        now = st.clock()
        with psycopg.connect(st.db_url, autocommit=True) as c:
            if last is None or (now - last).total_seconds() >= SCHEDULE_EVERY:
                with c.transaction():
                    tasks.schedule_due(c, st.projection, now)
                last = now
            ran = tasks.run_one(c, h, now)
        if ran is None:
            time.sleep(IDLE_SECONDS)


if __name__ == "__main__":
    main()
