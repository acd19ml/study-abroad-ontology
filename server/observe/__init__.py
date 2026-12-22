"""观测台（模块设计 observe.md；Q-246、Q-247）。A 类，只读 run、llm_call，写 run_feedback、run_access。

路由：运行列表与视图、运行详情（复盘只读当时的快照，不重新调用工具或模型）、“答错了”、查看身份。
列表、详情、查看身份只给模型负责人（operator）；“答错了”只由提问本人标。默认输出不含用户 ID。
"""
from __future__ import annotations

from fastapi import Body, Depends, Header, Query
from fastapi.responses import JSONResponse

from server import auth, web

OWNER_ROLE = auth.OPERATOR
# 高费用阈值（元/运行，Q-246 第 3 项）：按运行类别配置，其余类别用缺省值；初值待实测，工单 11 重定
COST_LIMITS = {"ask": 0.2}
COST_DEFAULT = 0.02
LIMIT = 200

VIEWS = {
    "failed": "(r.outcome = 'error' OR r.detail->>'status' = 'failed')",
    "overreach": "(r.kind = 'ask' AND coalesce((r.detail->>'unsupported')::int, 0) > 0)",
    "costly": "(coalesce(l.cost, 0) >= coalesce((%(limits)s::jsonb ->> r.kind)::numeric, %(default)s))",
    "wrong": "(f.n > 0)",
}


def _forbidden():
    return JSONResponse({"kind": "forbidden", "detail": "只有模型负责人能查看运行记录"}, status_code=403)


def mount(app) -> None:
    import json

    api = app.state.api
    subject, conn = app.state.dep_subject, app.state.dep_conn
    app.state.operator_routes |= {"list_runs", "get_run", "reveal_run_actor"}

    @api.get("/runs", operation_id="list_runs")
    def list_runs(view: str | None = None, kind: str | None = None, activity: str | None = None,
                  model_version: str | None = None, since: str | None = None, until: str | None = None,
                  min_cost: float | None = None, sort: str | None = Query(None, pattern="^(time|cost)$"),
                  s=Depends(subject), c=Depends(conn)):
        if s.role != OWNER_ROLE:
            return _forbidden()
        where, args = ["true"], {"limits": json.dumps(COST_LIMITS), "default": COST_DEFAULT}
        if view:
            if view not in VIEWS:
                return JSONResponse({"kind": "bad_view", "detail": f"视图只能是 {list(VIEWS)}"}, status_code=422)
            where.append(VIEWS[view])
        for col, val, key in (("r.kind", kind, "kind"), ("r.activity_id", activity, "activity"),
                              ("r.model_version", model_version, "mv")):
            if val:
                where.append(f"{col} = %({key})s")
                args[key] = val
        if since:
            where.append("r.started_at >= %(since)s::date")
            args["since"] = since
        if until:
            where.append("r.started_at < %(until)s::date + 1")
            args["until"] = until
        if min_cost is not None:
            where.append("coalesce(l.cost, 0) >= %(min_cost)s")
            args["min_cost"] = min_cost
        order = "coalesce(l.cost, 0) DESC, r.started_at DESC" if sort == "cost" else "r.started_at DESC"
        rows = c.execute(f"""
            SELECT r.id::text, r.kind, r.activity_id, r.actor, r.via, r.outcome, r.detail->>'status',
                   coalesce((r.detail->>'unsupported')::int, 0), r.model_version, r.started_at, r.duration_ms,
                   coalesce(l.cost, 0)::float, f.n,
                   coalesce(r.detail->>'question', (SELECT question FROM conversation_message WHERE run_id = r.id))
            FROM run r
            LEFT JOIN LATERAL (SELECT sum(cost) AS cost FROM llm_call WHERE run_id = r.id) l ON true
            LEFT JOIN LATERAL (SELECT count(*) AS n FROM run_feedback WHERE run_id = r.id) f ON true
            WHERE {" AND ".join(where)} ORDER BY {order} LIMIT {LIMIT}""", args).fetchall()
        keys = ("id", "kind", "activity_id", "actor", "via", "outcome", "status", "unsupported", "model_version",
                "started_at", "duration_ms", "cost", "feedback", "question")
        out: list[dict] = [dict(zip(keys, r)) for r in rows]
        hidden = _hidden(c, [x["id"] for x in out if x["kind"] == "ask"])
        for x in out:
            x["hidden"], x["hidden_at"] = x["id"] in hidden, hidden.get(x["id"])
        # 筛选的选项取全部运行中出现过的，不随当前筛选变少；版本按最近用过的在前
        versions = c.execute("SELECT model_version FROM run GROUP BY 1 ORDER BY max(started_at) DESC").fetchall()
        activities = c.execute("SELECT DISTINCT activity_id FROM run WHERE activity_id IS NOT NULL ORDER BY 1").fetchall()
        return {"runs": out, "options": {"model_versions": [r[0] for r in versions], "activities": [r[0] for r in activities]}}

    @api.get("/runs/{id}", operation_id="get_run")
    def get_run(id: str, s=Depends(subject), c=Depends(conn)):
        if s.role != OWNER_ROLE:
            return _forbidden()
        row = c.execute("SELECT kind, activity_id, actor, via, request, outcome, detail, model_version, parent_run_id::text,"
                        " started_at, duration_ms FROM run WHERE id = %s", (id,)).fetchone() if _is_uuid(id) else None
        if row is None:
            raise web.NotVisible()
        kind, activity_id, actor, via, request, outcome, detail, mv, parent, started, ms = row
        calls = [dict(zip(("task", "model", "tokens_in", "tokens_out", "duration_ms", "cost", "retries", "outcome", "error", "at"), r))
                 for r in c.execute("SELECT task, model, tokens_in, tokens_out, duration_ms, cost::float, retries, outcome, error, at"
                                    " FROM llm_call WHERE run_id = %s ORDER BY at, id", (id,))]
        steps = detail.get("steps") if isinstance(detail.get("steps"), list) else []
        pending = iter(calls)
        steps = [{**st, "label": st.get("tool") or st.get("label"),
                  **({"cost": next(pending, {}).get("cost")} if st.get("actor") == "AI" else {})} for st in steps]
        out = {**{k: v for k, v in detail.items() if k != "steps"},
               "id": id, "kind": kind, "activity_id": activity_id, "actor": actor, "via": via, "request": request,
               "outcome": outcome, "model_version": mv, "parent_run_id": parent, "started_at": started, "duration_ms": ms,
               "steps": steps, "llm_calls": calls, "cost": sum(x["cost"] for x in calls),
               "feedback": [dict(zip(("verdict", "note", "created_at"), r)) for r in c.execute(
                   "SELECT verdict, note, created_at FROM run_feedback WHERE run_id = %s ORDER BY created_at", (id,))],
               "conversation": [], "hidden": False, "hidden_at": None}
        if kind == "ask":
            out["conversation"] = [dict(zip(("question", "status", "run_id", "created_at"), r)) for r in c.execute(
                "SELECT question, status, run_id::text, created_at FROM conversation_message WHERE conversation_id ="
                " (SELECT conversation_id FROM conversation_message WHERE run_id = %s) ORDER BY seq", (id,))]
            hidden = _hidden(c, [id])
            out["hidden"], out["hidden_at"] = id in hidden, hidden.get(id)
        return out

    @api.post("/runs/{id}/feedback", operation_id="mark_run_wrong")
    def mark_wrong(id: str, note: str | None = Body(None, embed=True), idempotency_key: str | None = Header(None),
                   s=Depends(subject), c=Depends(conn)):
        """提问本人对已完成、已停止的问 AI 回答标“答错了”（US-1901-AC5；Q-247 第 4 项）。只记录，不改模型。"""
        if not idempotency_key:
            return JSONResponse({"kind": "idempotency", "detail": "缺少幂等键"}, status_code=422)
        row = c.execute("SELECT kind, actor_id, detail->>'status' FROM run WHERE id = %s", (id,)).fetchone() if _is_uuid(id) else None
        if row is None:
            raise web.NotVisible()
        kind, owner, status = row
        if kind != "ask":
            return JSONResponse({"kind": "not_ask", "detail": "只能对问 AI 的回答标“答错了”"}, status_code=422)
        if str(owner) != str(s.user_id):
            return JSONResponse({"kind": "forbidden", "detail": "只能对自己提问的回答标“答错了”"}, status_code=403)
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
        if s.role != OWNER_ROLE:
            return _forbidden()
        if not reason.strip():
            return JSONResponse({"kind": "reason", "detail": "请写明查看原因"}, status_code=422)
        if not _is_uuid(id):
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


def _is_uuid(v: str) -> bool:
    import uuid
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


def _hidden(c, run_ids):
    from server.ask_ai import hidden_runs
    return hidden_runs(c, run_ids) if run_ids else {}
