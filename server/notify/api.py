"""变化通知的接口（模块设计 notify.md）：一个长连接，只说明哪个对象有变化，不含数据。"""
from __future__ import annotations

import asyncio
import json

import psycopg
from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from server import auth
from server.scope import WITH

HEARTBEAT = 15.0  # 秒：没有消息时发一行注释保持连接，并核对登录是否还有效
QUEUE = 1000  # 一个连接积压超过这么多，改为让页面整个重新查询


def mount(app) -> None:
    state = app.state

    def current(token):
        with psycopg.connect(state.db_url, autocommit=True) as c:
            return auth.resolve(c, token, state.clock(), state.redis)

    def allowed(s):
        grants = state.registry.grants
        grants.require(s, grants.interfaces.get("changes"), "changes")

    def seen(subject, changes) -> list:
        """范围内的变化。"""
        with psycopg.connect(state.db_url, autocommit=True) as c:
            ctx = state.query.context(subject, c, closed=WITH)  # 只告诉编号；停用和恢复时列表也要刷新
            return [x for x in changes if ctx.visible(*x)]

    # 不用公共的登录依赖：它会在整个连接期间占着一个数据库连接
    @state.entry.get("/changes", operation_id="changes")
    async def changes(request: Request):
        token = request.cookies.get(state.cookie)
        s = await run_in_threadpool(current, token)
        if s is None:
            return JSONResponse({"detail": "未登录"}, status_code=401)
        allowed(s)
        loop, queue = asyncio.get_running_loop(), asyncio.Queue()
        stop = state.notifier.subscribe(lambda x: loop.call_soon_threadsafe(queue.put_nowait, x))

        async def stream():
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        found = [await asyncio.wait_for(queue.get(), HEARTBEAT)]
                    except TimeoutError:
                        now = await run_in_threadpool(current, token)
                        if now is None or now.roles != s.roles:  # 退出，或权限变了：断开，页面重新连接时再查
                            return
                        yield ": \n\n"
                        continue
                    while not queue.empty():
                        found.append(queue.get_nowait())
                    mine = [(None, None)] if len(found) > QUEUE else await run_in_threadpool(seen, s, list(dict.fromkeys(found)))
                    if mine:
                        yield f"event: change\ndata: {json.dumps(mine)}\n\n"
            finally:
                stop()
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})
