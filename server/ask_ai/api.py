"""问 AI 的接口（模块设计 ask_ai.md；回答协议 docs/design/implementation/modules/ask_ai/ask-ai-answer.md）。B 类，写 conversation、conversation_message。

路由：会话的新建、列出、隐藏，焦点，消息的取回、发问（SSE）、继续、重新回答、断线续传、停止。都核对会话归属。
一问在网页进程内的后台线程执行，SSE 连接只是订阅；连接断开不取消运行。进程启动时把遗留的“生成中”标为失败。
"""
from __future__ import annotations

import json
import threading
from uuid import UUID

import psycopg
from fastapi import Body, Depends, Header
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg.types.json import Jsonb

from server import schema, views, web
from server.ask_ai import compaction, context
from server.ask_ai.runtime import Ask, Asked, Run, new_ids
from server.ask_ai.stream import Events
from server.auth import Subject
from server.mask import mask_of, restore, visible
from server.observe import cases, steps
from server.redis import Unavailable
from server.registration import OWN
from server.scope import WITH, Closed

PER_MINUTE, PER_DAY = 5, 200  # 每人提问次数的上限（Q-290），继续和重新回答也算
LONGEST = 20_000  # 问题的字数上限（ask-ai-run.md 第 4.3 节）
RESTARTED = {"step": "服务重启", "source": "本系统", "kind": "回答中断", "actions": ["resume", "rerun"]}


def mark_stale(db_url: str) -> None:
    """进程重启：遗留的“生成中”消息标为失败，可以继续或重新回答（ask_ai.md 第 3 节）。"""
    said = f"{RESTARTED['step']}：{RESTARTED['kind']}"
    with psycopg.connect(db_url) as c:
        steps.interrupt(c, said)
        compaction.mark_stale(c)
        c.execute("UPDATE conversation_message SET status = 'failed', failed_step = %s, failure = %s, finished_at = now() WHERE status = 'generating'",
                  (said, Jsonb(RESTARTED)))


def mount(app, ask: Ask | None) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn
    runs: dict[str, Run] = {}
    events = Events(app.state.redis)
    compactor = compaction.Compactor(ask, app.state.db_url, lambda c: mask_of(app.state.registry, c)) if ask else None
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
        """自己的会话，最近更新的在前。"""
        rows = ctx.conn.execute("""SELECT v.id, v.updated_at, (SELECT question FROM conversation_message m WHERE m.conversation_id = v.id
                                                               ORDER BY seq LIMIT 1)
                                   FROM conversation v WHERE owner_id = %s AND NOT hidden ORDER BY updated_at DESC""", (ctx.subject.user_id,))
        return {"conversations": [{"id": str(i), "updated_at": u, "title": t} for i, u, t in rows]}

    @q.query("conversation_messages", OWN)
    def message_list(ctx, id):
        (focus,) = own(ctx.conn, id, ctx.subject)
        rows = ctx.conn.execute("SELECT m.id::text, m.question, m.focus, m.filters, m.status, m.parts, m.run_id::text, m.failed_step, m.failure, m.created_at,"
                                " CASE WHEN r.expired_at IS NULL THEN r.detail->'graph' END,"
                                " EXISTS (SELECT 1 FROM run_evaluation f WHERE f.run_id = m.run_id AND f.source = 'asker' AND f.user_id = %s), r.expired_at IS NOT NULL"
                                " FROM conversation_message m LEFT JOIN run r ON r.id = m.run_id"
                                " WHERE m.conversation_id = %s ORDER BY m.seq", (ctx.subject.user_id, id)).fetchall()
        keys = ("id", "question", "focus", "filters", "status", "parts", "run_id", "failed_step", "failure", "created_at", "graph", "marked_wrong", "expired")
        out: list[dict] = [dict(zip(keys, r)) for r in rows]
        done = steps.saved(ctx.conn, [m["run_id"] for m in out if m["run_id"] and not m["expired"]])
        back = visible(app.state.registry, ctx.conn, q.scope(ctx.subject, closed=WITH))  # 步骤取自运行记录，里面是代号
        for k, m in enumerate(out):
            m["steps"] = restore(done[m["run_id"]]["steps"], back) if m["run_id"] in done else None
            if m["failure"] and k < len(out) - 1:  # 后面已有新的问答，不能再改动这一问
                m["failure"] = {**m["failure"], "actions": []}
        return {"focus": focus, "messages": out, **_context(ctx, id)}

    def _context(ctx, cid: str) -> dict:
        """会话的消耗、上下文已用占比，和压缩过的位置。"""
        rows = ctx.conn.execute("SELECT id::text, until_seq, status, summarized FROM conversation_compaction WHERE conversation_id = %s AND status <> 'failed' ORDER BY started_at", (cid,)).fetchall()
        meter = steps.consumption(ctx.conn, cid)
        if ask and ask.context:
            meter |= {"limit": ask.context, "used": compaction.state(ctx.conn, cid, mask_of(app.state.registry, ctx.conn)).used}
        return {"meter": meter, "compacting": any(r[2] == "running" for r in rows),
                "compactions": [{"id": i, "until": u, "summarized": s} for i, u, st, s in rows if st == "done"]}

    @q.query("conversation_compaction", OWN)
    def conversation_compaction(ctx, id: str, compaction_id: str):
        own(ctx.conn, id, ctx.subject)
        row = ctx.conn.execute("SELECT message FROM conversation_compaction WHERE id::text = %s AND conversation_id = %s AND status = 'done'", (compaction_id, id)).fetchone()
        if row is None:
            raise web.NotVisible()
        return restore(compaction.sections(row[0]), visible(app.state.registry, ctx.conn, q.scope(ctx.subject, closed=WITH)))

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
        ctx = q.context(s, c, closed=WITH)  # 只定位，不给内容；停用的由目标页说明
        found = o and ctx.at.home(o.name, id, set(pages.split(",")))
        if found is None or not any(ctx.reads(x.name) for x in p.objects().values() if found["类型"] in (x.id, x.name)):
            raise web.NotVisible()
        return found

    @api.get("/conversations/{id}/messages", operation_id="conversation_messages")
    def messages(id: str, s=Depends(subject), c=Depends(conn)):
        return q.run("conversation_messages", s, c, id=id)

    @api.post("/conversations/{id}/messages", operation_id="ask")
    def send(id: str, question: str = Body(embed=True, min_length=1), focus: list | None = Body(None, embed=True),
             filters: dict | None = Body(None, embed=True), idempotency_key: str | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """filters：在上一个回答的组件上改过的筛选 {part: 组件编号, values: 条件}。"""
        own(c, id, s)
        if len(question) > LONGEST:
            return JSONResponse({"kind": "too_long", "detail": f"问题最多 {LONGEST} 字，超出 {len(question) - LONGEST} 字"}, status_code=422)
        if idempotency_key:
            old = c.execute("SELECT id::text FROM conversation_message WHERE conversation_id = %s AND idempotency_key = %s", (id, idempotency_key)).fetchone()
            if old is not None:
                return replay(c, old[0])
        if (gone := unusable(c, s, focus)) or (gone := over(s)):
            return gone
        try:
            narrowed = filtered(c, s, id, filters) if filters else None
        except views.Stop as stop:
            return JSONResponse({"kind": "filters", "detail": "；".join(e["原因"] for e in stop.result["错误"])}, status_code=422)
        mid, rid = new_ids()
        try:
            with c.transaction():
                seq = c.execute("SELECT coalesce(max(seq), 0) + 1 FROM conversation_message WHERE conversation_id = %s",
                                (id,)).fetchone()[0]
                c.execute("INSERT INTO conversation_message (id, conversation_id, seq, question, focus, model_version, status, run_id,"
                          " idempotency_key, filters) VALUES (%s, %s, %s, %s, %s, %s, 'generating', %s, %s, %s)",
                          (mid, id, seq, question, Jsonb(focus) if focus else None, p.version, rid, idempotency_key, Jsonb(narrowed) if narrowed else None))
                c.execute("UPDATE conversation SET updated_at = now() WHERE id = %s", (id,))
        except psycopg.errors.UniqueViolation:
            return JSONResponse({"kind": "busy", "detail": "上一问还在生成，先停止再发问"}, status_code=409)
        return start(c, s, id, mid)

    def unusable(c, s, focus: list | None):
        """当前对象已经停用，或已不存在：不能再以它提问，请换一个。"""
        ctx = q.context(s, c)
        for f in focus or []:
            obj = f.get("类型")
            if not obj or not p.has_object(obj) or ctx.scope.visible(c, obj, f.get("id")):
                continue
            why = "已经不存在，或你不能查看"
            try:
                q.stop_closed(s, c, obj, f.get("id"))
            except Closed as ex:
                why = ex.how.state
            return JSONResponse({"kind": "focus", "detail": f"当前对象“{f.get('名称') or obj}”{why}，请换一个对象或去掉后再问"}, status_code=409)
        return None

    def filtered(c, s, cid: str, given: dict) -> dict:
        """核对筛选属于会话的最后一次回答，按提问人的权限重新查询，得到条数。页面只传条件，不传结果。"""
        def wrong(why):
            return views.invalid([views.error("filters", why)])
        last = c.execute("SELECT parts FROM conversation_message WHERE conversation_id = %s ORDER BY seq DESC LIMIT 1", (cid,)).fetchone()
        part = next((x for x in (last[0] if last else None) or [] if x["type"] == "component" and x.get("id") and x["id"] == given.get("part")), None)
        component = part and next((x for x in q.components().values() if x.key == part["component"]), None)
        values = given.get("values")
        if not component or not component.filters or not isinstance(values, dict):
            raise wrong("筛选不属于最后一次回答")
        names = {key: name for name, key in component.filters.items()}
        if unknown := [k for k in values if k not in names]:
            raise wrong(f"没有这个条件：{'、'.join(unknown)}")
        asked = {names[k]: x for k, x in values.items() if x not in (None, "")}
        if bad := schema.errors(component.takes["筛选"], asked):
            raise views.invalid(bad)
        try:
            said = component.fn(q.context(s, c), {"筛选": asked})[1]
        except views.Stop as stop:
            if stop.result["状态"] != views.NOT_FOUND:
                raise
            said = "没有符合条件的"
        return {"component": component.name, "filters": views.shown(asked), "summary": said}

    def over(s):
        """没有配置，或超过提问次数：不执行。"""
        if ask is None:
            return JSONResponse({"kind": "unavailable", "detail": "问 AI 还没配置大模型"}, status_code=503)
        limits = app.state.limits
        if limits.add("ask-minute", s.user_id, 60) > PER_MINUTE:
            return JSONResponse({"kind": "too_many", "detail": f"一分钟最多问 {PER_MINUTE} 次，请稍后再问"}, status_code=429)
        if limits.add("ask-day", s.user_id, 86400) > PER_DAY:
            return JSONResponse({"kind": "too_many", "detail": f"一天最多问 {PER_DAY} 次"}, status_code=429)
        return None

    def start(c, s, cid: str, mid: str, **how):
        """执行已写入的一问：组成发送的内容，交给后台线程。"""
        compact = compactor
        assert ask is not None and compact is not None
        question, focus, narrowed, seq, rid, sent, used = c.execute("SELECT m.question, m.focus, m.filters, m.seq, m.run_id::text, m.sent_question, r.compaction_id::text"
                                                          " FROM conversation_message m LEFT JOIN run r ON r.id = m.run_id WHERE m.id = %s", (mid,)).fetchone()
        mask, actor = mask_of(app.state.registry, c), (s.user_id, grants.role_for(s.roles, grants.interfaces["ask"]))
        now = compaction.latest(c, cid) if not how.get("resume") else used and c.execute("SELECT id::text, until_seq, message FROM conversation_compaction WHERE id = %s", (used,)).fetchone()
        history, seen = context.history(c, cid, seq, mask, now[1] if now else 0)
        if sent is None:
            notes = [x for t in context.types_of(focus) if t not in seen and (x := ask.describe_type(t))]
            notes += [context.filters_text(narrowed)] if narrowed else []
            sent = mask(context.question_text(question, focus, notes))
            c.execute("UPDATE conversation_message SET sent_question = %s WHERE id = %s", (sent, mid))
        events.clear(mid)

        def shrink(why, check, starting) -> Asked | None:
            if why == "before" and compact.share(cid) < compact.policy.before:
                return None
            starting()
            if not compact.first(cid, why, actor, p.version, check):
                return None
            with psycopg.connect(app.state.db_url) as c2:
                got = compaction.latest(c2, cid)
                return Asked(sent, context.history(c2, cid, seq, mask, got[1] if got else 0)[0], (got[0], got[2]) if got else None)
        run = Run(ask, app.state.db_url, mid, rid, question, focus, Asked(sent, history, (now[0], now[2]) if now else None), p.version, describe, actor, context=app, roles=s.roles,
                  mask=mask, shown=visible(app.state.registry, c, q.scope(s, closed=WITH)), publish=events.publisher(mid),
                  shrink=shrink, **how)
        runs[mid] = run

        def work():
            try:
                run.execute()
            finally:
                runs.pop(mid, None)
            compact.later(cid, actor, p.version)
        threading.Thread(target=work, daemon=True, name=f"ask-{mid}").start()
        return stream(run.subscribe())

    def sse(evs):
        for n, kind, data in evs:
            yield f"id: {n}\nevent: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"

    def stream(evs):
        return StreamingResponse(sse(evs), media_type="text/event-stream", headers={"cache-control": "no-cache"})

    def replay(c, mid: str, whole: bool = True):
        """同一幂等键重发：还在生成的接着订阅；已结束的按保存的回答回放。whole=False：只告诉页面已经结束，由它重新读取会话。"""
        run = runs.get(mid)
        if run is not None:
            return stream(run.subscribe())
        status, parts, rid, failure = c.execute("SELECT status, parts, run_id::text, failure FROM conversation_message WHERE id = %s", (mid,)).fetchone()
        end = {"run_id": rid, "status": status, "message": mid} | ({"failed_step": f"{failure['step']}：{failure['kind']}", "failure": failure} if failure else {})
        return stream((k, *e) for k, e in enumerate([(x["type"], {**x, "message": mid}) for x in parts if whole] + [("end", end)], 1))

    def again(c, s, cid: str, mid: str, key: str | None, action: str):
        """继续或重新回答：只对会话最后一问，并且它失败了；同一幂等键只执行一次。"""
        own(c, cid, s)
        if not key:
            return JSONResponse({"kind": "idempotency", "detail": "缺少幂等键"}, status_code=422)
        row = c.execute("SELECT status, failure, action_key, seq = (SELECT max(seq) FROM conversation_message WHERE conversation_id = m.conversation_id)"
                        " FROM conversation_message m WHERE id::text = %s AND conversation_id = %s", (mid, cid)).fetchone()
        if row is None:
            raise web.NotVisible()
        status, failure, used, last = row
        if used == key:
            return replay(c, mid)
        if status != "failed" or not last:
            return JSONResponse({"kind": "not_failed" if status != "failed" else "not_last",
                                 "detail": "只有失败的回答可以继续" if status != "failed" else "后面已有新的问答，请重新提问"}, status_code=409)
        if action not in (failure or {"actions": ["rerun"]})["actions"]:
            return JSONResponse({"kind": "not_possible", "detail": "这次失败不能这样恢复"}, status_code=409)
        if refused := over(s):
            return refused
        rid = new_ids()[0] if action == "rerun" else None
        taken = c.execute("UPDATE conversation_message SET status = 'generating', action_key = %s, run_id = coalesce(%s, run_id), model_version = %s, failure = NULL,"
                          " failed_step = NULL WHERE id = %s AND status = 'failed' AND action_key IS NOT DISTINCT FROM %s RETURNING 1",
                          (key, rid, p.version, mid, used)).fetchone()
        if taken is None:
            return JSONResponse({"kind": "busy", "detail": "正在执行"}, status_code=409)
        return start(c, s, cid, mid, **({"resume": True} if action == "resume" else {"again": True}))

    @api.get("/conversations/{id}/compactions/{compaction_id}", operation_id="conversation_compaction")
    def compacted(id: str, compaction_id: str, s=Depends(subject), c=Depends(conn)):
        """较早问答压缩后的内容：用户的原话和归纳。"""
        return q.run("conversation_compaction", s, c, id=id, compaction_id=compaction_id)

    @api.post("/conversations/{id}/messages/{message_id}/resume", operation_id="resume_answer")
    def resume(id: str, message_id: str, idempotency_key: str | None = Header(None), s=Depends(subject), c=Depends(conn)):
        return again(c, s, id, message_id, idempotency_key, "resume")

    @api.post("/conversations/{id}/messages/{message_id}/rerun", operation_id="rerun_answer")
    def rerun(id: str, message_id: str, idempotency_key: str | None = Header(None), s=Depends(subject), c=Depends(conn)):
        return again(c, s, id, message_id, idempotency_key, "rerun")

    @api.post("/runs/{id}/recheck", operation_id="recheck_answer")
    def recheck(id: UUID, s=Depends(subject), c=Depends(conn)):
        """改正后用原来的问题再问一次（observe.md 3.5；US-1902-AC9）：按原提问人的权限查询，不写会话，结果在观测台看。"""
        run_id, key = str(id), f"recheck:{id}"
        try:
            with c.transaction():
                if not cases.ready(c, run_id):
                    raise web.NotVisible()
        except cases.Refused as no:
            return JSONResponse({"kind": no.kind, "detail": no.detail}, status_code=no.status)
        if ask is None:
            return JSONResponse({"kind": "unavailable", "detail": "问 AI 还没配置大模型"}, status_code=503)
        row = c.execute("SELECT m.conversation_id::text, m.seq, m.question, m.focus, m.sent_question, r.compaction_id::text, r.expired_at IS NOT NULL, u.id::text, u.login, u.roles, u.disabled_at"
                        " FROM run r JOIN conversation_message m ON m.run_id = r.id JOIN app_user u ON u.id = r.actor_id WHERE r.id = %s", (run_id,)).fetchone()
        if row is None or row[6]:
            return JSONResponse({"kind": "expired", "detail": "原来的提问已删除，不能再问"}, status_code=409)
        cid, seq, question, focus, sent, used, _, uid, name, roles, off = row
        who = Subject(uid, name, tuple(roles))
        if off or not any(grants.allows((r,), grants.interfaces["ask"]) for r in roles):
            return JSONResponse({"kind": "no_asker", "detail": "提问人的账号已停用或不能再提问，无法按其权限再问"}, status_code=409)
        if key in runs or c.execute("SELECT 1 FROM run WHERE recheck_of = %s AND outcome IS NULL", (run_id,)).fetchone():
            return JSONResponse({"kind": "busy", "detail": "正在回答"}, status_code=409)
        mask, actor = mask_of(app.state.registry, c), (uid, grants.role_for(roles, grants.interfaces["ask"]))
        before = used and c.execute("SELECT id::text, until_seq, message FROM conversation_compaction WHERE id = %s", (used,)).fetchone()
        history, _ = context.history(c, cid, seq, mask, before[1] if before else 0)
        run = Run(ask, app.state.db_url, None, new_ids()[1], question, focus, Asked(sent, history, (before[0], before[2]) if before else None), p.version, describe, actor,
                  context=app, roles=who.roles, mask=mask, shown=visible(app.state.registry, c, q.scope(who, closed=WITH)), recheck_of=run_id)
        runs[key] = run

        def work():
            try:
                run.execute()
            finally:
                runs.pop(key, None)
        threading.Thread(target=work, daemon=True, name=key).start()
        return {"run_id": run.run_id}

    @api.get("/conversations/{id}/messages/{message_id}/events", operation_id="answer_events")
    def after_disconnect(id: str, message_id: str, after: int = 0, s=Depends(subject), c=Depends(conn)):
        """断线后从 after 之后接着接收。"""
        own(c, id, s)
        row = c.execute("SELECT status FROM conversation_message WHERE id::text = %s AND conversation_id = %s", (message_id, id)).fetchone()
        if row is None:
            raise web.NotVisible()
        found = events.read(message_id, after, lambda: message_id in runs)
        try:
            first = next(found, None)
        except Unavailable:
            if row[0] != "generating":
                return replay(c, message_id, whole=False)
            return JSONResponse({"kind": "no_replay", "detail": "现在不能接着显示，回答完成后可以查看"}, status_code=503)

        def rest():
            if first:
                yield first
            try:
                yield from found
            except Unavailable:
                return  # 页面按断线处理，再次来取
        return stream(rest())

    @api.post("/conversations/{id}/messages/{message_id}/stop", operation_id="stop_answer")
    def stop(id: str, message_id: str, s=Depends(subject), c=Depends(conn)):
        own(c, id, s)
        run = runs.get(message_id)
        if run is not None:
            run.stop_flag.set()
        return {"ok": True}
