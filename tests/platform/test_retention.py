"""运行记录到期删除（数据保护设计第 5 节）：到期后只留指标；标了“答错了”的不删。"""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import tasks, worker
from server.ask_ai import Ask
from server.db.migrate import migrate
from server.main import create_app, login
from tests.platform.test_observe import seed, user_id

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)
OLD, NEW = (NOW - timedelta(days=181)).isoformat(), (NOW - timedelta(days=179)).isoformat()
ASKED = {"status": "failed", "failed_step": "lookup：KeyError: 甲某不对", "unsupported": 1, "limited": False, "question": "甲某怎样了",
         "parts": [{"type": "text", "markdown": "甲某很好"}], "history": [{"question": "甲某", "answer": "甲某"}], "citations": [],
         "graph": {"nodes": [{"id": "obj.t.order", "used": True}], "edges": []}}


def with_step(app, rid):
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, input, output, status, elements, duration_ms)"
                  " VALUES (%s, 1, 'tool', '读取', 'lookup', '{\"args\": {\"名称\": \"甲某\"}}', %s, 'done', '{obj.t.order}', 30)",
                  (rid, '{"tid": "t1", "status": "没有找到", "text": "[t1]\\n{\\"说明\\": \\"没有甲某\\"}"}'))
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, output, status) VALUES (%s, 2, 'model', 'AI', '写回答', %s, 'done')",
                  (rid, '{"content": "甲某很好", "thinking": "甲某的情况要先查", "calls": []}'))


@pytest.fixture
def app(empty_db):
    migrate(empty_db)
    return create_app(empty_db, clock=lambda: NOW, llm_client=None, ask=Ask(model=None, tools=[]))


def run_daily(app) -> None:
    st = app.state
    with psycopg.connect(st.db_url, autocommit=True) as c:
        tasks.schedule_daily(c, st.daily_kinds, NOW)
        tasks.schedule_daily(c, st.daily_kinds, NOW)  # 一天只登记一次
    assert worker.drain(st.db_url, st.projection, st.registry, lambda: datetime.now(timezone.utc) + timedelta(minutes=1), extra=st.task_kinds) == len(st.daily_kinds)


def stored(app, rid):
    with psycopg.connect(app.state.db_url) as c:
        return c.execute("SELECT request, detail, request::text || detail::text, expired_at FROM run WHERE id = %s", (rid,)).fetchone()


def test_an_expired_run_keeps_its_figures_and_loses_its_content(app):
    ask = seed(app, "ask", "error", ASKED, cost=0.3, at=OLD, request={"question": "甲某怎样了", "focus": [{"类型": "学生", "id": "s1", "名称": "甲某"}]})
    with_step(app, ask)
    act = seed(app, "activity", "rejected", {"kind": "input", "message": "甲某不是日期", "failed": None}, at=OLD,
               request={"target": ["学生", "s1"], "inputs": {"姓名": "甲某"}})
    file = seed(app, "file_parse", detail={"step": "ocr", "tried": [{"step": "text", "ok": False, "reason": "甲某"}]}, at=OLD, request={"file": "f1"})
    recent = seed(app, "ask", detail={"question": "甲某"}, at=NEW)
    client = login(TestClient(app), "operator")
    before = client.get("/api/runs").json()["summary"]
    run_daily(app)
    for rid in (ask, act, file):
        assert "甲某" not in stored(app, rid)[2] and stored(app, rid)[3] == NOW
    request, detail, *_ = stored(app, ask)
    assert request == {"focus": [{"类型": "学生", "id": "s1"}]}
    assert (detail["status"], detail["failed_step"], detail["unsupported"], detail["graph"]) == ("failed", "lookup：KeyError", 1, ASKED["graph"])
    [step, wrote] = client.get(f"/api/runs/{ask}").json()["steps"]
    assert (wrote["said"], wrote["thinking"]) == (None, None)
    assert (step["tool"], step["ms"], step["elements"], step["returned"], step["args"]) == ("lookup", 30, ["obj.t.order"], "没有找到", None)
    with psycopg.connect(app.state.db_url) as c:
        assert "甲某" not in c.execute("SELECT string_agg(coalesce(input::text, '') || output::text, '') FROM run_step").fetchone()[0]
    assert stored(app, act)[0] == {"target": ["学生", "s1"]} and stored(app, act)[1]["kind"] == "input"
    assert stored(app, file)[1] == {"step": "ocr", "tried": [{"step": "text", "ok": False}]}
    assert "甲某" in stored(app, recent)[2] and stored(app, recent)[3] is None
    assert client.get("/api/runs").json()["summary"] == before  # 合计不变
    assert client.get(f"/api/runs/{ask}").json()["expired_at"]


def test_a_run_marked_wrong_is_kept_until_its_cause_is_settled(app):
    rid = seed(app, "ask", detail=ASKED, at=OLD)
    login(TestClient(app), "consultant")
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_evaluation (run_id, user_id, source, criterion, passed) VALUES (%s, %s, 'asker', '结论正确', false)", (rid, user_id(app, "consultant")))
        c.execute("INSERT INTO run_attribution (run_id) VALUES (%s)", (rid,))
    run_daily(app)
    assert "甲某" in stored(app, rid)[2]


def test_the_number_of_days_is_a_setting(app, monkeypatch):
    rid = seed(app, "ask", detail=ASKED, at=NEW)
    monkeypatch.setenv("RUN_KEEP_DAYS", "30")
    run_daily(app)
    assert stored(app, rid)[3] == NOW


def test_the_asker_still_reads_the_answer_but_not_the_reasoning(app):
    client = login(TestClient(app), "consultant")
    cid = client.post("/api/conversations", json={}).json()["id"]
    rid = seed(app, "ask", detail={**ASKED, "status": "completed"}, actor_id=user_id(app, "consultant"), at=OLD)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO conversation_message (conversation_id, seq, question, status, parts, run_id, model_version, idempotency_key)"
                  " VALUES (%s, 1, '甲某怎样了', 'completed', '[{\"type\": \"text\", \"markdown\": \"甲某很好\"}]', %s, 'v', 'k')", (cid, rid))
    run_daily(app)
    m = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]
    assert (m["question"], m["parts"][0]["markdown"], m["steps"], m["graph"], m["expired"]) == ("甲某怎样了", "甲某很好", None, None, True)
    r = client.post(f"/api/runs/{rid}/feedback", json={}, headers={"Idempotency-Key": "x"})  # 原因已经查不了
    assert (r.status_code, r.json()["kind"]) == (409, "expired")
    seen = login(TestClient(app), "operator").get(f"/api/runs/{rid}").json()  # 观测台也不再给出问题
    assert "question" not in seen and seen["conversation"][0]["question"] is None
