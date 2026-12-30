"""提问统计、我的反馈、整段对话、通知（模块设计 observe.md 3.6～3.8）。只计算，不保存；不按提问人统计。"""
from __future__ import annotations

from datetime import datetime, timedelta
from itertools import pairwise

from server.llm import faults
from server.mask import mask_of, restore, visible
from server.observe import cases, lookup, steps
from server.observe.evaluation import ASKER, CORRECT, NORMAL, WRONG
from server.observe.topics import JOIN, TOPIC, limit
from server.registration import OWN, SHARED
from server.scope import NotVisible

ALIKE = 0.5  # 前后相邻的两问，文字有多相似才列出来给运营看。只用来找，不下结论
BRIEF = 200  # 列出两问时，各自的回答取多少字
RECENT = timedelta(hours=24)
SAID = {x["key"]: x["tell"] for x in cases.LAYERS}


def alike(a: str, b: str) -> float:
    """相邻两字的重合比例。"""
    x, y = ({t[i:i + 2] for i in range(len(t) - 1)} or {t} for t in ("".join(s.split()).lower() for s in (a, b)))
    return len(x & y) / len(x | y)


def _mean(values) -> float | None:
    found = [v for v in values if v is not None]
    return sum(found) / len(found) if found else None


def questions(conn, topics, since: str | None, until: str | None) -> dict:
    where = "".join([" AND m.created_at >= %(since)s::date" if since else "", " AND m.created_at < %(until)s::date + 1" if until else ""])
    cur = conn.execute(f"""
        SELECT r.id::text AS run_id, m.conversation_id AS conversation, m.created_at AS at, m.status, m.question AS said, {cases.question('r')} AS question, {TOPIC} AS topic,
               r.duration_ms AS ms, (r.detail->>'first_ms')::int AS first_ms, coalesce(r.detail->>'unanswered', w.gap) AS reason, c.cost,
               m.focus, CASE WHEN r.expired_at IS NULL THEN left(m.sent_answer, {BRIEF}) END AS answer, w.run_id IS NOT NULL AS reviewed,
               m.status = 'completed' AND r.duration_ms > {limit('ms')} AS slow, m.status = 'completed' AND c.cost > {limit('cost')} AS costly,
               EXISTS {WRONG} AND a.layer IS DISTINCT FROM 'invalid' AS wrong
        FROM conversation_message m JOIN run r ON r.id = m.run_id {JOIN}
        LEFT JOIN repeat_review w ON w.run_id = r.id
        LEFT JOIN LATERAL (SELECT coalesce(sum(cost), 0)::float AS cost FROM llm_call WHERE run_id IN (SELECT id FROM run WHERE message_id = m.id OR id = m.run_id)) c ON true
        WHERE m.status <> 'generating'{where} ORDER BY m.conversation_id, m.seq""", {**topics.args(), "since": since, "until": until})
    rows = [dict(zip([d.name for d in cur.description], r)) for r in cur.fetchall()]
    by: dict[str | None, list[dict]] = {}
    for r in rows:
        by.setdefault(r["topic"], []).append(r)
    table = []
    for topic, asked in sorted(by.items(), key=lambda x: (x[0] is None, -len(x[1]), x[0] or "")):
        done = [r for r in asked if r["status"] == "completed"]
        limits = topics.limits.get(topic) or topics.limits["default"]
        table.append({"topic": topic, "asked": len(asked), "ms": _mean(r["ms"] for r in done), "first_ms": _mean(r["first_ms"] for r in done), "cost": _mean(r["cost"] for r in done),
                      "slow": sum(bool(r["slow"]) for r in asked), "costly": sum(bool(r["costly"]) for r in asked), "unanswered": sum(r["reason"] is not None for r in asked),
                      "wrong": sum(r["wrong"] for r in asked), "limits": limits})
    pairs = [(a, b) for a, b in pairwise(rows) if a["conversation"] == b["conversation"] and a["status"] == "completed" and (a["focus"] or []) == (b["focus"] or [])
             and alike(a["said"], b["said"]) >= ALIKE]
    shown = lambda r: {k: r[k] for k in ("run_id", "question", "topic", "at")}  # noqa: E731
    recent = lambda found: sorted(found, key=lambda x: x["at"], reverse=True)  # noqa: E731
    return {"topics": table, "unanswered": recent([{**shown(r), "reason": r["reason"]} for r in rows if r["reason"]]),
            "stopped": recent([shown(r) for r in rows if r["status"] == "stopped"]),
            "repeated": recent([{**shown(a), "answer": a["answer"], "handled": handled(a), "then": {**shown(b), "answer": b["answer"], "status": b["status"]}} for a, b in pairs])}


def handled(r: dict) -> str | None:
    """前一问已经查明的情况：回答有错、答不了的原因或正常追问；没有的，等运营处理。"""
    return "回答有错" if r["wrong"] else r["reason"] or (NORMAL if r["reviewed"] else None)


def attributions(conn, topics, sem) -> dict:
    """没处理和处理过的归因；归入同类的算在所归入的那一条里。影响大、次数多的在前。"""
    cur = conn.execute(f"""
        SELECT a.run_id::text, {cases.STATE} AS state, {cases.question('r')} AS question, a.layer, a.draft->>'layer' AS drafted, coalesce(a.impact, a.draft->>'impact') AS impact,
               {TOPIC} AS topic, a.created_at AS at, a.missed, EXISTS (SELECT 1 FROM exam_case WHERE run_id = a.run_id) AS exam,
               ARRAY(SELECT note FROM run_evaluation WHERE run_id = a.run_id AND criterion = %(criterion)s AND NOT passed AND note IS NOT NULL ORDER BY created_at) AS notes
        FROM run r {JOIN.replace('LEFT JOIN run_attribution', 'JOIN run_attribution')} JOIN run_attribution h ON h.run_id = a.run_id
        WHERE a.same_as IS NULL""", {**topics.args(), "criterion": CORRECT})
    items = [dict(zip([d.name for d in cur.description], r)) for r in cur.fetchall()]
    for x in items:
        x["missed"] = lookup.shown(sem, x["missed"])
        x["same"] = cases.same(conn, x["run_id"])
        x["times"] = 1 + len(x["same"])
    weight = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: (weight.get(x["impact"], 1), -x["times"], x["at"]))
    return {"items": items, "counts": {s: sum(x["state"] == s for x in items) for s in (cases.OPEN, cases.SETTLED, cases.FIXED, cases.INVALID)}, "layers": cases.LAYERS}


def notices(conn, now: datetime, alert: float | None) -> list[dict]:
    """需要运营处理的事。"""
    out = []
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cost = conn.execute("SELECT coalesce(sum(cost), 0)::float FROM llm_call WHERE at >= %s", (month,)).fetchone()[0]
    if alert is not None and cost >= alert:
        out.append({"kind": "cost", "cost": cost, "alert": alert})
    for kind, fault in (("quota", faults.QUOTA), ("key", faults.KEY)):
        if row := conn.execute("SELECT max(at) FROM llm_call WHERE fault = %s HAVING max(at) > coalesce((SELECT max(at) FROM llm_call WHERE outcome = 'ok'), '-infinity')", (fault,)).fetchone():
            out.append({"kind": kind, "at": row[0]})
    long = [i for (i,) in conn.execute("SELECT r.id::text FROM run r WHERE r.outcome = 'error' AND r.started_at IS NOT NULL AND EXISTS"
                                       " (SELECT 1 FROM llm_call WHERE run_id = r.id AND fault = %s AND at > %s) ORDER BY r.started_at DESC", (faults.TOO_LONG, now - RECENT))]
    return out + ([{"kind": "too_long", "runs": long}] if long else [])


def register(q, state) -> None:
    @q.query("question_stats", SHARED)
    def question_stats(ctx, since=None, until=None):
        return mask_of(q.registry, ctx.conn)(questions(ctx.conn, state.topics, since, until))

    @q.query("attribution_list", SHARED)
    def attribution_list(ctx):
        return mask_of(q.registry, ctx.conn)(attributions(ctx.conn, state.topics, state.semantic))

    @q.query("notice_list", SHARED)
    def notice_list(ctx):
        return {"items": notices(ctx.conn, ctx.now(), state.cost_alert)}

    @q.query("run_thread", SHARED)
    def run_thread(ctx, id):
        row = ctx.conn.execute("SELECT conversation_id::text FROM conversation_message WHERE run_id::text = %s OR id = (SELECT message_id FROM run WHERE id::text = %s) LIMIT 1", (id, id)).fetchone()
        if row is None:
            raise NotVisible()
        cur = ctx.conn.execute(f"""
            SELECT m.seq, {cases.question('r')} AS question, m.focus, m.status, CASE WHEN r.expired_at IS NULL THEN m.sent_answer END AS answer, CASE WHEN r.expired_at IS NULL THEN m.parts END AS parts, m.created_at AS at, m.run_id::text,
                   coalesce(u.cost, 0)::float AS cost, u.tokens_in, u.cached, EXISTS {WRONG} AS wrong,
                   ARRAY(SELECT x.id::text FROM run x WHERE x.message_id = m.id AND x.id <> m.run_id AND x.recheck_of IS NULL ORDER BY x.started_at) AS earlier
            FROM conversation_message m LEFT JOIN run r ON r.id = m.run_id
            LEFT JOIN LATERAL (SELECT sum(cost) AS cost, (sum(tokens_in) FILTER (WHERE tokens_cached IS NOT NULL))::int AS tokens_in, sum(tokens_cached)::int AS cached
                               FROM llm_call WHERE run_id = r.id) u ON true
            WHERE m.conversation_id = %s ORDER BY m.seq""", (row[0],))
        messages = [dict(zip([d.name for d in cur.description], r)) for r in cur.fetchall()]
        for m in messages:
            m["answer"] = steps.answer(m["answer"], m.pop("parts"))
        return mask_of(q.registry, ctx.conn)({"messages": messages, "meter": steps.consumption(ctx.conn, row[0])})

    @q.query("my_feedback", OWN)
    def my_feedback(ctx):
        """自己标过“答错了”的，后来怎样了；不给运行过程和费用。"""
        cur = ctx.conn.execute(f"""
            SELECT e.created_at AS at, e.note, m.question, m.conversation_id::text AS conversation, {cases.STATE} AS state, h.layer, h.note AS reason, h.change
            FROM run_evaluation e JOIN {cases.HEAD} ON a.run_id = e.run_id LEFT JOIN run r ON r.id = e.run_id
            LEFT JOIN conversation_message m ON m.id = coalesce(r.message_id, (SELECT id FROM conversation_message WHERE run_id = r.id LIMIT 1))
            WHERE e.source = %s AND e.user_id = %s AND NOT e.passed ORDER BY e.created_at DESC""", (ASKER, ctx.subject.user_id))
        items = []
        for r in cur.fetchall():
            x = dict(zip([d.name for d in cur.description], r))
            layer, reason, change = x.pop("layer"), x.pop("reason"), x.pop("change")
            x["said"] = {cases.OPEN: None, cases.SETTLED: SAID.get(layer), cases.FIXED: change, cases.INVALID: reason or SAID["invalid"]}[x["state"]]
            items.append(x)
        return restore({"items": items}, visible(q.registry, ctx.conn, ctx.scope))
