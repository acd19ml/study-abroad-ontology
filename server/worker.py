"""后台任务进程（模块设计 tasks.md）。B 类。

运行：uv run python -m server.worker（DATABASE_URL 指向数据库）。主线程每分钟登记到点的定时策略，
4 个执行线程循环领取并执行任务：一次同步要抓很久，成批的子任务最多占 3 个，留一个给顾问的文件解析和提取。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import timedelta

import psycopg

from server import files, tasks
from server.activity import task_handler
from server.scope import Scope

log = logging.getLogger(__name__)
THREADS = 4
IDLE_SECONDS = 2
SCHEDULE_EVERY = 60
TASK_MINUTES = 30  # 一个任务的执行时限；正常最久的是一所学校的同步子任务，几分钟


def handlers(projection, registry, extra: dict | None = None) -> dict:
    """extra：各模块登记的任务类别（app.state.task_kinds，如文件解析）。"""
    return {"activity": task_handler(projection, registry)} | (extra or {})


def authorizer(projection, registry):
    """用户发起的任务：发起人的账号没有停用、现在仍有这项权限，并能看到任务所属的对象。"""
    def check(conn, t: tasks.Task) -> bool:
        row = conn.execute("SELECT roles FROM app_user WHERE id = %s AND disabled_at IS NULL", (t.initiator,)).fetchone()
        if row is None or not registry.grants.allows(row[0], t.permission):
            return False
        if t.obj is None:
            return True
        scope = Scope(projection, registry.anchor, t.initiator)
        if t.obj[0] == "stored_file":
            return files.visible(conn, scope, t.obj[1])
        obj = projection.object_of_table(t.obj[0])
        return obj is not None and scope.visible(conn, obj.name, t.obj[1])
    return check


def drain(db_url: str, projection, registry, now, limit: int = 10_000, extra: dict | None = None, notifier=None) -> int:
    """执行到没有可执行的任务为止，返回执行的个数（测试与手动运行用）。now() 给当前时间。"""
    n, h, may = 0, handlers(projection, registry, extra), authorizer(projection, registry)
    with psycopg.connect(db_url, autocommit=True) as c:
        while n < limit and tasks.run_one(c, h, now(), notifier=notifier, authorize=may) is not None:
            n += 1
    return n


def _loop(st, h, batch_limit: int) -> None:
    """一个执行线程：循环领取并执行；连不上数据库等意外不让线程退出。batch_limit：成批的子任务最多同时执行几个。"""
    may = authorizer(st.projection, st.registry)
    limit = timedelta(minutes=float(os.environ.get("TASK_MINUTES", TASK_MINUTES)))

    def connect():
        return psycopg.connect(st.db_url, autocommit=True)
    while True:
        try:
            with connect() as c:
                while tasks.run_one(c, h, st.clock(), lambda t: tasks.keep_lease(st.db_url, t, st.clock), limit, connect,
                                    st.notifier, batch_limit, may) is not None:
                    pass
        except Exception:
            log.exception("执行线程出错，稍后继续")
        time.sleep(IDLE_SECONDS)


def main() -> None:
    from server import environment
    from server.main import create_app
    st = create_app(environment=environment.ready()).state
    h = handlers(st.projection, st.registry, st.task_kinds)
    threads = int(os.environ.get("WORKER_THREADS", THREADS))
    for _ in range(threads):
        threading.Thread(target=_loop, args=(st, h, max(1, threads - 1)), daemon=True).start()
    while True:
        try:
            with psycopg.connect(st.db_url, autocommit=True) as c, c.transaction():  # 各环境都执行；业务的定时策略另看环境
                tasks.schedule_daily(c, st.daily_kinds, st.clock())
            if environment.runs_schedules(st.environment):
                with psycopg.connect(st.db_url, autocommit=True) as c, c.transaction():
                    tasks.schedule_due(c, st.projection, st.clock(), since=tasks.installed_at(c))
        except Exception:
            log.exception("登记定时任务出错，稍后继续")
        time.sleep(SCHEDULE_EVERY)


if __name__ == "__main__":
    main()
