"""接口层（模块设计 web.md）。B 类：组装 FastAPI 应用、请求上下文、同源检查、异常映射、幂等。

路径前缀 /api；实现设计第 2 节中的路径相对于它。业务模块的路由由各模块挂载（工单 06 起）。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

import psycopg
from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from server import auth, tasks
from server.activity import Registry
from server.projection import Projection

COOKIE = "session"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _origins():
    raw = os.environ.get("APP_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://testserver")
    return {o.strip() for o in raw.split(",") if o.strip()}


def build(db_url: str, projection: Projection, registry: Registry, clock: Callable[[], datetime] | None = None) -> FastAPI:
    app = FastAPI(title="semantic", docs_url=None, redoc_url=None)
    app.state.db_url, app.state.projection, app.state.registry = db_url, projection, registry
    app.state.clock = clock or (lambda: datetime.now(timezone.utc))
    app.state.workbench_providers = []  # 各模块登记事项提供方（工单 06 起）
    app.state.task_kinds = {}  # 各模块登记的任务类别 -> 处理函数（执行者另起时一并加载）
    app.state.resumers = {}  # 任务类别 -> 等待输入后的续办函数（tasks.md 第 2 节）
    allowed = _origins()
    secure = os.environ.get("APP_COOKIE_SECURE", "0") == "1"

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        """写请求须来自本站页面（auth.md 第 3 节）：Origin 或 Referer 属于登记的来源。"""
        if request.method in UNSAFE and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin") or "/".join(request.headers.get("referer", "").split("/")[:3])
            if origin not in allowed:
                return JSONResponse({"kind": "origin", "detail": "跨站写请求"}, status_code=403)
        return await call_next(request)

    def conn():
        with psycopg.connect(db_url, autocommit=True) as c:
            yield c

    def subject(request: Request, c=Depends(conn)) -> auth.Subject:
        s = auth.resolve(c, request.cookies.get(COOKIE), app.state.clock())
        if s is None:
            raise HTTPException(401, "未登录")
        return s

    app.state.dep_conn, app.state.dep_subject = conn, subject
    app.state.operator_routes = {"me", "projection_labels"}  # 运营账号能用的接口，其余一律拒绝；观测台登记自己的

    def scope(request: Request, s: auth.Subject = Depends(subject)):
        """除登录外的接口都先登录；运营账号只能用登记过的（auth.md 第 2 节、Q-256），新加的接口默认不开放。"""
        if s.role == auth.OPERATOR and request.scope["route"].operation_id not in app.state.operator_routes:
            raise Forbidden()

    api, entry = APIRouter(prefix="/api", dependencies=[Depends(scope)]), APIRouter(prefix="/api")

    @entry.post("/session", operation_id="session_login")
    def session_login(response: Response, login: str = Body(), password: str = Body(), c=Depends(conn)):
        token = auth.login(c, login, password, app.state.clock())
        if token is None:
            return JSONResponse({"detail": "登录失败"}, status_code=401)
        response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=secure, max_age=int(auth.ABSOLUTE.total_seconds()))
        return {"ok": True}

    @entry.delete("/session", status_code=204, operation_id="session_logout")
    def session_logout(request: Request, response: Response, c=Depends(conn)):
        auth.logout(c, request.cookies.get(COOKIE), app.state.clock())
        response.delete_cookie(COOKIE)

    @api.get("/me", operation_id="me")
    def me(s: auth.Subject = Depends(subject)):
        return {"user_id": s.user_id, "login": s.login, "role": s.role}

    @api.get("/projection/labels", operation_id="projection_labels")
    def labels(s: auth.Subject = Depends(subject)):
        return {"version": projection.version, **projection.labels()}

    @api.get("/workbench-items", operation_id="workbench_items")
    def workbench(s: auth.Subject = Depends(subject), c=Depends(conn)):
        items, missing = [], []
        for name, provider in app.state.workbench_providers:
            try:
                items += provider(s, c)
            except Exception:  # 某一来源失败时标明未取到，不显示成零（web.md 第 3 节）
                missing.append(name)
        return {"items": items, "missing_sources": missing}

    @api.get("/tasks/{task_id}", operation_id="task_status")
    def task_status(task_id: str, s: auth.Subject = Depends(subject), c=Depends(conn)):
        """任务状态（tasks.md 第 5 节）：页面据此轮询。错误只给摘要，规则拦截给规则 ID。"""
        try:
            row = c.execute("SELECT id, status, attempts, coalesce(error, rule_id), object_table, object_pk, result->>'run_id'"
                            " FROM task WHERE id = %s",
                            (str(UUID(task_id)),)).fetchone()
        except ValueError:
            row = None
        if row is None:
            raise NotVisible()
        batch = tasks.subtasks(c, str(row[0])) if row[1] == "done" else None
        return {"id": str(row[0]), "status": batch.pop("status") if batch else row[1], **({"subtasks": batch} if batch else {}), "attempts": row[2], "error": row[3],
                "object": [row[4], row[5]] if row[4] else None, "run_id": row[6]}  # 执行它的运行（跳到观测台）

    @api.post("/tasks/{task_id}/retry", operation_id="task_retry")
    def task_retry(task_id: UUID, s: auth.Subject = Depends(subject), c=Depends(conn)):
        """重试次数用完而失败的任务由人重试（tasks.md 第 3 节）。"""
        if not tasks.retry(c, str(task_id)):
            return JSONResponse({"kind": "not_failed", "detail": "这个任务不在失败状态"}, status_code=409)
        return {"id": str(task_id)}

    @api.post("/tasks/{task_id}/pasted-text", operation_id="task_pasted_text")
    def task_pasted_text(task_id: UUID, text: str = Body(embed=True, min_length=1), s: auth.Subject = Depends(subject),
                         c=Depends(conn)):
        """等待输入的任务收到用户粘贴的文字，由续办函数完成（tasks.md 第 2 节）。"""
        try:
            return {"result": tasks.provide_input(c, str(task_id), text, app.state.resumers)}
        except tasks.NotWaiting:
            return JSONResponse({"kind": "not_waiting", "detail": "这个任务不在等待输入"}, status_code=409)

    app.state.api = api
    app.include_router(entry)
    return app


def finish(app: FastAPI) -> FastAPI:
    """各模块挂完路由后调用。"""
    app.include_router(app.state.api)
    install_errors(app)
    return app


# ---------- 命令：经业务活动入口执行，映射拦截、幂等、版本冲突 ----------

import hashlib  # noqa: E402
import json  # noqa: E402
from datetime import timedelta  # noqa: E402

from server.activity import ActivityRequest, InputError, Rejection, invoke  # noqa: E402

STATUS = {"permission": 403, "precondition": 409, "missing_info": 409, "constraint": 422}
IDEMPOTENCY_TTL = timedelta(hours=24)


NOT_VISIBLE = {"detail": "不存在或无权访问"}


class Forbidden(Exception):
    """这个角色不能用这个接口。"""


class NotVisible(Exception):
    """越权对象与不存在对象对外给出相同结果（auth.md 第 3 节）。"""


def install_errors(app: FastAPI):
    @app.exception_handler(Forbidden)
    async def forbidden(request, exc):
        return JSONResponse({"kind": "permission", "detail": "这个账号不能使用这项功能"}, status_code=403)

    @app.exception_handler(NotVisible)
    async def not_visible(request, exc):
        return JSONResponse(NOT_VISIBLE, status_code=404)


def _message(p: Projection, element_id):
    e = p.labels().get("elements", {}).get(element_id or "", {})
    return e.get("description") or e.get("name")


def _key(x):
    """主键转文本；关联表的一行以两端给出。"""
    return {k: str(v) for k, v in x.items()} if isinstance(x, dict) else str(x)


def _receipt(r):
    return {"activity_id": r.activity_id, "transition": list(r.transition) if r.transition else None,
            "written": {t: [_key(x) for x in pks] for t, pks in r.written.items()}, "events": r.events, "tasks": r.tasks,
            "flags": r.flags, "withheld": [list(w) for w in r.withheld],
            "removed": {t: [_key(x) for x in pks] for t, pks in r.removed.items()}, "model_version": r.model_version, "run_id": r.run_id}


def command(request: Request, activity_id: str, target, inputs: dict, before=None, after=None):
    """业务命令的统一处理（web.md 第 2 节）：主体从会话取；请求头 Idempotency-Key 幂等；If-Match 带目标的 row_version。
    before(连接) 返回响应则不执行，after(连接, 主体, 回执) 记附带的结果：都与活动同一事务（如了结草稿中的一条）。"""
    app = request.app
    p: Projection = app.state.projection
    now = app.state.clock()
    with psycopg.connect(app.state.db_url) as c:  # 非自动提交：幂等记录与命令同一事务
        s = auth.resolve(c, request.cookies.get(COOKIE), now)
        c.commit()
        if s is None:
            return JSONResponse({"detail": "未登录"}, status_code=401)
        key = request.headers.get("idempotency-key")
        digest = hashlib.sha256(json.dumps([activity_id, str(target), inputs], sort_keys=True, default=str).encode()).hexdigest()
        if key:
            got = c.execute(
                "INSERT INTO idempotency_key (subject, method, path, key, params_hash, expires_at) VALUES (%s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (subject, method, path, key) DO NOTHING RETURNING id",
                (s.user_id, request.method, request.url.path, key, digest, now + IDEMPOTENCY_TTL)).fetchone()
            if got is None:  # 已有：同参数取原回执，异参数冲突
                c.rollback()
                old = c.execute("SELECT params_hash, status_code, receipt FROM idempotency_key"
                                " WHERE subject = %s AND method = %s AND path = %s AND key = %s",
                                (s.user_id, request.method, request.url.path, key)).fetchone()
                assert old is not None  # 插入因冲突没写成，所以必有这一行
                if old[0] != digest:
                    return JSONResponse({"kind": "idempotency", "detail": "同一幂等键用于不同参数"}, status_code=409)
                return JSONResponse(old[2], status_code=old[1])
        expected = request.headers.get("if-match")
        if expected is not None and target is not None:
            table = p.object(target[0]).table
            row = c.execute(f'SELECT row_version FROM "{table}" WHERE id = %s FOR UPDATE', (target[1],)).fetchone()  # pyright: ignore[reportArgumentType, reportCallIssue]
            if row is None or str(row[0]) != expected.strip('"'):
                c.rollback()
                return JSONResponse({"kind": "stale", "detail": "数据已被修改，请刷新后再操作"}, status_code=409)
        if before is not None and (stop := before(c)) is not None:
            c.rollback()
            return stop
        try:
            r = invoke(p, app.state.registry, ActivityRequest(activity_id, target, inputs, (s.user_id, s.role), "page"), c)
        except Rejection as ex:
            if key:  # 失败不留回执，同键可重试；拦截的运行记录照常保留
                c.execute("DELETE FROM idempotency_key WHERE subject = %s AND method = %s AND path = %s AND key = %s",
                          (s.user_id, request.method, request.url.path, key))
            c.commit()
            if ex.kind == "not_found":  # 与越权同结果（auth.md 第 3 节）
                return JSONResponse(NOT_VISIBLE, status_code=404)
            body = {"kind": ex.kind, "activity_id": ex.activity_id, "rule_id": ex.rule_id, "failed": ex.failed,
                    "missing": ex.missing, "message": _message(p, ex.rule_id or ex.activity_id)}
            return JSONResponse(body, status_code=STATUS[ex.kind])
        except Exception as ex:  # 输入有误或程序错误：幂等记录回滚，运行记录补记
            c.rollback()
            if (record := getattr(ex, "record", None)) is not None:
                record(c)
                c.commit()
            if isinstance(ex, InputError):
                return JSONResponse({"kind": "input", "activity_id": activity_id, "detail": str(ex)}, status_code=422)
            raise
        receipt = _receipt(r)
        if after is not None:
            after(c, s, receipt)
        if key:
            c.execute("UPDATE idempotency_key SET status_code = 200, receipt = %s WHERE subject = %s AND method = %s"
                      " AND path = %s AND key = %s",
                      (json.dumps(receipt, ensure_ascii=False), s.user_id, request.method, request.url.path, key))
        c.commit()
        return receipt
