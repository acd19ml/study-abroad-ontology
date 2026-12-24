"""观测台接口（模块设计 observe.md；Q-246、Q-247）：运行列表与视图、运行详情与复盘、“答错了”、查看身份、访问控制。"""
from __future__ import annotations

import json
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from server.ask_ai import Ask
from server.db.migrate import migrate
from server.main import create_app, login


@pytest.fixture
def app(empty_db):
    migrate(empty_db)
    return create_app(empty_db, llm_client=None, ask=Ask(model=None, tools=[]))


def user_id(app, role):
    with psycopg.connect(app.state.db_url) as c:
        return c.execute("SELECT id::text FROM app_user WHERE login = %s", (f"gate-{role}",)).fetchone()[0]


def seed(app, kind="activity", outcome="ok", detail=None, cost=None, actor_id=None, at="2026-12-10"):
    rid = str(uuid.uuid4())
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run (id, kind, actor, actor_id, via, outcome, detail, model_version, started_at, duration_ms)"
                  " VALUES (%s, %s, 'consultant', %s, 'page', %s, %s, 'v1', %s, 5)",
                  (rid, kind, actor_id, outcome, Jsonb(detail or {}), at))
        if cost is not None:
            c.execute("INSERT INTO llm_call (run_id, task, model, tokens_in, tokens_out, duration_ms, cost, retries, outcome)"
                      " VALUES (%s, 't', 'm', 1, 1, 1, %s, 0, 'ok')", (rid, cost))
    return rid


def ids(r):
    assert r.status_code == 200, r.text
    return [x["id"] for x in r.json()["runs"]]


def test_the_four_views_pick_the_runs_the_model_owner_needs_to_look_at(app):
    op = login(TestClient(app), "operator")
    cons = login(TestClient(app), "consultant")
    me = user_id(app, "consultant")
    plain = seed(app, at="2026-12-01")
    failed_act = seed(app, outcome="error", at="2026-12-02")
    failed_ask = seed(app, kind="ask", outcome="error", detail={"status": "failed", "unsupported": 0}, at="2026-12-03")
    overreach = seed(app, kind="ask", detail={"status": "completed", "unsupported": 2}, at="2026-12-04")
    stopped_over = seed(app, kind="ask", detail={"status": "stopped", "unsupported": 1}, at="2026-12-05")
    cheap_ask = seed(app, kind="ask", detail={"status": "completed", "unsupported": 0}, cost=0.19, actor_id=me, at="2026-12-06")
    dear_ask = seed(app, kind="ask", detail={"status": "completed", "unsupported": 0}, cost=0.21, at="2026-12-07")
    dear_bg = seed(app, cost=0.03, at="2026-12-08")
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_feedback (run_id, user_id, verdict, idempotency_key) VALUES (%s, %s, 'wrong', 'k')",
                  (cheap_ask, me))

    assert set(ids(op.get("/api/runs"))) == {plain, failed_act, failed_ask, overreach, stopped_over, cheap_ask, dear_ask, dear_bg}
    assert ids(op.get("/api/runs?view=failed")) == [failed_ask, failed_act]  # 新的在前
    assert ids(op.get("/api/runs?view=overreach")) == [stopped_over, overreach]
    assert ids(op.get("/api/runs?view=costly")) == [dear_bg, dear_ask]  # 按类别的阈值：问 AI ¥0.2，其他 ¥0.02
    assert ids(op.get("/api/runs?view=wrong")) == [cheap_ask]
    assert ids(op.get("/api/runs?sort=cost"))[:3] == [dear_ask, cheap_ask, dear_bg]
    assert ids(op.get("/api/runs?kind=ask&since=2026-12-05&until=2026-12-06")) == [cheap_ask, stopped_over]

    rows = {x["id"]: x for x in op.get("/api/runs").json()["runs"]}
    assert {i for i, x in rows.items() if x["costly"]} == {dear_bg, dear_ask}  # 列表中也标出
    assert rows[stopped_over]["status"] == "stopped" and rows[overreach]["unsupported"] == 2
    assert rows[cheap_ask]["cost"] == pytest.approx(0.19) and rows[cheap_ask]["feedback"] == 1
    assert rows[cheap_ask]["actor"] == "consultant"
    assert me not in json.dumps(op.get("/api/runs").json())  # 默认不给身份

    assert cons.get("/api/runs").status_code == 403
    assert cons.get(f"/api/runs/{cheap_ask}").status_code == 403


STATE = {"判定": "不能执行"}


def judge(args, ctx):
    ctx.touch(["act.t.close"])
    return {"状态": "正常", "数据": {"编号": "act.t.close", "结果类别": "判定", "对象类型": "甲单", "结果": STATE["判定"]}}


def test_a_run_replays_from_what_was_recorded_then_even_after_the_data_changed(empty_db):
    from server.ask_ai import ToolSpec
    from server.semantic import Semantic
    from tests.platform.fake_chat import ScriptedChat
    migrate(empty_db)
    index = {"nodes": {"act.t.close": {"kind": "业务活动", "name": "关闭", "aliases": [], "owner": None, "refs": [], "fields": {}}},
             "edges": []}
    script = [{"text": ["先答一句。"]}, {"tools": [("judge", {"对象": "o1"})]}, {"text": ["结论[[t1.结果]]。"]}]
    app = create_app(empty_db, llm_client=None, ask=Ask(model=ScriptedChat(script=script), semantic=Semantic(index, "v"),
                     tools=[ToolSpec("judge", "判定", {"type": "object", "properties": {"对象": {"type": "string"}}}, judge, card=True)]))
    cons, op = login(TestClient(app), "consultant"), login(TestClient(app), "operator")
    cid = cons.post("/api/conversations", json={}).json()["id"]
    for q in ("第一问", "能关吗"):
        with cons.stream("POST", f"/api/conversations/{cid}/messages", json={"question": q}) as r:
            r.read()
    msgs = cons.get(f"/api/conversations/{cid}/messages").json()["messages"]
    first, rid = msgs[0]["run_id"], msgs[1]["run_id"]
    with psycopg.connect(app.state.db_url) as c:  # 这一问的两轮模型调用（假模型不计费，补记用量）
        for k, cost in enumerate((0.01, 0.02)):
            c.execute("INSERT INTO llm_call (run_id, task, model, tokens_in, tokens_out, duration_ms, cost, retries, outcome, at)"
                      " VALUES (%s, 'ask_ai', 'm', 1, 1, 1, %s, 0, 'ok', now() + %s * interval '1 second')", (rid, cost, k))
    STATE["判定"] = "可以执行"  # 数据变了
    cons.delete(f"/api/conversations/{cid}")

    d = op.get(f"/api/runs/{rid}").json()
    assert d["question"] == "能关吗" and d["history"] == [{"question": "第一问", "answer": "先答一句。"}]
    card = next(p for p in d["parts"] if p["type"] == "card")
    assert card["value"] == "不能执行" and d["returns"]["t1"]["数据"]["结果"] == "不能执行"
    assert [(x["actor"], x["label"], x.get("cost")) for x in d["steps"]] == [
        ("AI", "决定下一步", pytest.approx(0.01)), ("系统", "judge", None), ("AI", "写回答", pytest.approx(0.02))]
    assert d["cost"] == pytest.approx(0.03) and d["graph"]["nodes"][0]["used"] is True
    assert [(x["question"], x["run_id"]) for x in d["conversation"]] == [("第一问", first), ("能关吗", rid)]
    assert d["hidden_at"] is not None and d["hidden"] is True
    with psycopg.connect(app.state.db_url) as c:  # 早期运行没存问题、隐藏时没记时间：列表从会话补问题，仍标出已隐藏
        c.execute("UPDATE run SET detail = detail - 'question' WHERE id = %s", (first,))
        c.execute("UPDATE conversation SET hidden_at = NULL")
    row = next(x for x in op.get("/api/runs").json()["runs"] if x["id"] == first)
    assert row["question"] == "第一问" and row["hidden"] is True and row["hidden_at"] is None
    assert user_id(app, "consultant") not in json.dumps(d)
    assert op.get(f"/api/runs/{uuid.uuid4()}").status_code == 404


def test_only_the_asker_marks_a_finished_answer_wrong_once_per_key(app):
    cons, op = login(TestClient(app), "consultant"), login(TestClient(app), "operator")
    other = TestClient(app, headers={"origin": "http://testserver"})
    with psycopg.connect(app.state.db_url, autocommit=True) as c:
        from server import auth
        auth.create_user(c, "other-consultant", "consultant", "pw-other-local")
    other.post("/api/session", json={"login": "other-consultant", "password": "pw-other-local"}).raise_for_status()
    me = user_id(app, "consultant")
    done = seed(app, kind="ask", detail={"status": "completed"}, actor_id=me)
    stopped = seed(app, kind="ask", detail={"status": "stopped"}, actor_id=me)
    failed = seed(app, kind="ask", outcome="error", detail={"status": "failed"}, actor_id=me)
    activity = seed(app, actor_id=me)

    def mark(client, rid, key="k1", note=None):
        return client.post(f"/api/runs/{rid}/feedback", json={"note": note}, headers={"idempotency-key": key})
    first = mark(cons, done, note="学校写错了")
    assert first.status_code == 200
    assert mark(cons, done, note="学校写错了").json() == first.json()  # 同一幂等键不重复记
    assert mark(cons, done, key="k2").status_code == 200
    assert mark(cons, stopped, key="k5").status_code == 200
    assert mark(cons, stopped).status_code == 409  # 同一幂等键用于别的运行
    assert mark(cons, failed, key="k6").status_code == 409
    assert mark(cons, activity, key="k7").status_code == 422
    assert mark(other, done, key="k3").status_code == 404  # 别人的运行与不存在的结果相同
    assert mark(op, done, key="k4").status_code == 403
    assert cons.post(f"/api/runs/{done}/feedback", json={}).status_code == 422  # 没有幂等键
    fb = op.get(f"/api/runs/{done}").json()["feedback"]
    assert [(x["verdict"], x["note"]) for x in fb] == [("wrong", "学校写错了"), ("wrong", None)]


def test_revealing_who_acted_needs_a_reason_and_leaves_a_trace(app):
    cons, op = login(TestClient(app), "consultant"), login(TestClient(app), "operator")
    rid = seed(app, kind="ask", detail={"status": "completed"}, actor_id=user_id(app, "consultant"))
    cons.post(f"/api/runs/{rid}/feedback", json={}, headers={"idempotency-key": "k"}).raise_for_status()
    old = seed(app)  # 早期运行没记用户 ID

    assert op.post(f"/api/runs/{rid}/reveal-advisor", json={"reason": "  "}).status_code == 422
    assert cons.post(f"/api/runs/{rid}/reveal-advisor", json={"reason": "核实"}).status_code == 403
    r = op.post(f"/api/runs/{rid}/reveal-advisor", json={"reason": "联系核实答错的情况"})
    assert (r.json()["actor"], r.json()["feedback_by"]) == ("gate-consultant", ["gate-consultant"])
    unknown = op.post(f"/api/runs/{old}/reveal-advisor", json={"reason": "核实"}).json()
    assert (unknown["actor"], unknown["feedback_by"]) == (None, [])
    with psycopg.connect(app.state.db_url) as c:
        trace = c.execute("SELECT run_id::text, viewer_id::text, reason FROM run_access ORDER BY at").fetchall()
    assert trace == [(rid, user_id(app, "operator"), "联系核实答错的情况"), (old, user_id(app, "operator"), "核实")]


def test_the_list_offers_the_model_versions_and_activities_that_ran_and_filters_by_them(app):
    op = login(TestClient(app), "operator")
    a, b = seed(app, at="2026-12-11"), seed(app, kind="ask", at="2026-12-10")
    with psycopg.connect(app.state.db_url) as c:
        c.execute("UPDATE run SET model_version = 'v2', activity_id = 'act.t.close' WHERE id = %s", (a,))
    r = op.get("/api/runs?model_version=v2")
    assert ids(r) == [a] and ids(op.get("/api/runs?activity=act.t.close")) == [a] and ids(op.get("/api/runs?model_version=v1")) == [b]
    assert r.json()["options"] == {"model_versions": ["v2", "v1"], "activities": ["act.t.close"]}  # 选项不随筛选变少


def test_registered_names_are_replaced_by_codes_until_the_original_is_asked_for_with_a_reason(app):
    """默认隐去的名称由业务模块登记；查看原文须写原因，先留记录再返回（Q-298 第 6 项）。"""
    app.state.registry.hides(lambda conn: {"甲某": "某人-1", "甲某某": "某人-2", "Li": "某人-3"})
    _, op = login(TestClient(app), "consultant"), login(TestClient(app), "operator")
    detail = {"status": "completed", "question": "甲某某 和甲 某的进度", "history": [{"question": "甲某呢", "answer": "Li 在 List 中"}],
              "steps": [{"step": 1, "actor": "读取", "tool": "look", "args": {"甲某": "甲某"}}], "returns": {"t1": {"数据": ["甲某某"]}}}
    rid = seed(app, kind="ask", detail=detail)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_feedback (run_id, user_id, verdict, note, idempotency_key) VALUES (%s, %s, 'wrong', '甲某不对', 'k')",
                  (rid, user_id(app, "consultant")))

    listed, d = op.get("/api/runs").json(), op.get(f"/api/runs/{rid}").json()
    assert listed["runs"][0]["question"] == d["question"] == "某人-2 和某人-1的进度"
    assert d["history"] == [{"question": "某人-1呢", "answer": "某人-3 在 List 中"}]  # 拉丁字母的名称按整词替换
    assert d["steps"][0]["args"] == {"某人-1": "某人-1"} and d["returns"]["t1"]["数据"] == ["某人-2"]
    assert d["feedback"][0]["note"] == "某人-1不对"
    assert "甲某" not in json.dumps([listed, d], ensure_ascii=False)

    refused = op.post(f"/api/runs/{rid}/reveal-advisor", json={"reason": " "})
    assert refused.status_code == 422 and "甲某" not in refused.text
    shown = op.post(f"/api/runs/{rid}/reveal-advisor", json={"reason": "核实"}).json()
    assert shown["original"]["question"] == detail["question"] and shown["original"]["returns"] == detail["returns"]
    with psycopg.connect(app.state.db_url) as c:
        assert c.execute("SELECT count(*) FROM run_access WHERE run_id = %s", (rid,)).fetchone() == (1,)
    assert op.get(f"/api/runs/{rid}").json()["question"] == d["question"]  # 再打开仍是代号
