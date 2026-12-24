"""观测台（模块设计 observe.md；Q-246、Q-247）。A 类，只读 run、llm_call，写 run_feedback、run_access。

路由：运行列表与视图、运行详情（复盘只读当时的快照，不重新调用工具或模型）、“答错了”、查看身份。
列表、详情、查看身份只给模型负责人（operator）；“答错了”只由提问本人标。默认输出不含用户 ID。
"""
from __future__ import annotations

from fastapi import Body, Depends, Header, Query
from fastapi.responses import JSONResponse

from server import auth, web
from server.observe import queries
from server.observe.queries import VIEWS, is_uuid

OWNER_ROLE = auth.OPERATOR

def _forbidden():
    return JSONResponse({"kind": "forbidden", "detail": "只有模型负责人能查看运行记录"}, status_code=403)


def mount(app) -> None:
    api = app.state.api
    subject, conn = app.state.dep_subject, app.state.dep_conn
    queries.register(app.state.query)
    query = app.state.query.run
    app.state.operator_routes |= {"list_runs", "get_run", "reveal_run_actor"}

    @api.get("/runs", operation_id="list_runs")
    def list_runs(view: str | None = None, kind: str | None = None, activity: str | None = None,
                  model_version: str | None = None, since: str | None = None, until: str | None = None,
                  min_cost: float | None = None, sort: str | None = Query(None, pattern="^(time|cost)$"),
                  s=Depends(subject), c=Depends(conn)):
        if not s.has(OWNER_ROLE):
            return _forbidden()
        if view and view not in VIEWS:
            return JSONResponse({"kind": "bad_view", "detail": f"视图只能是 {list(VIEWS)}"}, status_code=422)
        return query("run_list", s, c, view=view, kind=kind, activity=activity, model_version=model_version, since=since, until=until,
                     min_cost=min_cost, sort=sort)

    @api.get("/runs/{id}", operation_id="get_run")
    def get_run(id: str, s=Depends(subject), c=Depends(conn)):
        if not s.has(OWNER_ROLE):
            return _forbidden()
        return query("run_detail", s, c, id=id)

    @api.post("/runs/{id}/feedback", operation_id="mark_run_wrong")
    def mark_wrong(id: str, note: str | None = Body(None, embed=True), idempotency_key: str | None = Header(None),
                   s=Depends(subject), c=Depends(conn)):
        """提问本人对已完成、已停止的问 AI 回答标“答错了”（US-1901-AC5；Q-247 第 4 项）。只记录，不改模型。"""
        if not idempotency_key:
            return JSONResponse({"kind": "idempotency", "detail": "缺少幂等键"}, status_code=422)
        row = c.execute("SELECT kind, actor_id, detail->>'status' FROM run WHERE id = %s", (id,)).fetchone() if is_uuid(id) else None
        if row is None or str(row[1]) != str(s.user_id):  # 别人的运行与不存在的结果相同
            raise web.NotVisible()
        kind, _, status = row
        if kind != "ask":
            return JSONResponse({"kind": "not_ask", "detail": "只能对问 AI 的回答标“答错了”"}, status_code=422)
        if status not in ("completed", "stopped"):
            return JSONResponse({"kind": "not_finished", "detail": "只能对已完成、已停止的回答标“答错了”"}, status_code=409)
        old = c.execute("SELECT id::text, run_id::text FROM run_feedback WHERE user_id = %s AND idempotency_key = %s",
                        (s.user_id, idempotency_key)).fetchone()
        if old:
            if old[1] != id:
                return JSONResponse({"kind": "idempotency", "detail": "同一幂等键用于不同运行"}, status_code=409)
            return {"id": old[0]}
        fid = c.execute("INSERT INTO run_feedback (run_id, user_id, verdict, note, idempotency_key) VALUES (%s, %s, 'wrong', %s, %s)"
                        " RETURNING id::text", (id, s.user_id, (note or "").strip() or None, idempotency_key)).fetchone()[0]
        return {"id": fid}

    @api.post("/runs/{id}/reveal-advisor", operation_id="reveal_run_actor")
    def reveal(id: str, reason: str = Body("", embed=True), s=Depends(subject), c=Depends(conn)):
        """查看这一运行是谁做的、谁反馈的（Q-246 第 4 项）：原因必填，先留痕再返回，同一事务。"""
        if not s.has(OWNER_ROLE):
            return _forbidden()
        if not reason.strip():
            return JSONResponse({"kind": "reason", "detail": "请写明查看原因"}, status_code=422)
        if not is_uuid(id):
            raise web.NotVisible()
        with c.transaction():
            row = c.execute("SELECT u.login FROM run r LEFT JOIN app_user u ON u.id = r.actor_id WHERE r.id = %s FOR UPDATE OF r",
                            (id,)).fetchone()
            if row is None:
                raise web.NotVisible()
            c.execute("INSERT INTO run_access (run_id, viewer_id, reason) VALUES (%s, %s, %s)", (id, s.user_id, reason.strip()))
            by = [r[0] for r in c.execute("SELECT u.login FROM run_feedback f JOIN app_user u ON u.id = f.user_id"
                                          " WHERE f.run_id = %s ORDER BY f.created_at", (id,))]
        return {"actor": row[0], "feedback_by": list(dict.fromkeys(by))}
