"""问 AI 的失败、重试与恢复（ask-ai-run.md 第 3～5 节）：假模型、假工具、很短的等待，经接口看发送次数、事件和最终状态。"""
import json
import threading
import time

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth
from server.ask_ai import Ask, ToolSpec
from server.ask_ai.breaker import Breaker
from server.db.migrate import migrate
from server.llm.faults import Failed, Fault
from server.main import create_app, login
from tests.platform.fake_chat import ScriptedChat
from tests.platform.test_ask import events, ok, run_detail

STATE = {"结果": "开着"}
ONE = {"type": "object", "properties": {"对象": {"type": "string"}}}


def look(args, ctx):
    ctx.touch(["obj.t.order"])
    return ok(状态=STATE["结果"], 对象=args.get("对象"))


@pytest.fixture
def make(empty_db):
    migrate(empty_db)
    STATE["结果"] = "开着"
    jar: list = []

    def build(script, tools=(ToolSpec("look", "看", ONE, look),), **limits):
        chat = ScriptedChat(script=script)
        limits = {"waits": (0.01, 0.02), **limits}
        app = create_app(empty_db, ask=Ask(model=chat, tools=list(tools), **limits))
        client = same_user(app, jar)
        return app, client, client.post("/api/conversations", json={}).json()["id"], chat
    return build


def same_user(app, jar):
    """第二个应用沿用第一个登录的会话。"""
    if not jar:
        jar.append(login(TestClient(app), "consultant"))
        return jar[0]
    return TestClient(app, headers=jar[0].headers, cookies=jar[0].cookies)


def fault(kind, **more):
    return Failed(Fault(kind, **more))


def ask(client, cid, question="问", path="", key=None):
    with client.stream("POST", f"/api/conversations/{cid}/messages{path}", json={"question": question} if not path else None,
                       headers={"idempotency-key": key} if key else {}) as r:
        r.read()
        assert r.status_code == 200, r.text
        return events(r)


def of(evs, kind):
    return [d for k, d in evs if k == kind]


def messages(client, cid):
    return client.get(f"/api/conversations/{cid}/messages").json()["messages"]


@pytest.mark.parametrize("kind,sends", [("限流", 3), ("服务端错误", 3), ("连不上", 3), ("超时", 2), ("输出中断", 2), ("返回无效", 2),
                                        ("额度用完", 1), ("密钥失效", 1), ("上下文超长", 1), ("内容不予回答", 1), ("请求错误", 1)])
def test_each_kind_of_failure_is_sent_again_a_fixed_number_of_times(make, kind, sends):
    _, client, cid, chat = make([{"raise": fault(kind)}] * 5)
    evs = ask(client, cid)
    assert len(chat.seen) == sends and [d["kind"] for d in of(evs, "retry")] == [kind] * (sends - 1)
    end = evs[-1][1]
    assert end["status"] == "failed" and (end["failure"]["source"], end["failure"]["kind"]) == ("大模型服务", kind)
    assert end["failure"]["tried"] == sends - 1 and end["failure"]["actions"] == {"额度用完": [], "密钥失效": [], "上下文超长": [], "内容不予回答": ["rerun"]}.get(kind, ["resume", "rerun"])


def test_different_failures_of_one_step_share_two_retries_and_the_next_step_counts_afresh(make):
    cut, busy = {"raise": fault("输出中断")}, {"raise": fault("限流")}
    _, client, cid, chat = make([cut, busy, {"tools": [("look", {})]}, busy, busy, {"text": ["好"]}])
    evs = ask(client, cid)
    assert evs[-1][1]["status"] == "completed" and [d["attempt"] for d in of(evs, "retry")] == [1, 2, 1, 2]
    _, client, cid, chat = make([cut, busy, busy, {"text": ["不该再发"]}])
    assert ask(client, cid)[-1][1]["status"] == "failed" and len(chat.seen) == 3


def test_text_of_a_broken_send_stays_until_the_new_text_arrives_and_is_not_kept(make):
    _, client, cid, _ = make([{"text": ["半句。\n\n", "没完"], "raise": fault("输出中断")}, {"text": ["整句。"]}])
    evs = [(k, d) for k, d in ask(client, cid) if k != "step"]
    assert [k for k, _ in evs] == ["text", "retry", "reset", "text", "end"] and evs[2][1]["parts"] == 0
    assert [p["markdown"] for p in messages(client, cid)[0]["parts"]] == ["整句。"]


def test_the_wait_the_service_asks_for_is_kept_and_a_long_one_is_not_waited_for(make):
    _, client, cid, chat = make([{"raise": fault("限流", wait=0.2)}, {"text": ["好"]}])
    t0 = time.monotonic()
    evs = ask(client, cid)
    assert time.monotonic() - t0 >= 0.2 and of(evs, "retry")[0]["wait"] == 0.2
    _, client, cid, chat = make([{"raise": fault("限流", wait=16)}, {"text": ["不该再发"]}])
    assert ask(client, cid)[-1][1]["status"] == "failed" and len(chat.seen) == 1


def test_stopping_while_waiting_to_retry_sends_nothing_more(make):
    _, client, cid, chat = make([{"raise": fault("限流")}, {"text": ["不该再发"]}], waits=(5.0, 5.0))
    got = []
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "问"}) as r:
        for line in r.iter_lines():
            got.append(line)
            if line == "event: retry":
                mid = messages(client, cid)[0]["id"]
                client.post(f"/api/conversations/{cid}/messages/{mid}/stop")
    assert messages(client, cid)[0]["status"] == "stopped" and len(chat.seen) == 1


def test_a_failed_answer_continues_from_the_step_that_failed(make):
    app, client, cid, chat = make([{"text": ["先查。"], "tools": [("look", {"对象": "a"})]}, {"text": ["半句。\n\n"], "raise": fault("请求错误")}, {"text": ["是[[t1.状态]]。"]}])
    first = ask(client, cid)
    mid = messages(client, cid)[0]["id"]
    assert [p["markdown"] for p in messages(client, cid)[0]["parts"]] == ["先查。", "半句。"]
    evs = ask(client, cid, path=f"/{mid}/resume", key="k1")
    assert [p["markdown"] for p in of(evs, "resume")[0]["parts"]] == ["先查。"] and of(evs, "reset")[0]["parts"] == 1
    [m] = messages(client, cid)  # 不增加提问
    assert m["status"] == "completed" and [p["markdown"] for p in m["parts"]] == ["先查。", "是[[1]]。"]
    assert evs[-1][1]["run_id"] == first[-1][1]["run_id"] and len(chat.seen) == 3  # 已完成的模型请求不重复
    assert [str(x.content) for x in chat.seen[1]] == [str(x.content) for x in chat.seen[2]]  # 与失败的那次请求相同
    assert [s["status"] for s in run_detail(app, evs)["steps"]] == ["done"] * 3
    assert ask(client, cid, path=f"/{mid}/resume", key="k1")[-1][1]["status"] == "completed" and len(chat.seen) == 3  # 重复点击
    r = client.post(f"/api/conversations/{cid}/messages/{mid}/resume", headers={"idempotency-key": "k2"})
    assert (r.status_code, r.json()["kind"]) == (409, "not_failed")


def test_continuing_after_the_data_changed_answers_from_the_start_in_a_new_run(make):
    app, client, cid, chat = make([{"tools": [("look", {})]}, {"raise": fault("请求错误")}, {"tools": [("look", {})]}, {"text": ["是[[t1.状态]]。"]}])
    first = ask(client, cid)[-1][1]["run_id"]
    STATE["结果"] = "已关"
    mid = messages(client, cid)[0]["id"]
    evs = ask(client, cid, path=f"/{mid}/resume", key="k")
    [restart] = of(evs, "restart")
    [m] = messages(client, cid)
    assert restart["reason"] == "数据已变化" and m["run_id"] == restart["run_id"] != first
    assert m["parts"][-1]["refs"][0]["value"] == "已关" and [s["status"] for s in m["steps"]] == ["done"] * 3
    with psycopg.connect(app.state.db_url) as c:
        assert dict(c.execute("SELECT id::text, outcome FROM run WHERE message_id = %s", (mid,)).fetchall()) == {first: "error", m["run_id"]: "ok"}


def test_answering_again_starts_a_new_run_without_the_finished_steps(make):
    _, client, cid, chat = make([{"tools": [("look", {})]}, {"raise": fault("内容不予回答")}, {"text": ["换个说法。"]}])
    first = ask(client, cid)[-1][1]["run_id"]
    mid = messages(client, cid)[0]["id"]
    assert client.post(f"/api/conversations/{cid}/messages/{mid}/resume", headers={"idempotency-key": "k"}).json()["kind"] == "not_possible"
    evs = ask(client, cid, path=f"/{mid}/rerun", key="k")
    assert evs[-1][1]["status"] == "completed" and evs[-1][1]["run_id"] != first and len(chat.seen[-1]) == 2


def test_only_the_last_question_can_be_continued(make):
    _, client, cid, _ = make([{"raise": fault("请求错误")}, {"text": ["好"]}])
    ask(client, cid)
    ask(client, cid, "再问")
    old = messages(client, cid)[0]
    assert old["failure"]["actions"] == []
    r = client.post(f"/api/conversations/{cid}/messages/{old['id']}/rerun", headers={"idempotency-key": "k"})
    assert (r.status_code, r.json()["kind"]) == (409, "not_last")


def test_a_call_cut_off_halfway_is_run_when_the_answer_continues(make, empty_db):
    """进程在第二个工具执行时退出：重启后这一步为“中断”；继续时每个工具调用都有返回。"""
    gate, ran = threading.Event(), []

    def slow(args, ctx):
        ran.append(args)
        if len(ran) == 1:
            gate.wait(10)
        return ok(值="查到了")
    tools = [ToolSpec("look", "看", ONE, look), ToolSpec("slow", "慢", ONE, slow)]
    app, client, cid, chat = make([{"tools": [("look", {}), ("slow", {})]}, {"text": ["是[[t2.值]]。"]}], tools)
    threading.Thread(target=lambda: ask(client, cid), daemon=True).start()
    for _ in range(100):
        time.sleep(0.02)
        if ran:
            break
    after = create_app(empty_db, ask=Ask(model=ScriptedChat(script=[{"text": ["是[[t2.值]]。"]}]), tools=tools))
    with TestClient(after) as c2:  # 另起一个进程
        c2.headers, c2.cookies = client.headers, client.cookies
        [m] = messages(c2, cid)
        assert m["failure"]["kind"] == "回答中断" and [s["status"] for s in m["steps"]] == ["done", "done", "interrupted"]
        evs = ask(c2, cid, path=f"/{m['id']}/resume", key="k")
        assert evs[-1][1]["status"] == "completed" and len(ran) == 2
    [m] = messages(client, cid)
    assert [s["status"] for s in m["steps"]] == ["done"] * 4 and m["parts"][-1]["refs"][0]["value"] == "查到了"


def test_a_step_that_cannot_be_saved_does_not_stop_the_answer_but_it_cannot_continue(make, monkeypatch):
    from server.observe import steps

    def broken(*a, **k):
        raise psycopg.OperationalError("x")
    monkeypatch.setattr(steps.Recorder, "start", broken)
    _, client, cid, _ = make([{"tools": [("look", {})]}, {"text": ["好"]}, {"raise": fault("请求错误")}])
    assert ask(client, cid)[-1][1]["status"] == "completed"
    assert ask(client, cid)[-1][1]["failure"]["actions"] == ["rerun"]


def test_after_repeated_failures_questions_are_refused_at_once_until_a_trial_succeeds(make):
    now = [0.0]
    _, client, cid, chat = make([{"raise": fault("服务端错误")}] * 5 + [{"text": ["好"]}], breaker=Breaker(lambda: now[0]))
    ask(client, cid)
    assert ask(client, cid)[-1][1]["failure"]["kind"] == "暂停调用" and len(chat.seen) == 5
    assert ask(client, cid)[-1][1]["failure"]["kind"] == "暂停调用" and len(chat.seen) == 5
    now[0] = 61
    assert ask(client, cid)[-1][1]["status"] == "completed"


def test_a_failing_trial_pauses_again_and_only_one_trial_passes():
    now = [0.0]
    b = Breaker(lambda: now[0])
    for _ in range(5):
        assert b.allow("x")
        b.fail("x")
    assert not b.allow("x") and b.allow("别的")
    now[0] = 61
    assert b.allow("x") and not b.allow("x")
    b.fail("x")
    now[0] = 120
    assert not b.allow("x")
    now[0] = 122
    assert b.allow("x")
    b.ok("x")
    assert b.allow("x") and b.allow("x")


def test_a_broken_query_is_tried_once_more_and_a_query_that_keeps_breaking_is_paused(make):
    ran = []

    def broken(args, ctx):
        ran.append(args)
        raise RuntimeError("x")
    script = [{"tools": [("broken", {"对象": str(k)})]} for k in range(4)] + [{"tools": [("look", {})]}, {"text": ["查不到"]}]
    app, client, cid, _ = make(script, [ToolSpec("broken", "坏", ONE, broken), ToolSpec("look", "看", ONE, look)])
    evs = ask(client, cid)
    assert len(ran) == 5 and [d["source"] for d in of(evs, "retry")] == ["查询工具"] * 2  # 第三次调用时满 5 次，不再重试，之后暂停
    said = [s["returned"] for s in run_detail(app, evs)["steps"] if s["tool"]]
    assert said == ["查询失败", "查询失败", "查询失败", "暂停使用", "正常"]


def test_when_the_time_is_up_tools_are_refused_and_an_answer_that_never_comes_fails(make):
    app, client, cid, _ = make([{"tools": [("look", {})]}, {"text": ["根据已有的作答"]}], total=0.0, grace=5)
    evs = ask(client, cid)
    assert evs[-1][1]["status"] == "completed" and [s["returned"] for s in run_detail(app, evs)["steps"] if s["tool"]] == ["已达到上限"]
    _, client, cid, _ = make([{"text": ["一", "二"]}], total=0.0, grace=0.0)
    assert ask(client, cid)[-1][1]["failure"]["kind"] == "时间用完"


def test_what_was_sent_before_never_changes_byte_by_byte(make):
    """更换当前对象、新登记名称、超过 6 问：已发过的部分不变，服务方才能命中缓存。前文中有实际的值，失败的不进入前文。"""
    app, client, cid, chat = make([{"tools": [("look", {})]}, {"text": ["是[[t1.状态]]。"]}, {"raise": fault("请求错误")}] + [{"text": [f"答{k}"]} for k in range(8)])
    send = lambda q, f: client.post(f"/api/conversations/{cid}/messages", json={"question": q, "focus": f})  # noqa: E731
    send("甲某的单子", [{"类型": "甲单", "id": "o1"}])
    send("会失败", None)
    send("再问", [{"类型": "甲单", "id": "o2"}])
    app.state.registry.hidden = [(lambda conn: {"甲某": "某人-1"}, lambda conn, scope: {"某人-1": "甲某"})]
    send("三问", None)
    sent = [[(m.type, str(m.content)) for m in ms] for ms in chat.seen[-2:]]
    assert sent[1][:len(sent[0])] == sent[0]
    assert "是开着。" in sent[0][2][1] and "会失败" not in json.dumps(sent, ensure_ascii=False)


def test_a_question_that_is_too_long_is_refused(make):
    _, client, cid, chat = make([])
    r = client.post(f"/api/conversations/{cid}/messages", json={"question": "字" * 20_001})
    assert (r.status_code, r.json()["kind"]) == (422, "too_long") and messages(client, cid) == [] and chat.seen == []


def after(client, cid, mid, n):
    with client.stream("GET", f"/api/conversations/{cid}/messages/{mid}/events?after={n}") as r:
        r.read()
        return r.status_code, r.text


def test_a_page_that_lost_the_connection_receives_the_rest_in_order(empty_db, store):
    """断线不影响执行；带着最后收到的编号来取，得到其余事件。别人的会话与不存在的结果相同。"""
    migrate(empty_db)
    gate = threading.Event()

    def slow(args, ctx):
        gate.wait(5)
        return ok(值=1)
    chat = ScriptedChat(script=[{"text": ["第一段。\n\n"], "tools": [("slow", {})]}, {"text": ["是[[t1.值]]。"]}])
    app = create_app(empty_db, ask=Ask(model=chat, tools=[ToolSpec("slow", "慢", ONE, slow)]), store=store)
    client, other = login(TestClient(app), "consultant"), TestClient(app, headers={"origin": "http://testserver"})
    with psycopg.connect(empty_db, autocommit=True) as c:
        auth.create_user(c, "other-consultant", "consultant", "pw-other-local")
    other.post("/api/session", json={"login": "other-consultant", "password": "pw-other-local"}).raise_for_status()
    cid = client.post("/api/conversations", json={}).json()["id"]
    whole: list = []
    t = threading.Thread(target=lambda: whole.append(client.post(f"/api/conversations/{cid}/messages", json={"question": "问"}).text))
    t.start()
    for _ in range(200):
        time.sleep(0.02)
        if "text" in str(store.call(lambda r: [r.xrange(k) for k in r.keys("*:events")])):
            break
    mid = messages(client, cid)[0]["id"]
    assert after(other, cid, mid, 0)[0] == after(client, cid, cid, 0)[0] == 404
    late: list = []
    t2 = threading.Thread(target=lambda: late.append(after(client, cid, mid, 2)))
    t2.start()
    gate.set()
    t.join(10)
    t2.join(10)
    blocks = whole[0].split("\n\n")
    assert late[0] == (200, "\n\n".join(blocks[2:]))
    assert 0 < store.call(lambda r: r.ttl(r.keys("*:events")[0])) <= 30
    store.call(lambda r: r.delete(*r.keys("*:events")))
    code, text = after(client, cid, mid, 2)
    assert code == 200 and text.count("event:") == text.count("event: end") == 1


def test_without_redis_the_answer_is_still_given_but_cannot_be_picked_up_again(make):
    gate = threading.Event()

    def slow(args, ctx):
        gate.wait(5)
        return ok(值=1)
    _, client, cid, _ = make([{"tools": [("slow", {})]}, {"text": ["好"]}], [ToolSpec("slow", "慢", ONE, slow)])
    t = threading.Thread(target=lambda: ask(client, cid))
    t.start()
    for _ in range(200):
        time.sleep(0.02)
        if messages(client, cid):
            break
    mid = messages(client, cid)[0]["id"]
    assert after(client, cid, mid, 0)[0] == 503
    gate.set()
    t.join(10)
    assert "completed" in after(client, cid, mid, 0)[1]
