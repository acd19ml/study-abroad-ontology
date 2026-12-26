"""较早问答的压缩（ask-ai-compaction.md 第 9 节）：假的大模型服务，1 个字符算 1 个 token，经接口看何时压缩、发出什么、失败时怎样。"""
import json
import threading
import time

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth, llm
from server.ask_ai import Ask
from server.ask_ai.compaction import NO_SUMMARY, PROMPT, Policy, Turn, select
from server.ask_ai.values import Known
from server.db.migrate import migrate
from server.main import create_app, login
from tests.platform.test_ask import events
from tests.platform.test_llm import Pieces, piece

GOOD = "## 适用于整个会话的条件和要求\n只看秋季\n## 各对象的结论\n第 1 问：可以关\n## 没有解决的问题\n无"
PAD = "很长的回答" * 200  # 1000 字


class Service:
    """按收到的内容回答：归纳请求给 summary，其余给 answer。"""

    def __init__(self):
        self.bodies, self.summaries, self.summary, self.answer = [], [], GOOD, PAD
        self.gate: threading.Event | None = None
        self.too_long = 0  # 前几次问答请求报超长
        self.refuse = False

    def __call__(self, req):
        messages = json.loads(req.content)["messages"]
        size = sum(len(m["content"]) for m in messages)
        if messages[-1]["content"] == PROMPT:
            self.summaries.append(messages)
            if self.gate:
                self.gate.wait(10)
            if isinstance(self.summary, int):
                return httpx.Response(self.summary, json={"error": {"message": "x"}})
            text = self.summary
        else:
            self.bodies.append(messages)
            if self.refuse:
                return httpx.Response(400, json={"error": {"message": "bad"}})
            if self.too_long:
                self.too_long -= 1
                return httpx.Response(400, json={"error": {"message": "maximum context length"}})
            text = self.answer
        usage = piece(usage={"prompt_tokens": size, "completion_tokens": len(text), "total_tokens": size + len(text), "prompt_cache_hit_tokens": size // 2})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Pieces([piece(text), piece(finish="stop"), usage]))


@pytest.fixture
def make(empty_db):
    migrate(empty_db)

    def build(context):
        service = Service()
        out = llm.Llm(llm.Config("https://llm.example.invalid/v1", "k", {"default": "m1"}, 2.0, 8.0), empty_db, transport=httpx.MockTransport(service))
        app = create_app(empty_db, ask=Ask(chat=lambda rid: out.chat("ask_ai", rid), context=context, system_prompt="规则", waits=(0.01, 0.01),
                                           describe_type=lambda t: f"说明 {t}"))
        app.state.limits.add = lambda *a: 0  # 不限提问次数
        client = login(TestClient(app), "consultant")
        return service, app, client, client.post("/api/conversations", json={}).json()["id"]
    return build


def ask(client, cid, q, focus=None):
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": q, "focus": focus}) as r:
        r.read()
        return events(r)


def settled(client, cid):
    """等后台压缩结束，返回会话。"""
    time.sleep(0.05)
    for _ in range(200):
        d = client.get(f"/api/conversations/{cid}/messages").json()
        if not d["compacting"] and not [t for t in threading.enumerate() if t.name.startswith("ask-")]:
            return d
        time.sleep(0.02)
    raise AssertionError("没有结束")


def rows(app):
    with psycopg.connect(app.state.db_url) as c:
        return c.execute("SELECT status, trigger, until_seq, fault, summarized FROM conversation_compaction ORDER BY started_at").fetchall()


def contents(messages):
    return [m["content"] for m in messages]


def test_the_older_part_is_compacted_in_the_background_once_and_the_kept_part_is_sent_unchanged(make):
    service, app, client, cid = make(10_000)  # 每问约 1006 字；80% 在第 8 问达到
    for k in range(1, 8):
        ask(client, cid, f"第{k}个问题")
        assert settled(client, cid)["compactions"] == [], k
    before = contents(service.bodies[-1])
    ask(client, cid, "第8个问题")
    d = settled(client, cid)
    [(status, trigger, until, _, summarized)] = rows(app)
    assert (status, trigger, until, summarized) == ("done", "background", 7, True)  # 保留 1600 字以内，至少一问
    assert [c["until"] for c in d["compactions"]] == [7] and len(d["messages"]) == 8
    assert contents(service.summaries[0])[:len(before)] == before  # 开头与以前发送的相同，能命中缓存
    assert d["meter"]["used"] < 7000
    ask(client, cid, "第9个问题")
    d = settled(client, cid)
    system, summary, q8, a8, q9 = contents(service.bodies[-1])
    assert (system, q8, a8, q9) == ("规则", "第8个问题", PAD, "第9个问题")
    assert "第 1 问｜" in summary and "第7个问题" in summary and "只看秋季" in summary and len(rows(app)) == 1
    with psycopg.connect(app.state.db_url) as c:
        assert c.execute("SELECT count(*) FROM run WHERE compaction_id IS NOT NULL").fetchone() == (1,)
        assert c.execute("SELECT count(*) FROM llm_call l JOIN run r ON r.id = l.run_id WHERE r.kind = 'compaction'").fetchone() == (1,)


def test_what_the_user_said_about_which_object_is_kept_word_for_word_and_can_be_read_by_its_owner_only(make):
    service, app, client, cid = make(15_000)
    app.state.registry.hides(lambda conn: {"甲某": "某人-1"}, lambda conn, scope: {"某人-1": "甲某"})
    ask(client, cid, "她只读秋季", [{"类型": "甲单", "id": "a1", "名称": "甲某"}])
    ask(client, cid, "他要奖学金", [{"类型": "乙单", "id": "b1", "名称": "乙某"}])
    for k in range(12):
        ask(client, cid, f"问{k}")
    d = settled(client, cid)
    ask(client, cid, "最后")
    message = contents(service.bodies[-1])[1]
    assert "对象：某人-1｜她只读秋季" in message and "对象：乙某｜他要奖学金" in message
    assert "说明 甲单\n说明 乙单" in message  # 较早的问题附过的说明不再发送，在这里补上
    [c] = d["compactions"]
    path = f"/api/conversations/{cid}/compactions/{c['id']}"
    shown = client.get(path).json()
    assert "对象：甲某｜她只读秋季" in shown["asked"][0] and shown["summary"] == GOOD and "说明" not in json.dumps(shown, ensure_ascii=False)
    with psycopg.connect(app.state.db_url, autocommit=True) as c:
        auth.create_user(c, "other-consultant", "consultant", "pw-other-local")
    other = TestClient(app, headers={"origin": "http://testserver"})
    other.post("/api/session", json={"login": "other-consultant", "password": "pw-other-local"}).raise_for_status()
    assert other.get(path).status_code == 404


@pytest.mark.parametrize("summary,why", [
    ("没有标题的归纳", "缺少标题"), (GOOD + "\n截止 2027-01-04", "没有出现过"), (GOOD + "长" * 9000, "没有变短"), (400, "请求错误"), ("", "返回无效")])
def test_a_summary_that_fails_leaves_everything_as_it_was_and_is_tried_after_the_next_answer(make, summary, why):
    service, app, client, cid = make(10_000)
    service.summary = summary
    for k in range(1, 9):
        ask(client, cid, f"第{k}个问题")
    settled(client, cid)
    [(status, _, _, fault, _)] = rows(app)
    assert status == "failed" and why in fault
    service.summary = GOOD
    ask(client, cid, "短")
    settled(client, cid)
    assert len(service.bodies[-1]) == 1 + 2 * 8 + 1  # 前文不变
    assert [r[0] for r in rows(app)] == ["failed", "done"]


def test_asking_while_compacting_uses_the_whole_conversation_and_loses_nothing(make):
    service, app, client, cid = make(10_000)
    service.gate = threading.Event()
    for k in range(1, 8):
        ask(client, cid, f"第{k}个问题")
    service.answer = "短答"
    ask(client, cid, "第8个" + "问" * 1000)
    time.sleep(0.1)
    ask(client, cid, "第9个问题")
    assert len(service.bodies[-1]) == 1 + 2 * 8 + 1
    service.gate.set()
    settled(client, cid)
    ask(client, cid, "第10个问题")
    assert contents(service.bodies[-1])[-3:] == ["第9个问题", "短答", "第10个问题"] and len(rows(app)) == 1


def test_when_almost_full_the_older_part_is_compacted_first_even_without_a_summary(make):
    service, app, client, cid = make(10_000)
    service.summary = 400
    for k in range(1, 9):
        ask(client, cid, f"第{k}个问题")
    settled(client, cid)
    ask(client, cid, "第9个问题")  # 此时达到 90%
    settled(client, cid)
    evs = ask(client, cid, "第10个问题")
    settled(client, cid)
    assert [k for k, _ in evs if k not in ("step", "text")] == ["compacting", "end"] and evs[-1][1]["status"] == "completed"
    assert NO_SUMMARY in contents(service.bodies[-1])[1] and "第1个问题" in contents(service.bodies[-1])[1]
    done = [r for r in rows(app) if r[0] == "done"]
    assert [(r[1], r[4]) for r in done] == [("before", False)]
    service.summary = GOOD
    ask(client, cid, "第11个问题")
    settled(client, cid)
    assert rows(app)[-1] == ("done", "background", done[0][2], None, True)  # 按原来的问答补上归纳
    assert "第1个问题" in "".join(contents(service.summaries[-1])[1:3]) and NO_SUMMARY not in "".join(contents(service.summaries[-1]))
    ask(client, cid, "第12个问题")
    assert "只看秋季" in contents(service.bodies[-1])[1] and contents(service.bodies[-1])[-3] == "第11个问题"


def test_when_the_service_says_too_long_it_is_compacted_and_sent_once_more_only(make):
    service, app, client, cid = make(10_000)
    for k in range(1, 4):
        ask(client, cid, f"第{k}个问题")
    service.too_long = 1
    evs = ask(client, cid, "第4个问题")
    assert evs[-1][1]["status"] == "completed" and "compacting" in [k for k, _ in evs]
    assert len(service.bodies[-1]) < len(service.bodies[-2])
    service.too_long = 9
    n = len(service.bodies)
    evs = ask(client, cid, "第5个问题")
    assert evs[-1][1]["failure"]["kind"] == "上下文超长" and len(service.bodies) - n <= 2


def test_compacting_again_leaves_one_compacted_message_with_every_question(make):
    service, app, client, cid = make(15_000)
    for k in range(1, 40):
        ask(client, cid, f"第{k}个问题")
        settled(client, cid)
        if len(rows(app)) == 2:
            break
    ask(client, cid, "最后一问")
    sent = contents(service.bodies[-1])
    assert sum("<会话摘要>" in x for x in sent) == 1
    assert all(f"第{j}个问题" in "".join(sent) or "更早的" in "".join(sent) for j in range(1, k + 1))
    assert "<会话摘要>" in contents(service.summaries[1])[1]  # 上一条压缩消息交给大模型合并


def test_the_last_question_is_always_kept():
    turns = [Turn(k, "", "", 100) for k in range(1, 6)]
    assert select(turns, 10) == turns[:4] and select(turns, 250) == turns[:3] and select(turns[:1], 10) == [] and select(turns, 1e9) == []
    assert Policy().background < Policy().before


def test_a_continued_answer_sends_what_it_sent_before(make):
    """失败后又压缩了：继续时仍用当时的前文。"""
    service, app, client, cid = make(10_000)
    for k in range(1, 8):
        ask(client, cid, f"第{k}个问题")
    service.refuse = True
    ask(client, cid, "第8个问题")
    service.refuse = False
    mid = client.get(f"/api/conversations/{cid}/messages").json()["messages"][-1]["id"]
    r = client.post(f"/api/conversations/{cid}/messages/{mid}/resume", headers={"idempotency-key": "k"})
    assert '"completed"' in r.text and "restart" not in r.text and service.bodies[-1] == service.bodies[-2]


@pytest.mark.parametrize("text,sources,missing", [
    ("2027 年 1 月 4 日截止", ["截止 2027-01-04"], []), ("1 月 4 日截止", ["2027-01-04"], []), ("2027-01-05", ["2027-01-04"], ["2027-01-05"]),
    ("截止 2027年1月4日", ["Deadline: 4 January 2027"], []), ("截止 2027年1月4日", ["by January 4th, 2027"], []),
    ("学费 12.5 万元", ["HK$125,000"], []), ("学费 HK$130,000", ["HK$125,000"], ["HK$130,000"]), ("还有 12 天", ["2027-01-04"], ["12 天"]),
    ("雅思 6.5 分", ["6.5"], []), ("第 3 天，用了 5 分钟，共 3 部分", [""], []), ("1,000 词以内", ["1000 words"], []), ("占 80%", ["80"], []), ("修 24 学分", ["18"], ["24 学分"])])
def test_values_are_compared_by_what_they_mean_not_how_they_are_written(text, sources, missing):
    assert [v for v, _ in Known(sources).missing(text)] == missing
