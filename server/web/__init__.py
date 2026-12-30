"""接口层的公共功能（模块设计 web.md）：业务命令的执行、幂等、版本冲突和异常映射。B 类。

各模块的 api.py 用这里的 command 执行业务活动；应用的组装在 app.py。
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from server import auth
from server.auth import Forbidden
from server.activity import invoke, refuse, Rejection
from server.projection import Projection
from server.registration import ActivityRequest, InputError
from server.scope import WITH, WITHOUT, Closed, NotVisible, NotYours

COOKIE = "session"
STATUS = {"permission": 403, "precondition": 409, "missing_info": 409, "constraint": 422}
IDEMPOTENCY_TTL = timedelta(hours=24)
FORGET = "forget_receipts"


NOT_VISIBLE = {"detail": "不存在或无权访问"}
NOT_YOURS = {"kind": "not_yours", "detail": "只能查看：这项数据由其他人负责"}
log = logging.getLogger("server.access")


def install_errors(app: FastAPI):
    @app.exception_handler(Forbidden)
    async def forbidden(request, exc):
        return JSONResponse({"kind": "permission", "permission": exc.permission, "detail": "这个账号没有使用这项功能的权限"}, status_code=403)

    @app.exception_handler(NotVisible)
    async def not_visible(request, exc):
        """不存在的和不在数据范围内的，对用户一样；日志留下是谁、哪个接口、哪个编号，不含业务数据（auth.md 第 7 节）。"""
        log.warning("不存在或不在数据范围内 user=%s where=%s ids=%s", getattr(request.state, "user_id", None),
                    getattr(request.scope.get("route"), "operation_id", None), {k: str(v)[:64] for k, v in request.path_params.items()})
        return JSONResponse(NOT_VISIBLE, status_code=404)


    @app.exception_handler(Closed)
    async def closed(request, exc):
        return JSONResponse({"kind": "closed", "name": exc.name, "detail": f"{exc.how.state}，{exc.how.said}"}, status_code=403)

    @app.exception_handler(NotYours)
    async def not_yours(request, exc):
        return JSONResponse(NOT_YOURS, status_code=403)


def _message(p: Projection, element_id):
    e = p.labels().get("elements", {}).get(element_id or "", {})
    return e.get("description") or e.get("name")


def _key(x):
    """主键转文本；关联表的一行以两端给出。"""
    return {k: str(v) for k, v in x.items()} if isinstance(x, dict) else str(x)


def forget_receipts(clock):
    """每日任务：删除过期的幂等键和回执。"""
    def run(conn, params, gathered=None):
        return {"deleted": conn.execute("DELETE FROM idempotency_key WHERE expires_at < %s", (clock(),)).rowcount}
    return run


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
        s = auth.resolve(c, request.cookies.get(app.state.cookie), now, app.state.redis)
        c.commit()
        if s is None:
            return JSONResponse({"detail": "未登录"}, status_code=401)
        grants = app.state.registry.grants
        grants.require(s, grants.activity(activity_id), activity_id)
        role = grants.role_for(s.roles, grants.activity(activity_id))
        req = ActivityRequest(activity_id, target, inputs, (s.user_id, role), "page")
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
        if target is not None and not app.state.query.scope(s, own=not grants.any_owner((role,), activity_id), closed=WITH).visible(c, *target):
            c.rollback()
            seen = app.state.query.scope(s, closed=WITH if grants.sees_closed(s.roles) else WITHOUT).visible(c, *target)
            refuse(p, req, c, "permission" if seen else "not_found")
            c.commit()
            return JSONResponse(NOT_YOURS, status_code=403) if seen else JSONResponse(NOT_VISIBLE, status_code=404)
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
            r = invoke(p, app.state.registry, req, c)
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
        app.state.notifier.publish(c)
        return receipt
