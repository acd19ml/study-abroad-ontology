"""大模型出口（模块设计 llm.md 第 6 节）：去标识逐条、重试与放弃、用量费用记录与告警。接口用 httpx 的模拟传输，不调用真实服务。"""
import json
import logging
from datetime import datetime, timezone

import httpx
import psycopg
import pytest

from server import llm
from server.db.migrate import migrate

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)
CFG = llm.Config(base_url="https://llm.example.invalid/v1", api_key="k", models={"default": "m1", "vision_parse": "m-v"},
                 price_in=2.0, price_out=8.0, alert=1.0, timeout=60)


@pytest.fixture
def db(empty_db):
    migrate(empty_db)
    return empty_db


def reply(content, tokens_in=1000, tokens_out=500):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                     "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}})


def client(db, handler, sleeps=None):
    return llm.Llm(CFG, db, transport=httpx.MockTransport(handler), sleep=(sleeps.append if sleeps is not None else lambda s: None),
                   clock=lambda: NOW)


@pytest.mark.parametrize("text,want", [
    ("身份证号110101199003071234，", "身份证号[ID]，"),
    ("证件 11010119900307123X 结束", "证件 [ID] 结束"),
    ("护照E12345678有效", "护照[PASSPORT]有效"),
    ("护照号 EA1234567", "护照号 [PASSPORT]"),
    ("电话13812345678或+86 139 1234 5678", "电话[PHONE]或[PHONE]"),
    ("邮箱 lin.xiao@example.com。", "邮箱 [EMAIL]。"),
    ("编号 20231234567 不是手机号", "编号 20231234567 不是手机号"),  # 11 位但不是 1[3-9] 开头
])
def test_deidentify_replaces_identifiers(text, want):
    assert llm.deidentify(text) == want


def test_names_leave_as_codes_and_come_back_as_they_were_written(db):
    """依据片段要能在原文中找到，所以换回的是这次输入中的写法；大模型自己写出的其他代号不换。"""
    sent = []

    def handler(req):
        sent.append(json.loads(req.content)["messages"][-1]["content"])
        return reply('{"依据片段": ["学生-1 在报社", "学生-2"]}')
    x = client(db, handler)
    x.names = lambda conn: {"林晓": "学生-1", "周远": "学生-2"}
    obj, _ = x.structured("extract_facts", [{"role": "user", "content": "林 晓 在报社"}], {"type": "object"}, None)
    assert sent == ["学生-1 在报社"] and obj == {"依据片段": ["林 晓 在报社", "学生-2"]}


def test_a_refused_request_leaves_no_body_in_the_log(db, caplog):
    with pytest.raises(llm.LlmError), caplog.at_level(logging.WARNING):
        client(db, lambda req: httpx.Response(400, text="无法处理：林晓在报社")).structured("extract_facts", [{"role": "user", "content": "x"}], {}, None)
    assert "400" in caplog.text and "林晓" not in caplog.text


def test_structured_sends_deidentified_text_and_records_usage_and_cost(db):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return reply('{"items": [1]}', 1000, 500)

    obj, usage = client(db, handler).structured("extract_facts", [{"role": "user", "content": "林晓 13812345678"}],
                                                {"type": "object"}, run_id=None)
    assert obj == {"items": [1]}
    body = seen[0]
    assert body["model"] == "m1" and body["response_format"] == {"type": "json_object"}
    assert "13812345678" not in json.dumps(body)
    assert (usage.model, usage.tokens_in, usage.tokens_out, usage.retries) == ("m1", 1000, 500, 0)
    assert usage.cost == pytest.approx(1000 * 2.0 / 1e6 + 500 * 8.0 / 1e6)
    with psycopg.connect(db) as c:
        assert c.execute("SELECT task, model, tokens_in, tokens_out, outcome FROM llm_call").fetchall() == [
            ("extract_facts", "m1", 1000, 500, "ok")]


def test_timeouts_and_server_errors_retry_twice_with_backoff_then_give_up(db):
    calls, sleeps = [], []

    def flaky(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow")
        if len(calls) == 2:
            return httpx.Response(502)
        return reply('{"ok": true}')

    obj, usage = client(db, flaky, sleeps).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert obj == {"ok": True} and usage.retries == 2 and len(sleeps) == 2 and sleeps[1] > sleeps[0]

    with pytest.raises(llm.LlmError):
        client(db, lambda req: httpx.Response(503)).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    with psycopg.connect(db) as c:
        assert sorted(c.execute("SELECT outcome, retries FROM llm_call").fetchall()) == [("error", 2), ("ok", 2)]


def test_rate_limits_wait_for_the_next_minute_and_retry(db):
    calls, sleeps = [], []

    def limited(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "7"})
        return httpx.Response(429) if len(calls) < 5 else reply('{"ok": true}')

    obj, usage = client(db, limited, sleeps).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert obj == {"ok": True} and usage.retries == 4
    assert sleeps[0] == 7 and sum(sleeps[1:]) >= 60  # 没给等待时间的，合计等过一分钟的限额窗口

    calls.clear()
    with pytest.raises(llm.LlmError):
        client(db, lambda req: calls.append(1) or httpx.Response(429)).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert len(calls) == 5  # 有上限，不无限等


def test_client_errors_are_not_retried(db):
    calls = []

    def bad(req):
        calls.append(1)
        return httpx.Response(400, json={"error": "bad request"})

    with pytest.raises(llm.LlmError):
        client(db, bad).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert len(calls) == 1


def test_vision_text_sends_the_image_to_the_vision_model(db):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return reply("读出的文字")

    text, usage = client(db, handler).vision_text("vision_parse", b"\x89PNG...", "image/png", run_id=None)
    assert text == "读出的文字" and usage.model == "m-v"
    part = seen[0]["messages"][-1]["content"][-1]
    assert part["type"] == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,")


def test_crossing_the_monthly_alert_line_logs_a_warning_once(db, caplog):
    # 每次 1000 进 500 出：0.006；本月已有 0.998，第一次调用跨过告警线 1.0，第二次不再告警
    c = client(db, lambda req: reply("{}", 1000, 500))
    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute("INSERT INTO llm_call (task, model, tokens_in, tokens_out, duration_ms, cost, retries, outcome, at)"
                     " VALUES ('x', 'm1', 0, 0, 0, 0.998, 0, 'ok', %s), ('x', 'm1', 0, 0, 0, 5, 0, 'ok', '2026-12-31T00:00Z')",
                     (NOW,))  # 上月的不计入
    with caplog.at_level(logging.WARNING, logger="server.llm"):
        c.structured("t", [{"role": "user", "content": "x"}], {}, run_id=None)
        c.structured("t", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert [r.message for r in caplog.records if "告警线" in r.message] == ["本月大模型费用 1.004 已达告警线 1.0"]
    assert c.month_cost() == pytest.approx(1.010)


def test_output_that_is_not_json_is_retried_within_the_same_budget(db):
    """实测（工单 07 录样例时）模型偶尔输出不合法的 JSON：在重试次数内重问，仍不行才抛出。"""
    answers = iter(['{"a": 1,, }', '{"a": 1}'])
    obj, usage = client(db, lambda req: reply(next(answers))).structured("t", [{"role": "user", "content": "x"}], {}, run_id=None)
    assert obj == {"a": 1} and usage.retries == 1
    with pytest.raises(llm.LlmError):
        client(db, lambda req: reply("不是 JSON")).structured("t", [{"role": "user", "content": "x"}], {}, run_id=None)


def test_the_chat_model_for_ask_deidentifies_and_records_usage_under_the_run(db):
    from langchain_core.messages import HumanMessage
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m1",
                                         "choices": [{"index": 0, "finish_reason": "stop",
                                                      "message": {"role": "assistant", "content": "好"}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}})

    run_id = "00000000-0000-0000-0000-000000000001"
    model = client(db, handler).chat_model("ask_ai", run_id)
    assert model.invoke([HumanMessage("电话 13812345678")]).content == "好"
    assert seen[0]["model"] == "m1" and "13812345678" not in json.dumps(seen[0])
    with psycopg.connect(db) as c:
        assert c.execute("SELECT task, model, tokens_in, tokens_out, outcome, run_id::text FROM llm_call").fetchall() == [
            ("ask_ai", "m1", 100, 20, "ok", run_id)]


def test_calls_without_a_run_id_belong_to_the_current_run_scope(db):
    rid = "00000000-0000-0000-0000-000000000002"
    with llm.run_scope(rid):
        client(db, lambda req: reply('{"a": 1}')).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    client(db, lambda req: reply('{"a": 1}')).structured("extract_facts", [{"role": "user", "content": "y"}], {}, run_id=None)
    with psycopg.connect(db) as c:
        assert [r[0] for r in c.execute("SELECT run_id::text FROM llm_call ORDER BY at, id")] in ([rid, None], [None, rid])
        assert c.execute("SELECT count(*) FROM llm_call WHERE run_id::text = %s", (rid,)).fetchone()[0] == 1


def test_an_unreachable_service_is_retried_recorded_and_reported_as_a_model_error(db):
    def down(req):
        raise httpx.ConnectError("no route")

    with pytest.raises(llm.LlmError):
        client(db, down).structured("extract_facts", [{"role": "user", "content": "x"}], {}, run_id=None)
    with psycopg.connect(db) as c:
        assert c.execute("SELECT outcome, retries FROM llm_call").fetchall() == [("error", 2)]


def test_no_more_than_two_calls_run_at_the_same_time(db):
    import threading
    import time
    now, most, lock = [0], [0], threading.Lock()

    def slow(req):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.1)
        with lock:
            now[0] -= 1
        return reply('{"ok": true}')

    c = client(db, slow)
    threads = [threading.Thread(target=lambda: c.structured("x", [{"role": "user", "content": "x"}], {}, run_id=None)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert most[0] == 2
