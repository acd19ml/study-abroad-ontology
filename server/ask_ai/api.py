"""问 AI 的接口（模块设计 ask_ai.md；回答协议 docs/design/implementation/modules/ask_ai/ask-ai-answer.md）。B 类，写 conversation、conversation_message。

路由：会话的新建、列出、隐藏，焦点，消息的取回、发问（SSE）、停止。都核对会话归属。
一问在网页进程内的后台线程执行，SSE 连接只是订阅；连接断开不取消运行。进程启动时把遗留的“生成中”标为失败。
"""
from __future__ import annotations

import json
import threading

import psycopg
from fastapi import Body, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg.types.json import Jsonb

from server import web
from server.ask_ai.runtime import Ask, Run, new_ids
from server.mask import mask_of, restore, visible
from server.registration import OWN

PER_MINUTE, PER_DAY = 5, 200  # 每人提问次数的上限（Q-290）
HISTORY = 6  # 追问时带上的前几问（问题与文字回答）


def mark_stale(db_url: str) -> None:
    """进程重启：遗留的“生成中”消息标为失败，用户可重发（ask_ai.md 第 3 节）。"""
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("UPDATE conversation_message SET status = 'failed', failed_step = '服务重启，回答中断',"
                  " finished_at = now() WHERE status = 'generating'")


def mount(app, ask: Ask | None) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn
    runs: dict[str, Run] = {}
    app.state.ask_runs = runs
    app.router.on_startup.append(lambda: mark_stale(app.state.db_url))  # 启动时，不在构造时连库（生成 OpenAPI 不需要库）

    def own(c, cid, s):
        r = c.execute("SELECT focus FROM conversation WHERE id::text = %s AND owner_id = %s AND NOT hidden", (cid, s.user_id)).fetchone()
        if r is None:
            raise web.NotVisible()
        return r

    q, grants = app.state.query, app.state.registry.grants

    @q.query("conversation_list", OWN)
    def conversation_list(ctx):
        rows = ctx.conn.execute("""SELECT v.id, v.updated_at, (SELECT question FROM conversation_message m WHERE m.conversation_id = v.id
                                                               ORDER BY seq LIMIT 1)
                                   FROM conversation v WHERE owner_id = %s AND NOT hidden ORDER BY updated_at DESC""", (ctx.subject.user_id,))
        return {"conversations": [{"id": str(i), "updated_at": u, "title": t} for i, u, t in rows]}

    @q.query("conversation_messages", OWN)
    def message_list(ctx, id):
        (focus,) = own(ctx.conn, id, ctx.subject)
        rows = ctx.conn.execute("SELECT m.id, m.question, m.focus, m.status, m.parts, m.run_id, m.failed_step, m.created_at,"
                                " CASE WHEN r.expired_at IS NULL AND jsonb_typeof(r.detail->'steps') = 'array' THEN r.detail->'steps' END,"  # 早期的运行只记了步数
                                " CASE WHEN r.expired_at IS NULL THEN r.detail->'graph' END,"
                                " EXISTS (SELECT 1 FROM run_feedback f WHERE f.run_id = m.run_id AND f.user_id = %s), r.expired_at IS NOT NULL"
                                " FROM conversation_message m LEFT JOIN run r ON r.id = m.run_id"
                                " WHERE m.conversation_id = %s ORDER BY m.seq", (ctx.subject.user_id, id))
        keys = ("id", "question", "focus", "status", "parts", "run_id", "failed_step", "created_at", "steps", "graph", "marked_wrong", "expired")
        back = visible(app.state.registry, ctx.conn, ctx.scope)  # 步骤取自运行记录，里面是代号
        return {"focus": focus, "messages": [dict(zip(keys, (str(r[0]), *r[1:5], r[5] and str(r[5]), *r[6:8], restore(r[8], back), *r[9:]))) for r in rows]}

    def describe(ids):
        return app.state.semantic.describe(ids)["items"]

    @api.post("/conversations", operation_id="create_conversation")
    def create_conversation(focus: list | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        cid = c.execute("INSERT INTO conversation (owner_id, focus) VALUES (%s, %s) RETURNING id",
                        (s.user_id, Jsonb(focus) if focus else None)).fetchone()[0]
        return {"id": str(cid)}

    @api.get("/conversations", operation_id="list_conversations")
    def list_conversations(s=Depends(subject), c=Depends(conn)):
        return q.run("conversation_list", s, c)

    @api.put("/conversations/{id}/focus", operation_id="save_focus")
    def save_focus(id: str, focus: list | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        own(c, id, s)
        c.execute("UPDATE conversation SET focus = %s, updated_at = now() WHERE id = %s", (Jsonb(focus) if focus else None, id))
        return {"ok": True}

    @api.delete("/conversations/{id}", operation_id="hide_conversation")
    def hide_conversation(id: str, s=Depends(subject), c=Depends(conn)):
        own(c, id, s)
        c.execute("UPDATE conversation SET hidden = true, hidden_at = now() WHERE id = %s", (id,))
        return {"ok": True}

    @api.get("/instances/{object}/{id}/home", operation_id="locate_instance")
    def locate(object: str, id: str, pages: str, s=Depends(subject), c=Depends(conn)):
        """对话中的对象在哪个页面看：pages 是有页面的对象编号（逗号分隔），返回自己或最近的一个。"""
        o = next((o for o in p.objects().values() if object in (o.name, o.id)), None)
        ctx = q.context(s, c)
        found = o and ctx.at.home(o.name, id, set(pages.split(",")))
        if found is None or not any(ctx.reads(x.name) for x in p.objects().values() if found["类型"] in (x.id, x.name)):
            raise web.NotVisible()
        return found

    @api.get("/conversations/{id}/messages", operation_id="conversation_messages")
    def messages(id: str, s=Depends(subject), c=Depends(conn)):
        return q.run("conversation_messages", s, c, id=id)

    @api.post("/conversations/{id}/messages", operation_id="ask")
    def send(request: Request, id: str, question: str = Body(embed=True, min_length=1), focus: list | None = Body(None, embed=True),
             idempotency_key: str | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        own(c, id, s)
        if idempotency_key:
            old = c.execute("SELECT id, status, parts, run_id, failed_step FROM conversation_message"
                            " WHERE conversation_id = %s AND idempotency_key = %s", (id, idempotency_key)).fetchone()
            if old is not None:
                return replay(*old)
        if ask is None:
            return JSONResponse({"kind": "unavailable", "detail": "问 AI 还没配置大模型"}, status_code=503)
        limits = app.state.limits
        if limits.add("ask-minute", s.user_id, 60) > PER_MINUTE:
            return JSONResponse({"kind": "too_many", "detail": f"一分钟最多问 {PER_MINUTE} 次，请稍后再问"}, status_code=429)
        if limits.add("ask-day", s.user_id, 86400) > PER_DAY:
            return JSONResponse({"kind": "too_many", "detail": f"一天最多问 {PER_DAY} 次"}, status_code=429)
        mid, rid = new_ids()
        try:
            with c.transaction():
                seq = c.execute("SELECT coalesce(max(seq), 0) + 1 FROM conversation_message WHERE conversation_id = %s",
                                (id,)).fetchone()[0]
                c.execute("INSERT INTO conversation_message (id, conversation_id, seq, question, focus, model_version, status, run_id,"
                          " idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, 'generating', %s, %s)",
                          (mid, id, seq, question, Jsonb(focus) if focus else None, p.version, rid, idempotency_key))
                c.execute("UPDATE conversation SET updated_at = now() WHERE id = %s", (id,))
        except psycopg.errors.UniqueViolation:
            return JSONResponse({"kind": "busy", "detail": "上一问还在生成，先停止再发问"}, status_code=409)
        history = [(asked, "\n\n".join(x["markdown"] for x in parts if x["type"] == "text")) for asked, parts in c.execute(
            "SELECT question, parts FROM conversation_message WHERE conversation_id = %s AND seq < %s AND status = 'completed'"
            " ORDER BY seq DESC LIMIT %s", (id, seq, HISTORY)).fetchall()[::-1]]
        run = Run(ask, app.state.db_url, mid, rid, question, focus, history, p.version, describe,
                  (s.user_id, grants.role_for(s.roles, grants.interfaces["ask"])), context=app, roles=s.roles,
                  mask=mask_of(app.state.registry, c), shown=visible(app.state.registry, c, q.scope(s)))
        runs[mid] = run
        threading.Thread(target=run.execute, daemon=True, name=f"ask-{mid}").start()
        return subscribe(run)

    def sse(events):
        for kind, data in events:
            yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"

    def subscribe(run: Run):
        def stream():
            try:
                yield from sse(run.subscribe())
            finally:
                if run.finished:
                    runs.pop(run.message_id, None)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"cache-control": "no-cache"})

    def replay(mid, status, parts, rid, failed):
        """同一幂等键重发：还在生成的接着订阅；已结束的按保存的回答回放。"""
        mid = str(mid)
        if mid in runs:
            return subscribe(runs[mid])
        end = {"run_id": str(rid), "status": status, "message": mid} | ({"failed_step": failed} if failed else {})
        evs = [(x["type"], {**x, "message": mid}) for x in parts] + [("end", end)]
        return StreamingResponse(sse(evs), media_type="text/event-stream", headers={"cache-control": "no-cache"})

    @api.post("/conversations/{id}/messages/{message_id}/stop", operation_id="stop_answer")
    def stop(id: str, message_id: str, s=Depends(subject), c=Depends(conn)):
        own(c, id, s)
        run = runs.get(message_id)
        if run is not None:
            run.stop_flag.set()
        return {"ok": True}
