"""观测台（模块设计 observe.md；Q-246、Q-247）。A 类，读 run、llm_call，写 run_evaluation、run_attribution、exam_case、run_access。

路由：运行列表与视图、运行详情（复盘只读当时的快照，不重新调用工具或模型）、整段对话、“答错了”、抽查、归因与考题、提问统计、通知、查看身份。
再问一次在 ask_ai/api.py。
列表、详情、查看身份只给有权限的（授权表）；“答错了”只由提问本人标。默认输出不含用户 ID，登记过的名称换成代号。
"""
from __future__ import annotations

from uuid import UUID

from fastapi import Body, Depends, Query
from fastapi.responses import JSONResponse

from server import web
from server.mask import restore
from server.observe import cases, draft, evaluation, lookup, queries, retention, stats
from server.observe.queries import VIEWS, is_uuid
from server.observe.topics import Topics
from server.version import app_version


def mount(app) -> None:
    api = app.state.api
    subject, conn = app.state.dep_subject, app.state.dep_conn
    app.state.topics = Topics(app.state.semantic)
    app.state.cost_alert = getattr(getattr(app.state.llm, "config", None), "alert", None)
    queries.register(app.state.query, app.state)
    stats.register(app.state.query, app.state)
    app.state.task_kinds[evaluation.DRAFT] = draft.handler(app)
    app.state.task_kinds[retention.KIND] = retention.handler(app.state.clock)
    app.state.daily_kinds.add(retention.KIND)
    query = app.state.query.run

    @api.get("/runs", operation_id="list_runs")
    def list_runs(view: str | None = None, kind: str | None = None, activity: str | None = None,
                  model_version: str | None = None, since: str | None = None, until: str | None = None,
                  min_cost: float | None = None, type: str | None = None, batch: int = Query(1, ge=1), sort: str | None = Query(None, pattern="^(time|cost)$"),
                  s=Depends(subject), c=Depends(conn)):
        if view and view not in VIEWS:
            return JSONResponse({"kind": "bad_view", "detail": f"视图只能是 {list(VIEWS)}"}, status_code=422)
        return query("run_list", s, c, view=view, kind=kind, activity=activity, model_version=model_version, since=since, until=until,
                     min_cost=min_cost, sort=sort, type=type, batch=batch)

    @api.get("/runs/{id}", operation_id="get_run")
    def get_run(id: str, s=Depends(subject), c=Depends(conn)):
        return query("run_detail", s, c, id=id)

    @api.get("/runs/{id}/thread", operation_id="run_thread")
    def run_thread(id: str, s=Depends(subject), c=Depends(conn)):
        """这次运行所在的整段对话，只读，隐去名称。"""
        return query("run_thread", s, c, id=id)

    @api.get("/questions", operation_id="question_stats")
    def question_stats(since: str | None = None, until: str | None = None, s=Depends(subject), c=Depends(conn)):
        return query("question_stats", s, c, since=since, until=until)

    @api.get("/attributions", operation_id="attribution_list")
    def attribution_list(s=Depends(subject), c=Depends(conn)):
        return query("attribution_list", s, c)

    @api.get("/notices", operation_id="notice_list")
    def notice_list(s=Depends(subject), c=Depends(conn)):
        return query("notice_list", s, c)

    @api.get("/my-feedback", operation_id="my_feedback")
    def my_feedback(s=Depends(subject), c=Depends(conn)):
        return query("my_feedback", s, c)

    def refused(kind: str, detail: str, status: int = 409):
        return JSONResponse({"kind": kind, "detail": detail}, status_code=status)

    def finished(c, id: str, owner: str | None = None):
        """核对这是一次已结束、内容还在的问 AI 回答，返回（状态，不能评价时的回应）。owner：只能是他本人的。"""
        row = c.execute("SELECT kind, actor_id::text, detail->>'status', expired_at, recheck_of FROM run WHERE id = %s FOR UPDATE", (id,)).fetchone() if is_uuid(id) else None
        if row is None or owner and row[1] != owner:  # 别人的运行与不存在的结果相同
            raise web.NotVisible()
        kind, _, status, expired, recheck_of = row
        if kind != "ask" or recheck_of:
            return status, refused("not_ask", "只能评价问 AI 的回答", 422)
        if status not in ("completed", "stopped"):
            return status, refused("not_finished", "只能评价已完成、已停止的回答")
        if expired:
            return status, refused("expired", "这次回答的运行记录已到期删除，无法再查原因")
        return status, None

    drafts = lambda: app.state.llm is not None  # noqa: E731

    @api.post("/runs/{id}/feedback", operation_id="mark_run_wrong")
    def mark_wrong(id: str, note: str | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """提问本人对已完成、已停止的问 AI 回答标“答错了”（US-1901-AC5；Q-247 第 4 项）。只记录，不改模型；再标一次只更新说明。"""
        with c.transaction():
            _, no = finished(c, id, str(s.user_id))
            if no:
                return no
            eid = evaluation.judge(c, id, evaluation.ASKER, s.user_id, False, note)
            evaluation.open_case(c, id, drafts())
        return {"id": eid}

    @api.post("/runs/{id}/evaluation", operation_id="evaluate_run")
    def evaluate(id: str, passed: bool = Body(embed=True), note: str | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """抽查：判断一次没有反馈的回答对不对，可以修改自己的判断（US-1901-AC15）。"""
        if not passed and not (note or "").strip():
            return refused("note", "判为答错的，请写明错在哪里", 422)
        with c.transaction():
            status, no = finished(c, id)
            if no:
                return no
            if status != "completed":
                return refused("not_finished", "中途停止的回答不抽查")
            if c.execute("SELECT 1 FROM run_evaluation WHERE run_id = %s AND source = %s", (id, evaluation.ASKER)).fetchone():
                return refused("has_feedback", "提问人已经反馈，不用抽查")
            if passed and not evaluation.drop_case(c, id):
                return refused("settled", "已经归因，先在归因中改为反馈不成立")
            eid = evaluation.judge(c, id, evaluation.SPOT, s.user_id, passed, note)
            if not passed:
                evaluation.open_case(c, id, drafts())
        return {"id": eid}

    @api.put("/runs/{id}/repeat", operation_id="review_repeat")
    def review_repeat(id: str, handling: str = Body(embed=True), s=Depends(subject), c=Depends(conn)):
        """前后两问相似的，写明前一问缺什么，或只是正常追问（US-1907-AC4）；可以改。回答有错的用 evaluate_run。"""
        choices = (evaluation.NO_DATA, evaluation.NOT_BUILT, evaluation.NORMAL)
        if handling not in choices:
            return refused("handling", f"只能选：{'、'.join(choices)}", 422)
        with c.transaction():
            status, no = finished(c, id)
            if no:
                return no
            if status != "completed":
                return refused("not_finished", "中途停止的回答不用处理")
            evaluation.review(c, id, str(s.user_id), handling)
        return {"ok": True}

    def change(c, id: str, act):
        """归因的一步：act() 返回 False 表示没有这一条。"""
        if not is_uuid(id):
            raise web.NotVisible()
        try:
            with c.transaction():
                if not act():
                    raise web.NotVisible()
        except cases.Refused as no:
            return refused(no.kind, no.detail, no.status)
        return {"ok": True}

    def missed(c, id: str, want: str) -> dict | None:
        sem = app.state.semantic
        return lookup.explain(c, sem, id, want) if want == lookup.DATA or want in sem.nodes else None

    @api.get("/definitions", operation_id="find_definitions")
    def find_definitions(q: str = Query(min_length=1, max_length=200), s=Depends(subject)):
        """归因时选应该找到的定义。与问 AI 用同一个检索，多列几个。"""
        return {"items": [{k: x[k] for k in ("id", "name", "kind", "text")} | {"name": app.state.semantic.full_name(x["id"])} for x in app.state.semantic.locate(q, limit=20)["candidates"]]}

    @api.get("/runs/{id}/lookup", operation_id="explain_lookup")
    def explain_lookup(id: str, want: str, s=Depends(subject), c=Depends(conn)):
        """这次运行为什么没有找到这个定义，改哪里（US-1902-AC10）。不保存。"""
        if not is_uuid(id) or c.execute("SELECT 1 FROM run_attribution WHERE run_id = %s", (id,)).fetchone() is None:
            raise web.NotVisible()
        if (why := missed(c, id, want)) is None:
            return refused("want", "业务语义模型中没有这个定义", 422)
        return lookup.shown(app.state.semantic, why)

    @api.put("/runs/{id}/attribution", operation_id="save_attribution")
    def save_attribution(id: str, layer: str | None = Body(None, embed=True), topic: str | None = Body(None, embed=True), impact: str | None = Body(None, embed=True),
                         note: str | None = Body(None, embed=True), same_as: UUID | None = Body(None, embed=True), want: str | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """确认停在哪一层，或归入同类（US-1902-AC2～AC7、AC10）。want：停在“AI 查找”的，应该找到的定义，或 data。"""
        given = {"layer": layer, "topic": topic, "impact": impact, "note": note, "same_as": same_as and str(same_as), "want": want}
        return change(c, id, lambda: cases.attribute(c, id, s.user_id, app.state.topics, given, lambda w: missed(c, id, w)))

    @api.put("/runs/{id}/exam", operation_id="save_exam")
    def save_exam(id: str, question: str = Body(embed=True), behavior: str = Body(embed=True), conclusion: str = Body(embed=True), must: list[str] = Body(embed=True),
                  must_not: list[str] = Body([], embed=True), variants: list[str] = Body([], embed=True), settled: bool = Body(False, embed=True),
                  s=Depends(subject), c=Depends(conn)):
        """确认标准答案（US-1902-AC8）。settled：涉及的业务事实已由业务方裁定。"""
        given = {"question": question, "behavior": behavior, "conclusion": conclusion, "must": must, "must_not": must_not, "variants": variants, "settled": settled}
        return change(c, id, lambda: cases.write_exam(c, id, s.user_id, given, draft.leaking(app.state.registry, c)))

    @api.post("/runs/{id}/fix", operation_id="mark_fixed")
    def mark_fixed(id: str, fixed: bool = Body(embed=True), change_made: str | None = Body(None, embed=True, alias="change"), s=Depends(subject), c=Depends(conn)):
        """再问一次后答对了，标为已改正；fixed=false 撤销（US-1902-AC9）。"""
        return change(c, id, lambda: cases.fix(c, id, fixed, change_made, (app.state.projection.version, app_version())))

    @api.post("/runs/{id}/reveal-advisor", operation_id="reveal_run_actor")
    def reveal(id: str, reason: str = Body("", embed=True), s=Depends(subject), c=Depends(conn)):
        """查看这一运行没有隐去名称的记录、是谁做的、谁反馈的（Q-246 第 4 项、Q-298 第 6 项）：原因必填，先留痕再返回，同一事务。"""
        if not reason.strip():
            return JSONResponse({"kind": "reason", "detail": "请写明查看原因"}, status_code=422)
        if not is_uuid(id):
            raise web.NotVisible()
        with c.transaction():
            row = c.execute("SELECT u.login FROM run r LEFT JOIN app_user u ON u.id = coalesce(r.actor_id, r.initiated_by) WHERE r.id = %s FOR UPDATE OF r",
                            (id,)).fetchone()
            if row is None:
                raise web.NotVisible()
            c.execute("INSERT INTO run_access (run_id, viewer_id, reason) VALUES (%s, %s, %s)", (id, s.user_id, reason.strip()))
            by = [r[0] for r in c.execute("SELECT u.login FROM run_evaluation f JOIN app_user u ON u.id = f.user_id"
                                          " WHERE f.run_id = %s AND NOT f.passed ORDER BY f.created_at", (id,))]
            names = {code: name for name, code in app.state.registry.hidden_names(c).items() if isinstance(name, str)}
            shown = restore(queries.original(c, id, app.state.topics, app.state.semantic), names)  # 问 AI 的记录存的是代号
        return {"actor": row[0], "feedback_by": list(dict.fromkeys(by)), "original": shown}
