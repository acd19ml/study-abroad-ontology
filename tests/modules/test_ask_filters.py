"""继续提问时带上改过的筛选（ask_ai.md 第 9.2 节）：核对、重新查询、写入发送的内容和前文。用真实的“项目列表”组件和假大模型。"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from server.ask_ai import Ask
from server.ask_ai import tools as T
from server.db.migrate import migrate
from server.main import create_app, login
from tests.platform.fake_chat import ScriptedChat

from .test_ps import NOW, _ins


@pytest.fixture
def chat(empty_db):
    migrate(empty_db)
    model = ScriptedChat(script=[{"tools": [("show_component", {"组件": "项目列表"})]}, {"text": ["列出来了。"]}, *({"text": ["好。"]} for _ in range(4))])
    plain = create_app(empty_db, clock=lambda: NOW, llm_client=None)
    app = create_app(empty_db, clock=lambda: NOW, llm_client=None,
                     ask=Ask(model=model, tools=T.build(plain.state.query, plain.state.semantic, empty_db)))
    app.state.limits.add = lambda *a: 0  # 不限提问次数
    client = login(TestClient(app), "consultant")
    with psycopg.connect(empty_db, autocommit=True) as db:
        for name, n in (("甲校", 2), ("乙校", 1)):
            school = _ins(db, "school", school_name=name, region="中国香港")
            for k in range(n):
                _ins(db, "program", school_id=school, program_name=f"{name}项目{k}", program_page=[])
        client.cid = client.post("/api/conversations", json={}).json()["id"]
        client.model, client.db = model, db
        yield client


def ask(c, q, filters=None):
    r = c.post(f"/api/conversations/{c.cid}/messages", json={"question": q, "filters": filters})
    return r.status_code, r.text


def messages(c):
    return c.get(f"/api/conversations/{c.cid}/messages").json()["messages"]


def test_the_changed_filters_go_with_the_question_and_stay_with_it(chat):
    ask(chat, "有哪些项目")
    [part] = [p for p in messages(chat)[0]["parts"] if p["type"] == "component"]
    assert ask(chat, "这些里面哪个最早", {"part": part["id"], "values": {"school": "甲校", "name": None}})[0] == 200
    asked = messages(chat)[1]
    assert asked["filters"]["filters"] == {"学校": "甲校"} and "2 个项目" in asked["filters"]["summary"] and asked["question"] == "这些里面哪个最早"
    sent = chat.model._seen[-1][-1].content
    assert "这些里面哪个最早" in sent and "甲校" in sent and "2 个项目" in sent and "甲校项目0" not in sent  # 只写条件和条数
    ask(chat, "那学费呢")
    assert messages(chat)[2]["filters"] is None  # 不再带入下一问
    assert any("甲校" in str(m.content) for m in chat.model._seen[-1][:-1]) and "甲校" not in chat.model._seen[-1][-1].content


def test_nothing_found_is_told_and_wrong_filters_are_refused(chat):
    ask(chat, "有哪些项目")
    part = messages(chat)[0]["parts"][0]["id"]
    for bad in ({"part": "k9", "values": {}}, {"part": part, "values": {"owner": "x"}}, {"part": part, "values": {"closed": "不是"}}, {"part": part}):
        code, said = ask(chat, "这些呢", bad)
        assert code == 422 and "filters" in said
    assert len(messages(chat)) == 1
    assert ask(chat, "这些呢", {"part": part, "values": {"school": "甲校", "name": "没有的"}})[0] == 200
    assert messages(chat)[1]["filters"]["summary"] == "没有符合条件的"
    assert ask(chat, "再问", {"part": part, "values": {"school": "甲校"}})[0] == 422  # 只认最后一次回答
