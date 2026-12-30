"""评价、抽查、归因与考题、再问一次、提问统计、通知（模块设计 observe.md 第 3 节；US-1901-AC6～AC8、AC15，US-1902，US-1905，US-1907）。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
import yaml
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from server import worker
from server.ask_ai import Ask, ToolSpec
from server.db.migrate import migrate
from server.main import create_app, login
from server.observe import export, retention
from server.observe.topics import Topics
from server.semantic import Semantic
from tests.platform.fake_chat import ScriptedChat
from tests.platform.test_observe import ids, seed, user_id

INDEX = {"nodes": {i: {"kind": k, "name": i, "aliases": [], "owner": o, "refs": [], "fields": f} for i, k, o, f in [
    ("cap.a", "业务能力", None, {}), ("cap.b", "业务能力", None, {}),
    ("act.a", "业务活动", None, {"capability": "cap.a"}), ("act.b1", "业务活动", None, {"capability": "cap.b"}), ("act.b2", "业务活动", None, {"capability": "cap.b"}),
    ("obj.o", "业务对象", None, {}), ("attr.o.x", "记录属性", "obj.o", {}), ("term.alone", "业务术语", None, {})]},
    "edges": [["act.a", "作用于", "acts_on", "", "obj.o"], ["act.b1", "作用于", "acts_on", "", "obj.o"], ["act.b2", "作用于", "acts_on", "", "obj.o"]]}
LIMITS = {"default": {"ms": 1000, "cost": 0.1}, "cap.b": {"ms": 5000, "cost": 0.5}}
DRAFT = {"layer": "retrieval", "why": "第 1 步只查了一种", "step": 1, "impact": "high", "business_fact": False, "same": [],
         "exam": {"question": "张三能办吗", "behavior": "answer", "conclusion": "能", "must": ["能办"], "must_not": ["不能"], "variants": ["可以办吗"]}}


class Llm:
    """按脚本返回结构化结果，记下收到的消息。"""

    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def structured(self, task, messages, schema, run_id):
        self.seen.append((task, messages, run_id))
        out = self.answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, None


def graph(*used, read=()):
    return {"nodes": [{"id": i, "used": True} for i in used] + [{"id": i, "used": False} for i in read], "edges": []}


def make(db, llm=None, **ask):
    migrate(db)
    app = create_app(db, llm_client=llm, ask=Ask(**{"model": None, "tools": [], **ask}))
    app.state.topics = Topics(Semantic(INDEX, "v"), LIMITS)
    return app


@pytest.fixture
def app(empty_db):
    return make(empty_db)


def people(app):
    return login(TestClient(app), "consultant"), login(TestClient(app), "operator")


def asked(app, question="能办吗", detail=None, seq=1, conversation=None, at="2026-12-10", ms=5, **kw):
    """一问：会话消息和它的运行。返回（运行编号，会话编号）。"""
    me, status = user_id(app, "consultant"), (detail or {}).get("status", "completed")
    rid = seed(app, "ask", detail={"status": "completed", "question": question, "parts": [], **(detail or {})}, actor_id=me, at=at,
               request={"question": question, "focus": []}, **kw)
    with psycopg.connect(app.state.db_url) as c:
        cid = conversation or c.execute("INSERT INTO conversation (owner_id) VALUES (%s) RETURNING id::text", (me,)).fetchone()[0]
        mid = c.execute("INSERT INTO conversation_message (conversation_id, seq, question, status, parts, run_id, model_version, idempotency_key, sent_question, sent_answer, created_at)"
                        " VALUES (%s, %s, %s, %s, '[]', %s, 'v1', %s, %s, '不能', %s) RETURNING id", (cid, seq, question, status, rid, rid, question, at)).fetchone()[0]
        c.execute("UPDATE run SET message_id = %s, duration_ms = %s WHERE id = %s", (mid, ms, rid))
    return rid, cid


def wrong(client, rid, note=None):
    r = client.post(f"/api/runs/{rid}/feedback", json={"note": note}, headers={"idempotency-key": "k"})
    assert r.status_code == 200, r.text


def drain(app):
    st = app.state
    return worker.drain(st.db_url, st.projection, st.registry, lambda: datetime.now(timezone.utc) + timedelta(hours=1), extra=st.task_kinds)


def case(op, rid):
    return op.get(f"/api/runs/{rid}").json()["case"]


def put(client, rid, what, body, status=200):
    r = client.put(f"/api/runs/{rid}/{what}", json=body)
    assert r.status_code == status, r.text
    return r.json()


CAUSE = {"layer": "retrieval", "topic": "cap.b", "impact": "high", "note": None, "want": "data"}
EXAM = {"question": "张三能办吗", "behavior": "answer", "conclusion": "能", "must": ["能办"], "must_not": [], "variants": []}


# ---------- 程序检查、首段 ----------

def test_a_finished_answer_is_checked_from_its_saved_steps_and_records_when_the_first_paragraph_was_shown(empty_db):
    ticks = iter(range(0, 100000))

    def tool(name, status):
        return ToolSpec(name, name, {"type": "object", "properties": {}}, lambda a, c: {"状态": status, **({"数据": {"甲": 1}} if status == "正常" else {})})
    script = [{"tools": [("ok", {}), ("broken", {})]}, {"tools": [("ok", {})]}, {"text": ["暂时查不到。"]}]
    app = make(empty_db, model=ScriptedChat(script=script), tools=[tool("ok", "正常"), tool("broken", "查询失败")], semantic=Semantic(INDEX, "v"),
               clock=lambda: next(ticks) / 1000)
    cons, op = people(app)
    cid = cons.post("/api/conversations", json={}).json()["id"]
    with cons.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "能办吗"}) as r:
        r.read()
    rid = op.get("/api/runs?view=checked").json()["runs"][0]["id"]
    d = op.get(f"/api/runs/{rid}").json()
    assert d["checks"] == [{"criterion": "工具出错", "note": "第 3 步"}, {"criterion": "重复查询", "note": "第 5 步"}]
    assert 0 < d["first_ms"] < d["duration_ms"]
    assert d["unanswered"] == "查询故障"  # 查到的一项没有用到


@pytest.mark.parametrize("status, text, want", [
    ("没有找到", "没有。", "没有数据"), ("模型未定义", "没有。", "模型没有定义"), ("功能未上线", "没有。", "功能未上线"), ("没有权限", "没有。", "没有权限"),
    ("正常", "是[[t1.甲]]。", None), ("正常", "不知道。", None),
    ("正常", "共 [[t1.共]] 条，[[t1.丙.名称]]的都[[t1.乙]]。", "没有数据"), ("正常", "[[t1.甲]]，另一项[[t1.乙]]。", None)])
def test_an_answer_that_used_no_result_is_counted_as_unanswered_with_the_reason(empty_db, status, text, want):
    look = ToolSpec("look", "看", {"type": "object", "properties": {}}, lambda a, c: {"状态": status, **({"共": 3, "数据": {"甲": 1, "乙": "未填写", "丙": {"名称": "某校"}}} if status == "正常" else {})})
    app = make(empty_db, model=ScriptedChat(script=[{"tools": [("look", {})]}, {"text": [text]}]), tools=[look], semantic=Semantic(INDEX, "v"))
    cons, op = people(app)
    cid = cons.post("/api/conversations", json={}).json()["id"]
    with cons.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "能办吗"}) as r:
        r.read()
    assert op.get(f"/api/runs/{ids(op.get('/api/runs'))[0]}").json().get("unanswered") == want


# ---------- 抽查 ----------

def test_the_spot_check_offers_the_same_batch_until_judged_and_a_wrong_one_becomes_a_case(app):
    cons, op = people(app)
    runs = [asked(app, f"问{k}")[0] for k in range(12)]
    marked = asked(app)[0]
    wrong(cons, marked)
    asked(app, detail={"status": "stopped"})
    batch = ids(op.get("/api/runs?view=spot"))
    assert len(batch) == 10 and set(batch) <= set(runs) and ids(op.get("/api/runs?view=spot")) == batch
    assert set(ids(op.get("/api/runs?view=spot&batch=2"))) == set(runs) - set(batch)

    def judge(rid, client=op, **body):
        return client.post(f"/api/runs/{rid}/evaluation", json=body)
    assert judge(batch[0], cons, passed=True).status_code == 403
    assert judge(batch[0], passed=False, note=" ").status_code == 422  # 判错须写理由
    assert judge(marked, passed=True).status_code == 409  # 提问人已经反馈
    assert judge(batch[0], passed=False, note="其实可以").status_code == 200
    assert judge(batch[1], passed=True).status_code == 200
    rows = {x["id"]: x["spot"] for x in op.get("/api/runs?view=spot").json()["runs"]}
    assert list(rows) == batch and rows[batch[0]] == {"passed": False, "note": "其实可以"} and rows[batch[1]]["passed"] and rows[batch[2]] is None
    assert set(ids(op.get("/api/runs?view=wrong"))) == {batch[0], marked}
    assert case(op, batch[0])["state"] == "open" and case(op, batch[1]) is None
    assert judge(batch[0], passed=True).status_code == 200  # 改了判断，还没归因的撤销
    assert case(op, batch[0]) is None
    judge(batch[0], passed=False, note="还是错的")
    put(op, batch[0], "attribution", CAUSE)
    assert judge(batch[0], passed=True).status_code == 409


def test_marking_again_only_updates_the_note(app):
    cons, op = people(app)
    rid, _ = asked(app)
    wrong(cons, rid, "写错了")
    wrong(cons, rid, "学校写错了")
    assert [(x["source"], x["passed"], x["note"]) for x in op.get(f"/api/runs/{rid}").json()["feedback"]] == [("asker", False, "学校写错了")]


# ---------- 起草 ----------

def test_the_draft_is_made_once_from_the_record_and_never_replaces_what_a_person_confirmed(empty_db):
    llm = Llm({**DRAFT, "same": ["e1"]}, DRAFT)
    app = make(empty_db, llm)
    cons, op = people(app)
    earlier, rid = asked(app, "以前的")[0], asked(app, "能办吗")[0]
    wrong(cons, earlier)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("DELETE FROM task")
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, input, output, status) VALUES (%s, 1, 'tool', '读取', 'look', %s, %s, 'done')",
                  (rid, Jsonb({"args": {"名称": "甲"}}), Jsonb({"tid": "t1", "status": "正常", "text": "[t1]\n{\"状态\": \"正常\"}"})))
    wrong(cons, rid, "可以的")
    wrong(cons, rid, "可以的，真的")
    assert drain(app) == 1
    [(task, messages, run)] = llm.seen
    sent = json.dumps(messages, ensure_ascii=False)
    assert all(x in sent for x in ("能办吗", "可以的", "look", "以前的"))
    got = case(op, rid)
    assert got["draft"]["layer"] == "retrieval" and got["draft"]["same"] == [{"run_id": earlier, "question": "以前的"}] and got["state"] == "open"
    assert op.get(f"/api/runs/{run}").json()["kind"] == "attribution"  # 费用算在它自己的运行上


@pytest.mark.parametrize("bad", [{"layer": "x"}, {"step": 9}, {"impact": "x"}, {"exam": {**DRAFT["exam"], "question": ""}}])
def test_a_draft_that_breaks_the_rules_is_not_used(empty_db, bad):
    app = make(empty_db, Llm({**DRAFT, **bad}))
    cons, op = people(app)
    rid, _ = asked(app)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, status) VALUES (%s, 1, 'model', 'AI', '写回答', 'done')", (rid,))
    wrong(cons, rid)
    st = app.state
    assert worker.drain(st.db_url, st.projection, st.registry, lambda: datetime.now(timezone.utc) + timedelta(seconds=1), extra=st.task_kinds) == 1
    assert case(op, rid)["draft"] is None


# ---------- 归因、考题、改正 ----------

def test_the_cause_the_exam_and_the_fix_are_confirmed_in_order_and_can_be_revisited(app):
    cons, op = people(app)
    rid, _ = asked(app, detail={"graph": graph("obj.o")})
    put(op, rid, "attribution", CAUSE, 404)  # 没有答错
    wrong(cons, rid)
    put(cons, rid, "attribution", CAUSE, 403)
    put(op, rid, "exam", EXAM, 409)
    for bad in ({"layer": "x"}, {"impact": None}, {"layer": "other"}, {"layer": "invalid", "impact": None}, {"topic": "cap.x"}):
        put(op, rid, "attribution", {**CAUSE, **bad}, 422)
    put(op, rid, "attribution", CAUSE)
    assert case(op, rid)["state"] == "settled"
    fix = lambda **b: op.post(f"/api/runs/{rid}/fix", json=b).status_code  # noqa: E731
    assert fix(fixed=True, change="补了说明") == 409  # 还没有考题
    for bad in ({"question": " "}, {"behavior": "x"}, {"conclusion": ""}, {"must": []}):
        put(op, rid, "exam", {**EXAM, **bad}, 422)
    put(op, rid, "exam", EXAM)
    put(op, rid, "exam", {**EXAM, "conclusion": "能办"})
    assert case(op, rid)["exam"]["conclusion"] == "能办" and case(op, rid)["exam"]["basis"] == ["obj.o"]
    assert fix(fixed=True, change="补了说明") == 409  # 还没有再问一次
    again = seed(app, "ask", detail={"status": "completed"}, at="2026-12-12")
    with psycopg.connect(app.state.db_url) as c:
        c.execute("UPDATE run SET recheck_of = %s, app_version = 'p2', model_version = 'v2' WHERE id = %s", (rid, again))
    assert fix(fixed=True, change=" ") == 422
    assert fix(fixed=True, change="补了说明") == 200
    got = case(op, rid)
    assert (got["state"], got["fixed_model"], got["fixed_app"], got["recheck"]["run_id"]) == ("fixed", "v2", "p2", again)
    put(op, rid, "attribution", CAUSE, 409)  # 先撤销
    assert fix(fixed=False) == 200
    put(op, rid, "attribution", {"layer": "invalid", "note": "原来的回答是对的"})
    assert case(op, rid)["state"] == "invalid"


def test_names_and_codes_may_not_enter_an_exam_and_a_business_fact_needs_a_ruling(empty_db):
    app = make(empty_db, Llm({**DRAFT, "business_fact": True}))
    app.state.registry.hides(lambda conn: {"甲某": "某人-1"}, lambda conn, scope: {})
    cons, op = people(app)
    rid, _ = asked(app)
    wrong(cons, rid)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, status) VALUES (%s, 1, 'model', 'AI', '写回答', 'done')", (rid,))
    drain(app)
    put(op, rid, "attribution", CAUSE)
    put(op, rid, "exam", {**EXAM, "settled": True, "question": "甲某能办吗"}, 422)
    put(op, rid, "exam", {**EXAM, "settled": True, "must": ["某人-1 能办"]}, 422)
    put(op, rid, "exam", EXAM, 422)
    put(op, rid, "exam", {**EXAM, "settled": True})


def test_the_same_question_follows_the_one_it_was_joined_to(app):
    cons, op = people(app)
    lead, twin, small = (asked(app, q)[0] for q in ("一", "二", "三"))
    for r in (lead, twin, small):
        wrong(cons, r)
    put(op, small, "attribution", {**CAUSE, "impact": "low"})
    put(op, lead, "attribution", {**CAUSE, "impact": "low"})
    put(op, twin, "attribution", {"same_as": lead})
    put(op, small, "attribution", {"same_as": twin}, 409)  # 不能归入已归入别人的
    put(op, lead, "attribution", {"same_as": small}, 409)  # 已有同类归入它
    got = op.get("/api/attributions").json()
    assert [(x["run_id"], x["times"], x["state"]) for x in got["items"]] == [(lead, 2, "settled"), (small, 1, "settled")]
    assert got["counts"]["settled"] == 2 and got["items"][0]["same"] == [{"run_id": twin, "question": "二"}]
    put(op, lead, "attribution", {"layer": "invalid", "note": "对的"})
    assert case(op, twin)["state"] == "invalid"


# ---------- 再问一次 ----------

def test_asking_again_uses_the_askers_own_scope_and_stays_out_of_the_conversation(empty_db):
    seen = []

    def look(args, ctx):
        seen.append((ctx.roles, ctx.actor))
        return {"状态": "正常", "数据": {"甲": 1}}
    chat = ScriptedChat(script=[{"text": ["先答。"]}, {"text": ["不能。"]}, {"tools": [("look", {})]}, {"text": ["能[[t1.甲]]。"]}])
    app = make(empty_db, model=chat, tools=[ToolSpec("look", "看", {"type": "object", "properties": {}}, look)], semantic=Semantic(INDEX, "v"))
    cons, op = people(app)
    cid = cons.post("/api/conversations", json={}).json()["id"]
    for q in ("前一问", "能办吗"):
        with cons.stream("POST", f"/api/conversations/{cid}/messages", json={"question": q}) as r:
            r.read()
    before = cons.get(f"/api/conversations/{cid}/messages").json()["messages"]
    rid = before[1]["run_id"]
    again = lambda client=op: client.post(f"/api/runs/{rid}/recheck")  # noqa: E731
    assert again().status_code == 404  # 没有答错
    wrong(cons, rid)
    put(op, rid, "attribution", CAUSE)
    put(op, rid, "exam", EXAM)
    assert again(cons).status_code == 403
    r = again()
    assert r.status_code == 200, r.text
    new = r.json()["run_id"]
    for _ in range(100):
        d = op.get(f"/api/runs/{new}").json() if op.get(f"/api/runs/{new}").status_code == 200 else {}
        if d.get("outcome"):
            break
        __import__("time").sleep(0.05)
    assert d["outcome"] == "ok" and d["parts"] and d["via"] == "recheck" and d["recheck_of"] == rid
    assert [m.content for m in chat.seen[2]][1:] == [m.content for m in chat.seen[1]][1:]  # 发送的内容与原来相同
    assert seen == [(("consultant",), (user_id(app, "consultant"), "consultant"))]
    after = cons.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert [m["run_id"] for m in after] == [m["run_id"] for m in before] and case(op, rid)["recheck"] == {"run_id": new, "status": "completed"}
    assert new not in ids(op.get("/api/runs?view=spot"))
    assert sum(x["asked"] for x in op.get("/api/questions").json()["topics"]) == 2
    with psycopg.connect(app.state.db_url) as c:
        c.execute("UPDATE app_user SET disabled_at = now() WHERE login = 'gate-consultant'")
    assert again().status_code == 409


# ---------- 统计 ----------

def test_an_element_belongs_to_the_ability_of_the_activities_next_to_it():
    t = Topics(Semantic(INDEX, "v"), LIMITS)
    assert {i: t.of.get(i) for i in ("act.a", "obj.o", "attr.o.x", "term.alone", "cap.a")} == {
        "act.a": "cap.a", "obj.o": "cap.b", "attr.o.x": "cap.b", "term.alone": None, "cap.a": "cap.a"}


def test_questions_are_counted_by_type_against_the_limit_of_each_type(app):
    cons, op = people(app)
    a = asked(app, "一", {"graph": graph("act.a", read=["act.b1", "act.b2"]), "first_ms": 100}, ms=2000, cost=0.2)[0]
    b, cid = asked(app, "二", {"graph": graph(read=["obj.o"]), "first_ms": 300}, ms=2000, cost=0.2)
    asked(app, "三", {"unanswered": "没有数据"}, conversation=cid, seq=2)
    wrong(cons, a)
    r = op.get("/api/questions").json()
    rows = {x["topic"]: x for x in r["topics"]}
    assert {k: (x["asked"], x["slow"], x["costly"], x["wrong"], x["unanswered"]) for k, x in rows.items()} == {
        "cap.a": (1, 1, 1, 1, 0), "cap.b": (1, 0, 0, 0, 0), None: (1, 0, 0, 0, 1)}
    assert (rows["cap.a"]["ms"], rows["cap.a"]["first_ms"], rows["cap.a"]["cost"]) == (2000, 100, pytest.approx(0.2))
    assert [(x["question"], x["reason"]) for x in r["unanswered"]] == [("三", "没有数据")]
    assert ids(op.get("/api/runs?type=cap.b")) == [b] and ids(op.get("/api/runs?view=costly")) == [a]
    assert user_id(app, "consultant") not in json.dumps(r) and cons.get("/api/questions").status_code == 403
    assert op.get("/api/questions?since=2026-12-11").json()["topics"] == []


def test_two_alike_questions_in_a_row_are_offered_for_review_and_no_conclusion_is_drawn(app):
    """不看相隔多久；前一问没有答完、当前对象变了的不是重复提问。"""
    _, op = people(app)
    stopped, other = asked(app, "这份申请能提交吗", {"status": "stopped"}, at="2026-12-10 09:00+08")
    asked(app, "这份申请能提交吗", conversation=other, seq=2, at="2026-12-10 09:01+08")
    first, cid = asked(app, "这份申请能提交吗", at="2026-12-10 10:00+08")
    then = asked(app, "这份申请现在能提交吗", conversation=cid, seq=2, at="2026-12-10 13:05+08")[0]
    moved = asked(app, "还差什么材料", conversation=cid, seq=3, at="2026-12-10 13:06+08")[0]
    asked(app, "还差什么材料", conversation=cid, seq=4, at="2026-12-10 13:07+08")
    with psycopg.connect(app.state.db_url) as c:
        c.execute("UPDATE conversation_message SET focus = '[{\"类型\": \"甲\", \"id\": \"1\"}]' WHERE run_id = %s", (moved,))
    r = op.get("/api/questions").json()
    assert [x["run_id"] for x in r["stopped"]] == [stopped]
    assert [(x["run_id"], x["then"]["run_id"], x["handled"]) for x in r["repeated"]] == [(first, then, None)]
    assert sum(x["wrong"] + x["unanswered"] for x in r["topics"]) == 0


def test_the_operator_says_what_a_repeated_question_was_about(app):
    cons, op = people(app)
    first, cid = asked(app, "这份申请能提交吗")
    asked(app, "这份申请现在能提交吗", conversation=cid, seq=2, at="2026-12-10 13:05+08")
    say = lambda what, client=op: client.put(f"/api/runs/{first}/repeat", json={"handling": what})  # noqa: E731
    state = lambda: op.get("/api/questions").json()["repeated"][0]["handled"]  # noqa: E731
    assert say("正常追问", cons).status_code == 403 and say("别的").status_code == 422
    assert say("正常追问").status_code == 200 and state() == "正常追问"
    assert op.get("/api/questions").json()["unanswered"] == []
    assert say("没有数据").status_code == 200 and state() == "没有数据"  # 可以改；计入答不了
    assert [(x["run_id"], x["reason"]) for x in op.get("/api/questions").json()["unanswered"]] == [(first, "没有数据")]
    assert op.post(f"/api/runs/{first}/evaluation", json={"passed": False, "note": "少一项"}).status_code == 200
    assert state() == "回答有错" and case(op, first)


# ---------- 我的反馈、整段对话、通知 ----------

def test_the_asker_sees_what_became_of_the_feedback_without_the_run(app):
    cons, op = people(app)
    a, b = asked(app, "一")[0], asked(app, "二")[0]
    wrong(cons, a, "不对")
    wrong(cons, b)
    put(op, a, "attribution", CAUSE)
    put(op, b, "attribution", {"layer": "invalid", "note": "原来的回答是对的"})
    rows = {x["question"]: x for x in cons.get("/api/my-feedback").json()["items"]}
    assert (rows["一"]["note"], rows["一"]["state"], rows["一"]["said"]) == ("不对", "settled", "AI 没有查到已有的依据")
    assert (rows["二"]["state"], rows["二"]["said"]) == ("invalid", "原来的回答是对的")
    assert "cost" not in rows["一"] and op.get("/api/my-feedback").status_code == 403


def test_the_whole_conversation_is_read_in_the_order_it_was_asked(app):
    cons, op = people(app)
    a, cid = asked(app, "一")
    b, _ = asked(app, "二", conversation=cid, seq=2)
    wrong(cons, a)
    t = op.get(f"/api/runs/{b}/thread").json()
    assert [(x["question"], x["run_id"], x["answer"], x["wrong"]) for x in t["messages"]] == [("一", a, "不能", True), ("二", b, "不能", False)]
    with psycopg.connect(app.state.db_url) as c:  # 较早的回答没有保存发送的形式，取回答的文字部分
        c.execute("UPDATE conversation_message SET sent_answer = NULL, parts = %s WHERE run_id = %s", (json.dumps([{"type": "component"}, {"type": "text", "markdown": "旧[[1]]", "refs": [{"n": 1, "ok": True, "value": "值"}]}, {"type": "text", "markdown": "回答"}]), a))
    assert op.get(f"/api/runs/{b}/thread").json()["messages"][0]["answer"] == op.get(f"/api/runs/{b}").json()["history"][0]["answer"] == "（已显示组件）\n\n旧值\n\n回答"
    assert t["meter"]["rounds"] == 2 and cons.get(f"/api/runs/{b}/thread").status_code == 403


def test_the_model_owner_is_told_of_cost_and_of_faults_that_need_a_person(app):
    _, op = people(app)
    app.state.cost_alert = 1.0

    def call(fault=None, cost=0.0, minutes=0, rid=None):
        with psycopg.connect(app.state.db_url) as c:
            c.execute("INSERT INTO llm_call (run_id, task, model, tokens_in, tokens_out, duration_ms, cost, attempt, outcome, fault, at)"
                      " VALUES (%s, 't', 'm', 1, 1, 1, %s, 1, %s, %s, now() - %s * interval '1 minute')", (rid, cost, "error" if fault else "ok", fault, minutes))
    kinds = lambda: [x["kind"] for x in op.get("/api/notices").json()["items"]]  # noqa: E731
    assert kinds() == []
    call(cost=1.2, minutes=5)
    call("密钥失效", minutes=3)
    failed = asked(app, detail={"status": "failed"}, outcome="error")[0]
    call("上下文超长", minutes=2, rid=failed)
    assert kinds() == ["cost", "key", "too_long"]
    call()
    assert kinds() == ["cost", "too_long"]


# ---------- 导出、到期 ----------

def test_only_confirmed_exams_are_exported_and_again_after_they_change(app, tmp_path):
    cons, op = people(app)
    rid, other = asked(app)[0], asked(app)[0]
    wrong(cons, rid)
    wrong(cons, other)
    put(op, rid, "attribution", CAUSE)
    put(op, rid, "exam", EXAM)
    with psycopg.connect(app.state.db_url) as c:
        [path] = export.write(c, tmp_path, app.state.topics)
        got = yaml.safe_load(path.read_text())
        assert (got["question"], got["expected_behavior"], got["conclusion"], got["must_include"], got["capability"]) == ("张三能办吗", "回答", "能", ["能办"], "cap.b")
        assert export.write(c, tmp_path, app.state.topics) == []
    put(op, rid, "exam", {**EXAM, "conclusion": "能办"})
    with psycopg.connect(app.state.db_url) as c:
        assert export.write(c, tmp_path, app.state.topics) == [path]


def test_a_case_keeps_the_record_until_its_cause_is_confirmed_and_then_only_the_conclusion_stays(app):
    cons, op = people(app)
    rid, _ = asked(app, at="2026-01-01")
    wrong(cons, rid, "甲某不对")
    expire = lambda: retention.expire(psycopg.connect(app.state.db_url, autocommit=True), datetime(2026, 12, 1, tzinfo=timezone.utc))  # noqa: E731
    assert expire() == 0
    put(op, rid, "attribution", {**CAUSE, "layer": "other", "note": "甲某的情况特殊"})
    put(op, rid, "exam", EXAM)
    assert expire() == 1
    got = case(op, rid)
    assert (got["layer"], got["note"], got["exam"]["question"]) == ("other", None, "张三能办吗")
    assert op.get(f"/api/runs/{rid}").json()["feedback"][0]["note"] is None
    assert op.post(f"/api/runs/{rid}/recheck").status_code == 409
    assert op.post(f"/api/runs/{rid}/fix", json={"fixed": True, "change": "补了数据"}).status_code == 200  # 不能再问，直接写明
    assert cons.get("/api/my-feedback").json()["items"][0]["state"] == "fixed"
