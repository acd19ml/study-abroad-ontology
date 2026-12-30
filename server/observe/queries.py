"""运行记录的查询（模块设计 observe.md）。只给运营；不含提问人身份，登记过的名称换成代号。"""
from __future__ import annotations

import json
import uuid

from server.mask import mask_of
from server.observe import cases, lookup, steps
from server.observe.evaluation import ASKER, CORRECT, PROGRAM, SPOT
from server.observe.topics import JOIN, TOPIC, limit
from server.registration import SHARED
from server.scope import NotVisible

COST_DEFAULT = 0.02  # 元：问 AI 以外的运行超过它为高费用，初值待实测；问 AI 按问题类型的标准（topics.py）
LIMIT = 200
BATCH = 10  # 抽查一批几条

NONE = "none"  # 归不了类的

AI = "(r.kind = 'ask' OR l.calls > 0)"  # AI 运行：问 AI，以及执行中调用过大模型的
VIEWS = {
    "ai": AI,
    "other": f"(NOT {AI})",
    "failed": "(r.outcome = 'error' OR r.detail->>'status' = 'failed')",
    "overreach": "(r.kind = 'ask' AND coalesce((r.detail->>'unsupported')::int, 0) > 0)",
    "costly": f"(CASE WHEN r.kind = 'ask' THEN coalesce(l.cost, 0) > {limit('cost')} ELSE coalesce(l.cost, 0) >= %(default)s END)",
    "wrong": "(f.n > 0 AND a.layer IS DISTINCT FROM 'invalid')",
    "checked": f"EXISTS (SELECT 1 FROM run_evaluation WHERE run_id = r.id AND source = '{PROGRAM}')",
    "spot": f"(r.kind = 'ask' AND r.detail->>'status' = 'completed' AND r.expired_at IS NULL AND r.recheck_of IS NULL"
            f" AND NOT EXISTS (SELECT 1 FROM run_evaluation WHERE run_id = r.id AND source = '{ASKER}'))",
}


def is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


FROM = f"""
            FROM run r
            LEFT JOIN LATERAL (SELECT sum(cost) AS cost, count(*) AS calls FROM llm_call WHERE run_id = r.id) l ON true
            LEFT JOIN LATERAL (SELECT count(*) AS n FROM run_evaluation WHERE run_id = r.id AND criterion = '{CORRECT}' AND NOT passed) f ON true{JOIN}"""


def _summary(conn, where: str, args: dict) -> dict:
    """全部符合筛选的运行的合计，不受列表条数限制；calls 按任务和模型分开，费用高的在前。"""
    totals = conn.execute(f"SELECT count(*), count(*) FILTER (WHERE {AI}), count(*) FILTER (WHERE {VIEWS['wrong']}),"
                          f" count(*) FILTER (WHERE {VIEWS['overreach']}), coalesce(sum(l.cost), 0)::float {FROM} WHERE {where}", args).fetchone()
    calls = conn.execute(f"""
            WITH picked AS (SELECT r.id {FROM} WHERE {where})
            SELECT task, model, count(*), sum(tokens_in)::int, sum(tokens_out)::int, round(avg(duration_ms))::int, max(duration_ms),
                   sum(cost)::float, count(*) FILTER (WHERE outcome = 'error'), count(*) FILTER (WHERE attempt > 1), sum(tokens_cached)::int
            FROM llm_call WHERE run_id IN (SELECT id FROM picked) GROUP BY 1, 2 ORDER BY 8 DESC, 3 DESC, 1, 2""", args).fetchall()
    return {**dict(zip(("runs", "ai_runs", "wrong", "overreach", "cost"), totals)),
            "calls": [dict(zip(("task", "model", "calls", "tokens_in", "tokens_out", "avg_ms", "max_ms", "cost", "errors", "retries", "tokens_cached"), x)) for x in calls]}


def _hidden(c, run_ids) -> dict[str, object]:
    """这些运行中属于已隐藏会话的，及隐藏于何时（Q-246 第 2 项）。"""
    return dict(c.execute("SELECT m.run_id::text, v.hidden_at FROM conversation_message m JOIN conversation v ON v.id = m.conversation_id"
                          " WHERE m.run_id = ANY(%s::uuid[]) AND v.hidden", (list(run_ids),)).fetchall())


def original(conn, id, topics, sem) -> dict:
    """运行当时的记录，没有隐去名称；只给查询（隐去名称后）和写明原因的查看。"""
    row = conn.execute("SELECT kind, activity_id, actor, via, request, outcome, detail, model_version, parent_run_id::text,"
                    " started_at, duration_ms, expired_at, recheck_of::text FROM run WHERE id = %s", (id,)).fetchone() if is_uuid(id) else None
    if row is None:
        raise NotVisible()
    kind, activity_id, actor, via, request, outcome, detail, mv, parent, started, ms, expired, recheck_of = row
    topic = conn.execute(f"SELECT {TOPIC} FROM run r {JOIN} WHERE r.id = %(id)s", {**topics.args(), "id": id}).fetchone()[0]
    calls = [dict(zip(("task", "model", "tokens_in", "tokens_out", "tokens_cached", "duration_ms", "cost", "attempt", "outcome", "fault", "error", "at"), r))
             for r in conn.execute("SELECT task, model, tokens_in, tokens_out, tokens_cached, duration_ms, cost::float, attempt, outcome, fault, error, at"
                                " FROM llm_call WHERE run_id = %s ORDER BY at, id", (id,))]
    done = steps.saved(conn, [id])[id]
    if not any(s["sends"] for s in done["steps"]):  # 以前的记录没有写明所属步骤：按先后配对
        pending = iter(calls)
        for s in done["steps"]:
            s["cost"] = None if s["tool"] else next(pending, {}).get("cost")
    out = {**{k: v for k, v in detail.items()},
           "id": id, "kind": kind, "activity_id": activity_id, "actor": actor, "via": via, "request": request,
           "outcome": outcome, "model_version": mv, "parent_run_id": parent, "started_at": started, "duration_ms": ms, "expired_at": expired,
           "file_name": None,
           "refused": detail.get("kind") if kind == "activity" else None,  # 被拦下的种类；detail 里的键与运行类别同名
           "steps": done["steps"], "returns": done["returns"], "history": [], "llm_calls": calls, "cost": sum(x["cost"] for x in calls),
           "feedback": [dict(zip(("source", "passed", "note", "created_at"), r)) for r in conn.execute(
               "SELECT source, passed, note, updated_at FROM run_evaluation WHERE run_id = %s AND criterion = %s ORDER BY created_at", (id, CORRECT))],
           "checks": [dict(zip(("criterion", "note"), r)) for r in conn.execute("SELECT criterion, note FROM run_evaluation WHERE run_id = %s AND source = %s ORDER BY criterion", (id, PROGRAM))],
           "recheck_of": recheck_of, "case": (case := cases.load(conn, id)), "topic": topic, "choices": {**cases.CHOICES, "types": topics.choices} if case else None,
           "system": conn.execute("SELECT (SELECT system FROM llm_prompt WHERE id = prompt_id) FROM run WHERE id = %s", (id,)).fetchone()[0],
           "conversation": [], "hidden": False, "hidden_at": None}
    if case:
        case["missed"] = lookup.shown(sem, case["missed"])
    if kind == "file_parse":
        file = conn.execute("SELECT file_name FROM stored_file WHERE id::text = %s", ((request or {}).get("file"),)).fetchone()
        out["file_name"] = file and file[0]
    if kind == "ask":
        out["conversation"] = [dict(zip(("question", "status", "run_id", "created_at"), r)) for r in conn.execute(
            "SELECT CASE WHEN EXISTS (SELECT 1 FROM run WHERE id = run_id AND expired_at IS NOT NULL) THEN NULL ELSE question END,"
            " status, run_id::text, created_at FROM conversation_message WHERE conversation_id ="
            " (SELECT conversation_id FROM conversation_message WHERE run_id = %s) ORDER BY seq", (id,))]
        if expired is None:  # 当时带上的前文：在它之前、已完成和已停止的问答，按发送的形式
            out["history"] = [{"question": q, "answer": a} for q, a in steps.history(conn, recheck_of or id)]
        hidden = _hidden(conn, [id])
        out["hidden"], out["hidden_at"] = id in hidden, hidden.get(id)
    return out


def register(q, state) -> None:
    @q.query("run_list", SHARED)
    def run_list(ctx, view=None, kind=None, activity=None, model_version=None, since=None, until=None, min_cost=None, sort=None, type=None, batch=1):
        """运行记录的列表，按条件筛选。"""
        where, args = ["true"], {**state.topics.args(), "default": COST_DEFAULT}
        if view:
            where.append(VIEWS[view])
        for col, val, key in (("r.kind", kind, "kind"), ("r.activity_id", activity, "activity"),
                              ("r.model_version", model_version, "mv")):
            if val:
                where.append(f"{col} = %({key})s")
                args[key] = val
        if type:
            where.append(f"{TOPIC} = %(type)s" if type != NONE else f"(r.kind = 'ask' AND {TOPIC} IS NULL)")
            args["type"] = type
        if since:
            where.append("r.started_at >= %(since)s::date")
            args["since"] = since
        if until:
            where.append("r.started_at < %(until)s::date + 1")
            args["until"] = until
        if min_cost is not None:
            where.append("coalesce(l.cost, 0) >= %(min_cost)s")
            args["min_cost"] = min_cost
        where = " AND ".join(where)
        order = "coalesce(l.cost, 0) DESC, r.started_at DESC" if sort == "cost" else "r.started_at DESC"
        page = f"LIMIT {LIMIT}"
        if view == "spot":  # 同一时段每次取到同一批
            order, page = "md5(r.id::text)", f"LIMIT {BATCH} OFFSET {BATCH * (max(batch, 1) - 1)}"
        rows = ctx.conn.execute(f"""
            SELECT r.id::text, r.kind, r.activity_id, r.actor, r.via, r.outcome, r.detail->>'status',
                   coalesce((r.detail->>'unsupported')::int, 0), r.model_version, r.started_at, r.duration_ms,
                   coalesce(l.cost, 0)::float, f.n,
                   CASE WHEN r.expired_at IS NULL THEN coalesce(r.detail->>'question', (SELECT question FROM conversation_message WHERE run_id = r.id)) END, {VIEWS["costly"]},
                   CASE WHEN r.kind = 'file_parse' THEN (SELECT file_name FROM stored_file WHERE id::text = r.request->>'file') END, r.expired_at, {TOPIC},
                   (r.detail->>'first_ms')::int, ARRAY(SELECT criterion FROM run_evaluation WHERE run_id = r.id AND source = '{PROGRAM}' ORDER BY 1),
                   (SELECT jsonb_build_object('passed', passed, 'note', note) FROM run_evaluation WHERE run_id = r.id AND source = '{SPOT}') {FROM}
            WHERE {where} ORDER BY {order} {page}""", args).fetchall()
        keys = ("id", "kind", "activity_id", "actor", "via", "outcome", "status", "unsupported", "model_version",
                "started_at", "duration_ms", "cost", "feedback", "question", "costly", "file_name", "expired_at", "topic", "first_ms", "checks", "spot")
        out: list[dict] = [dict(zip(keys, r)) for r in rows]
        hidden = _hidden(ctx.conn, [x["id"] for x in out if x["kind"] == "ask"])
        for x in out:
            x["hidden"], x["hidden_at"] = x["id"] in hidden, hidden.get(x["id"])
        # 筛选的选项取全部运行中出现过的，不随当前筛选变少；版本按最近用过的在前
        versions = ctx.conn.execute("SELECT model_version FROM run GROUP BY 1 ORDER BY max(started_at) DESC").fetchall()
        activities = ctx.conn.execute("SELECT DISTINCT activity_id FROM run WHERE activity_id IS NOT NULL ORDER BY 1").fetchall()
        return {"runs": mask_of(q.registry, ctx.conn)(out), "summary": _summary(ctx.conn, where, args), "options": {"model_versions": [r[0] for r in versions], "activities": [r[0] for r in activities],
                                                                                                    "types": state.topics.choices}}

    @q.query("run_detail", SHARED)
    def run_detail(ctx, id):
        """一次运行的详情，名称为代号。"""
        return mask_of(q.registry, ctx.conn)(original(ctx.conn, id, state.topics, state.semantic))
