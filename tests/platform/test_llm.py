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
        rows = c.execute("SELECT attempt, fault, error, wait_ms IS NOT NULL FROM llm_call ORDER BY error IS NOT DISTINCT FROM 'HTTP 503', attempt").fetchall()
    assert rows[:3] == [(1, "超时", None, True), (2, "服务端错误", "HTTP 502", True), (3, None, None, False)]  # 每次发送各记一条
    assert sorted(x for x in rows if x[2] == "HTTP 503") == [(1, "服务端错误", "HTTP 503", True), (2, "服务端错误", "HTTP 503", True), (3, "服务端错误", "HTTP 503", False)]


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
        conn.execute("INSERT INTO llm_call (task, model, tokens_in, tokens_out, duration_ms, cost, attempt, outcome, at)"
                     " VALUES ('x', 'm1', 0, 0, 0, 0.998, 1, 'ok', %s), ('x', 'm1', 0, 0, 0, 5, 1, 'ok', '2026-12-31T00:00Z')",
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
        assert c.execute("SELECT fault, attempt FROM llm_call ORDER BY attempt").fetchall() == [("连不上", 1), ("连不上", 2), ("连不上", 3)]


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


# ---------- 问 AI 的一次发送：不重试，判断种类 ----------

def piece(content=None, finish=None, calls=None, usage=None):
    d = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m1",
         "choices": [] if usage else [{"index": 0, "delta": {"role": "assistant", **({"content": content} if content else {}), **({"tool_calls": calls} if calls else {})},
                                       "finish_reason": finish}], **({"usage": usage} if usage else {})}
    return f"data: {json.dumps(d)}\n\n".encode()


def stream(*pieces):
    return lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Pieces(pieces))


class Pieces(httpx.SyncByteStream):
    def __init__(self, pieces):
        self.pieces = pieces

    def __iter__(self):
        for p in self.pieces:
            if isinstance(p, Exception):
                raise p
            yield p() if callable(p) else p


END = piece(usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40})


def send(db, handler, **more):
    from langchain_core.messages import HumanMessage
    got: list = []
    c = client(db, handler)
    c.names = lambda conn: {"林晓": "学生-1"}
    try:
        return c.chat("ask_ai", RUN).send([HumanMessage("林晓 13812345678")], [], got.append, **more), got
    except llm.faults.Failed as ex:
        return ex.fault, got


RUN = "00000000-0000-0000-0000-000000000001"


def test_one_send_streams_the_text_cleans_what_leaves_and_records_the_cached_part(db):
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return stream(piece("好"), piece("的"), piece(finish="stop"), END, b"data: [DONE]\n\n")(req)
    reply_, got = send(db, handler, attempt=2)
    assert (reply_.content, got) == ("好的", ["好", "的"])
    assert "13812345678" not in json.dumps(bodies) and bodies[0]["messages"][0]["content"].startswith("学生-1")
    with psycopg.connect(db) as c:
        row = c.execute("SELECT run_id::text, attempt, tokens_in, tokens_out, tokens_cached, outcome, first_ms IS NOT NULL, length(request_hash) FROM llm_call").fetchone()
    assert row == (RUN, 2, 100, 20, 60, "ok", True, 64)


CALL = [{"index": 0, "id": "c1", "type": "function", "function": {"name": "look", "arguments": '{"对象": "o1'}}]


@pytest.mark.parametrize("handler,kind", [
    (stream(piece("可以递交，但")), "输出中断"),  # 没有结束标记：不能当作完整的回答
    (stream(piece("可以"), httpx.ReadError("断开")), "输出中断"),
    (stream(piece("可以"), httpx.ReadTimeout("没有动静")), "输出中断"),
    (stream(httpx.ReadTimeout("没有动静")), "超时"),
    (stream(piece(finish="stop"), END), "返回无效"),
    (stream(piece(calls=CALL), piece(finish="tool_calls"), END), "返回无效"),  # 封装会把截断的 JSON 补全
    (stream(piece("可以"), piece(finish="content_filter"), END), "内容不予回答"),
    (stream(piece("可以"), piece(finish="insufficient_system_resource"), END), "服务端错误"),
    (lambda req: httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "slow down"}}), "限流"),
    (lambda req: httpx.Response(429, json={"error": {"message": "Insufficient Balance", "code": "insufficient_quota"}}), "额度用完"),
    (lambda req: httpx.Response(402, json={"error": {"message": "x"}}), "额度用完"),
    (lambda req: httpx.Response(503, json={"error": {"message": "busy"}}), "服务端错误"),
    (lambda req: httpx.Response(401, json={"error": {"message": "x"}}), "密钥失效"),
    (lambda req: httpx.Response(400, json={"error": {"message": "This model's maximum context length is 131072 tokens"}}), "上下文超长"),
    (lambda req: httpx.Response(400, json={"error": {"message": "Content Exists Risk"}}), "内容不予回答"),
    (lambda req: httpx.Response(400, json={"error": {"message": "bad"}}), "请求错误"),
])
def test_each_way_a_send_can_fail_is_told_apart_and_never_retried_here(db, handler, kind):
    sent = []
    fault, _ = send(db, lambda req: sent.append(1) or handler(req), plan=lambda f: 1.5 if f.retriable else None)
    assert fault.kind == kind and len(sent) == 1
    assert fault.wait == (7 if kind == "限流" else None)
    with psycopg.connect(db) as c:
        assert c.execute("SELECT fault, wait_ms FROM llm_call").fetchall() == [(kind, 1500 if fault.retriable else None)]


def test_an_unreachable_service_is_told_apart_from_a_slow_one(db):
    def down(req):
        raise httpx.ConnectError("no route")
    assert send(db, down)[0].kind == "连不上"


def test_keep_alive_lines_mean_queueing_until_output_starts_and_silence_afterwards(db):
    now, queued, checks = [0.0], [], []

    def later(seconds, data):
        def go():
            now[0] += seconds
            return data
        return go

    from server.llm import chat as chat_module
    c = client(db, stream(later(1, b": keep-alive\n\n"), later(40, b": keep-alive\n\n"), later(5, piece("好")), piece(finish="stop"), END))
    chat = c.chat("ask_ai", RUN)
    from langchain_core.messages import HumanMessage
    real = chat_module.Watch

    def watch(*a, **k):
        return real(*a, **k, clock=lambda: now[0])
    chat_module.Watch = watch  # 可控的时钟
    try:
        assert chat.send([HumanMessage("x")], [], lambda t: None, queued=lambda: queued.append(now[0]), check=checks.append).content == "好"
        assert queued == [1.0] and checks[:2] == [True, True] and checks[-1] is False
        c.transport = httpx.MockTransport(stream(piece("可以"), later(20, b": keep-alive\n\n"), later(20, b": keep-alive\n\n"), piece(finish="stop")))
        with pytest.raises(llm.faults.Failed, match="输出中断"):  # 开始输出后，保活不算新的输出
            c.chat("ask_ai", RUN).send([HumanMessage("x")], [], lambda t: None)
    finally:
        chat_module.Watch = real
    with psycopg.connect(db) as conn:
        assert conn.execute("SELECT queued_ms, first_ms FROM llm_call WHERE outcome = 'ok'").fetchone() == (45000, 46000)


def test_cached_input_and_off_peak_hours_have_their_own_price():
    env = {"LLM_BASE_URL": "u", "LLM_API_KEY": "k", "LLM_MODEL": "m", "LLM_PRICE_IN": "2", "LLM_PRICE_OUT": "8", "LLM_PRICE_IN_CACHED": "0.5",
           "LLM_PRICE_PERIODS": "23:30-08:30=0.5"}
    c = llm.Config.from_env(env)
    assert c is not None
    day, night = datetime(2027, 1, 10, 4, 0, tzinfo=timezone.utc), datetime(2027, 1, 10, 16, 0, tzinfo=timezone.utc)  # 北京时间 12:00、24:00
    assert c.cost(1_000_000, 0, 400_000, day) == pytest.approx(0.6 * 2 + 0.4 * 0.5)
    assert c.cost(1_000_000, 0, None, night) == pytest.approx(1.0)


def test_settings_left_blank_count_as_not_set():
    """Compose 把没填的配置传成空字符串。"""
    given = {"LLM_BASE_URL": "http://llm.test/v1", "LLM_API_KEY": "k", "LLM_MODEL": "m"}
    blank = dict.fromkeys(["LLM_PRICE_IN", "LLM_PRICE_OUT", "LLM_PRICE_IN_CACHED", "LLM_PRICE_PERIODS", "LLM_CONTEXT", "LLM_ALERT", "LLM_TIMEOUT"], "")
    assert llm.Config.from_env({**given, **blank}) == llm.Config.from_env(given)
