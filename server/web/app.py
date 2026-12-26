"""组装 FastAPI 应用（模块设计 web.md）：请求上下文、同源检查、登录与角色、平台自己的接口。B 类。

路径前缀 /api；实现设计第 2 节中的路径相对于它。业务模块的路由由各模块的 api.py 挂载。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

import psycopg
from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from server import auth, shapes, tasks
from server.notify import Notifier
from server.projection import Projection
from server.query import Queries
from server.redis import Store
from server.redis.limits import Counters
from server.registration import By, Registry
from server.web import COOKIE, FORGET, forget_receipts, install_errors

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


WORKBENCH = shapes.fields("工作台事项", items=shapes.rows("各模块的事项", shapes.fields(
    "一个事项", source=shapes.text("来自哪个模块"), category=shapes.text("类别编号"), name=shapes.text("类别"), about=shapes.maybe(shapes.rows("所属对象的类型和 id", shapes.text(""))),
    note=shapes.maybe(shapes.text("发生了什么")), kind=shapes.text("来源记录的元素编号"), record=shapes.text("来源记录的 id"), item=shapes.maybe(shapes.text("哪一项")),
    at=shapes.maybe(shapes.text("发生的时间")), title=shapes.text("标题"), link=shapes.text("页面地址"), data=shapes.mapping("页面显示用的数据"))),
    missing_sources=shapes.rows("没有取到的来源", shapes.text("")))
WORKBENCH["properties"]["items"]["items"]["required"].remove("item")  # 只有按要求项记的才有

def _origins():
    raw = os.environ.get("APP_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://testserver")
    return {o.strip() for o in raw.split(",") if o.strip()}


def build(db_url: str, projection: Projection, registry: Registry, clock: Callable[[], datetime] | None = None, store: Store | None = None,
          environment: str | None = None) -> FastAPI:
    """store：Redis；不给则按没有配置处理。environment：运行环境的名称，页面据此显示；Cookie 名带上它，
    因为浏览器的 Cookie 不分端口，同一台机器上的两个环境会互相顶掉登录。"""
    app = FastAPI(title="semantic", docs_url=None, redoc_url=None)
    app.state.db_url, app.state.projection, app.state.registry = db_url, projection, registry
    app.state.environment = environment
    app.state.cookie = cookie = f"{COOKIE}_{environment}" if environment else COOKIE
    app.state.clock = clock or (lambda: datetime.now(timezone.utc))
    app.state.redis = store = store or Store(None)
    app.state.limits, app.state.notifier = Counters(store), Notifier(store)
    app.state.query = q = Queries(projection, registry, app.state.clock)
    app.state.task_kinds = {FORGET: forget_receipts(app.state.clock)}  # 各模块登记的任务类别 -> 处理函数（执行者另起时一并加载）
    app.state.daily_kinds = {FORGET}  # 其中每天执行一次的
    app.state.resumers = {}  # 任务类别 -> 等待输入后的续办函数（tasks.md 第 2 节）
    allowed = _origins()
    secure = os.environ.get("APP_COOKIE_SECURE", "0") == "1"

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        """写请求须来自本站页面（auth.md 第 8 节）：Origin 或 Referer 属于登记的来源。"""
        if request.method in UNSAFE and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin") or "/".join(request.headers.get("referer", "").split("/")[:3])
            if origin not in allowed:
                return JSONResponse({"kind": "origin", "detail": "跨站写请求"}, status_code=403)
        return await call_next(request)

    def conn():
        with psycopg.connect(db_url, autocommit=True) as c:
            yield c

    def subject(request: Request, c=Depends(conn)) -> auth.Subject:
        s = auth.resolve(c, request.cookies.get(cookie), app.state.clock(), store)
        if s is None:
            raise HTTPException(401, "未登录")
        request.state.user_id = s.user_id  # 拒绝时写日志用
        return s

    app.state.dep_conn, app.state.dep_subject = conn, subject
    grants = registry.grants

    def scope(request: Request, s: auth.Subject = Depends(subject)):
        """除登录外的接口都先登录，再查入口权限（auth.md 第 5 节）；没有写明的在 finish 时就报错。"""
        op = request.scope["route"].operation_id
        if op not in grants.open:
            grants.require(s, grants.interfaces.get(op), op)

    api, entry = APIRouter(prefix="/api", dependencies=[Depends(scope)]), APIRouter(prefix="/api")

    @entry.get("/health", operation_id="health")
    def health():
        """能否访问数据库，供发布时和容器判断；不返回版本和配置。"""
        try:
            with psycopg.connect(db_url, autocommit=True, connect_timeout=3) as c:
                c.execute("SELECT 1")
            return {"ok": True}
        except psycopg.Error:
            return JSONResponse({"ok": False}, status_code=503)

    @entry.post("/session", operation_id="session_login")
    def session_login(response: Response, login: str = Body(), password: str = Body(), c=Depends(conn)):
        try:
            token = auth.login(c, login, password, app.state.clock(), app.state.limits)
        except auth.Locked:
            return JSONResponse({"detail": "输错次数过多，请 15 分钟后再试"}, status_code=429)
        if token is None:
            return JSONResponse({"detail": "登录失败"}, status_code=401)
        response.set_cookie(cookie, token, httponly=True, samesite="lax", secure=secure, max_age=int(auth.ABSOLUTE.total_seconds()))
        return {"ok": True}

    @entry.delete("/session", status_code=204, operation_id="session_logout")
    def session_logout(request: Request, response: Response, c=Depends(conn)):
        auth.logout(c, request.cookies.get(cookie), app.state.clock(), store)
        response.delete_cookie(cookie)

    @api.get("/me", operation_id="me")
    def me(s: auth.Subject = Depends(subject)):
        return {"user_id": s.user_id, "login": s.login, "roles": s.roles, "permissions": grants.permissions(s.roles), "environment": environment}

    @api.get("/projection/labels", operation_id="projection_labels")
    def labels(s: auth.Subject = Depends(subject)):
        return {"version": projection.version, **projection.labels()}

    @api.get("/workbench-items", operation_id="workbench_items", responses=shapes.returns(WORKBENCH))
    def workbench(s: auth.Subject = Depends(subject), c=Depends(conn)):
        return q.workbench(s, c)

    def task_visible(ctx, task_id):
        r = ctx.conn.execute("SELECT object_table, object_pk, params->'target' FROM task WHERE id = %s", (task_id,)).fetchone()
        if r is None:
            return False
        table, pk = (r[0], r[1]) if r[0] or not r[2] else (projection.object(r[2][0]).table, r[2][1])
        return ctx.visible(table, pk)

    @q.query("task_status", By(task_visible))
    def status_of(ctx, task_id):
        row = ctx.conn.execute("SELECT id, status, attempts, coalesce(error, rule_id), object_table, object_pk, result->>'run_id'"
                               " FROM task WHERE id = %s", (task_id,)).fetchone()
        batch = tasks.subtasks(ctx.conn, str(row[0])) if row[1] == "done" else None
        return {"id": str(row[0]), "status": batch.pop("status") if batch else row[1], **({"subtasks": batch} if batch else {}), "attempts": row[2], "error": row[3],
                "object": [row[4], row[5]] if row[4] else None, "run_id": row[6]}  # 执行它的运行（跳到观测台）

    @api.get("/tasks/{task_id}", operation_id="task_status")
    def task_status(task_id: UUID, s: auth.Subject = Depends(subject), c=Depends(conn)):
        """任务状态（tasks.md 第 5 节）：页面据此轮询。错误只给摘要，规则拦截给规则 ID。"""
        return q.run("task_status", s, c, task_id=task_id)

    def may_continue(s, c, task_id):
        """用户发起的任务由谁继续，就按谁检查；继续成功后他是新的发起人。"""
        if (needed := tasks.permission(c, str(task_id))) is not None:
            grants.require(s, needed, "task")

    @api.post("/tasks/{task_id}/retry", operation_id="task_retry")
    def task_retry(task_id: UUID, s: auth.Subject = Depends(subject), c=Depends(conn)):
        """重试次数用完而失败的任务由人重试（tasks.md 第 3 节）。"""
        q.own("task_status", s, c, task_id=task_id)
        may_continue(s, c, task_id)
        with c.transaction():
            if not tasks.retry(c, str(task_id)):
                return JSONResponse({"kind": "not_failed", "detail": "这个任务不在失败状态"}, status_code=409)
            tasks.hand_to(c, str(task_id), s.user_id)
        return {"id": str(task_id)}

    @api.post("/tasks/{task_id}/pasted-text", operation_id="task_pasted_text")
    def task_pasted_text(task_id: UUID, text: str = Body(embed=True, min_length=1), s: auth.Subject = Depends(subject),
                         c=Depends(conn)):
        """等待输入的任务收到用户粘贴的文字，由续办函数完成（tasks.md 第 2 节）。"""
        q.own("task_status", s, c, task_id=task_id)
        may_continue(s, c, task_id)
        try:
            out = {"result": tasks.provide_input(c, str(task_id), text, app.state.resumers)}
            tasks.hand_to(c, str(task_id), s.user_id)
            app.state.notifier.publish(c)
            return out
        except tasks.NotWaiting:
            return JSONResponse({"kind": "not_waiting", "detail": "这个任务不在等待输入"}, status_code=409)

    app.state.api, app.state.entry = api, entry  # entry：不经公共登录检查的接口，自己检查
    return app


def finish(app: FastAPI) -> FastAPI:
    """各模块挂完路由后调用。"""
    app.include_router(app.state.entry)
    app.include_router(app.state.api)
    app.state.registry.grants.check(interfaces=[r.operation_id or r.name for r in app.routes if isinstance(r, APIRoute)], queries=app.state.query.all())
    install_errors(app)
    return app
