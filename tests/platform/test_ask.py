"""问 AI 的协议测试（回答协议第 8 节；ask_ai.md 第 4 节）：假模型、假工具，经发问接口看事件顺序与保存的回答。
工具与名称都是假的，不含业务内容。"""
import datetime
import json
import threading
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth
from server.ask_ai import Ask, ToolSpec
from server.db.migrate import migrate
from server.main import create_app, login
from tests.platform.fake_chat import ScriptedChat


def judge(args, ctx):
    ctx.touch(["act.t.close", "obj.t.order/status"])
    return ok(编号="act.t.close", 结果类别="判定", 对象类型="甲单", 结果="不能执行", 不满足的条件=["甲单.状态 = 开着"])


def ok(**data):
    return {"状态": "正常", "数据": data}


def offer(args, ctx):
    from server.views import Stop
    try:
        return ok(已显示=ctx.offer(args["对象"], args["选项"], args.get("说明")))
    except Stop as s:
        return s.result


def orders(args, ctx):
    return ok(列表=[{"类型": "甲单", "id": "o1", "名称": "一号"}, {"类型": "甲单", "id": "o2"}])


def lookup(args, ctx):
    ctx.touch(["obj.t.other"])
    return ok(定义="无关的东西")


# 假的语义索引：推理图的节点名称与边从这里取
INDEX = {"nodes": {
    "act.t.close": {"kind": "业务活动", "name": "关闭", "aliases": [], "owner": None, "refs": [], "fields": {}},
    "obj.t.order": {"kind": "业务对象", "name": "甲单", "aliases": [], "owner": None, "refs": [], "fields": {}},
    "obj.t.order/status": {"kind": "状态", "name": "状态", "aliases": [], "owner": "obj.t.order", "refs": [], "fields": {}},
    "obj.t.other": {"kind": "业务对象", "name": "乙物", "aliases": [], "owner": None, "refs": [], "fields": {"kind": "细分"}}},
    "edges": [["act.t.close", "条件引用", "pre_check", "被引用于前置条件", "obj.t.order/status"]]}

def dated(args, ctx):
    return ok(日期=datetime.date(2027, 1, 15), 编号=uuid.UUID(int=7))


def refuse(args, ctx):
    return {"状态": "参数错误", "错误": [{"参数": "对象", "原因": "没有"}]}


ONE = {"type": "object", "properties": {"对象": {"type": "string"}}}
TOOLS = [
    ToolSpec("refuse", "输入不对时返回错误的判定", {}, refuse, card=True),
    ToolSpec("lookup", "查一个定义", {}, lookup),
    ToolSpec("dated", "返回日期和编号", {}, dated),
    ToolSpec("judge", "判定一张甲单能否关闭", ONE, judge, card=True),
    ToolSpec("orders", "列出甲单", {}, orders),
    ToolSpec("offer_choices", "供点选", {}, offer),
]


def events(resp) -> list[tuple[str, dict]]:
    out, name = [], None
    for line in resp.iter_lines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            out.append((name, json.loads(line.split(":", 1)[1])))
    return out


@pytest.fixture
def make(empty_db):
    migrate(empty_db)

    def build(script, fail_at=None, tools=TOOLS, **limits):
        from server.semantic import Semantic
        app = create_app(empty_db, ask=Ask(model=ScriptedChat(script=script, fail_at=fail_at), tools=tools,
                                           semantic=Semantic(INDEX, "v"), **limits))
        client = login(TestClient(app), "consultant")
        cid = client.post("/api/conversations", json={}).json()["id"]
        return app, client, cid
    return build


def ask(client, cid, question="甲单能关吗", focus=None):
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": question, "focus": focus}) as r:
        assert r.status_code == 200
        return events(r)


def kinds(evs):
    return [k for k, _ in evs if k in ("card", "table", "choices", "text", "end")]


def test_a_judgement_card_is_pushed_when_the_tool_returns_before_any_text(make):
    _, client, cid = make([{"tools": [("judge", {"对象": "o1"})]},
                           {"text": ["结论：", "[[t1.结果]]。\n\n", "说明：状态不对。"]}])
    evs = ask(client, cid)
    assert kinds(evs) == ["card", "text", "text", "end"]
    card = evs[[k for k, _ in evs].index("card")][1]
    assert (card["category"], card["metric"], card["object"], card["value"]) == ("判定", "act.t.close", {"类型": "甲单", "假设": True}, "不能执行")
    text = [d for k, d in evs if k == "text"][0]
    assert text["markdown"] == "结论：[[1]]。" and text["refs"][0]["value"] == "不能执行"
    assert evs[-1][1]["status"] == "completed" and evs[-1][1]["run_id"]


def test_the_second_result_of_the_same_judgement_makes_a_comparison_table_that_reuses_the_cards(make):
    _, client, cid = make([{"tools": [("judge", {"对象": "o1"}), ("judge", {"对象": "o2"})]},
                           {"tools": [("judge", {"对象": "o3"})]}, {"text": ["好了"]}])
    evs = ask(client, cid)
    assert kinds(evs) == ["card", "card", "table", "card", "table", "text", "end"]
    cards = [d["card"] for k, d in evs if k == "card"]
    tables = [d for k, d in evs if k == "table"]
    assert tables[0]["metric"] == "act.t.close" and [r["card"] for r in tables[0]["rows"]] == cards[:2]
    assert tables[1]["table"] == tables[0]["table"] and [r["card"] for r in tables[1]["rows"]] == [cards[2]]  # 只追加新行


def test_choices_only_offer_instances_a_data_tool_returned(make):
    _, client, cid = make([{"tools": [("offer_choices", {"对象": "甲单", "选项": ["o1"], "说明": "选一张"})]},
                           {"tools": [("orders", {})]},
                           {"tools": [("offer_choices", {"对象": "甲单", "选项": ["o1", "o9"], "说明": "选一张"})]},
                           {"tools": [("offer_choices", {"对象": "甲单", "选项": ["o2", "o1"], "说明": "选一张"})]},
                           {"text": ["选吧"]}])
    evs = ask(client, cid)
    choices = [d for k, d in evs if k == "choices"]
    assert len(choices) == 1 and [x["id"] for x in choices[0]["instances"]] == ["o2", "o1"]
    assert choices[0]["instances"][1] == {"类型": "甲单", "id": "o1", "名称": "一号"}


def test_a_value_that_no_result_of_this_question_contains_is_marked_and_counted_apart(make):
    """日期、金额不是引用，且这一问没有查到过：标“无依据”，不计入越界（US-1804-AC13）。"""
    app, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"text": ["2027-01-04 截止，学费 9,000 元，见[[t1.结果]]。"]}])
    evs = ask(client, cid, question="2027年1月4日前能关吗")
    [text] = [d for k, d in evs if k == "text"]
    assert text["markdown"] == "2027-01-04 截止，学费 9,000 元[[2]]，见[[1]]。"
    assert [(r["ref"], r["ok"]) for r in text["refs"]] == [("t1.结果", True), ("9,000 元", False)]
    detail = run_detail(app, evs)
    assert (detail["unsupported"], detail["unbacked"]) == (0, 1)


def test_unresolvable_citations_show_as_unsupported_and_are_counted_in_the_run(make):
    app, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"text": ["是[[t1.结果]]，也是[[t1.编的]]。"]}])
    evs = ask(client, cid)
    text = [d for k, d in evs if k == "text"][0]
    assert [r["ok"] for r in text["refs"]] == [True, False]
    detail = run_detail(app, evs)
    assert detail["unsupported"] == 1 and detail["returns"]["t1"]["数据"]["结果"] == "不能执行"


def test_stopping_keeps_what_was_sent_and_drops_the_unfinished_paragraph(make):
    gate = threading.Event()
    _, client, cid = make([{"text": ["第一段。\n\n", "第二段还没"], "wait": gate}, {"text": ["不该出现"]}])
    got = []
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "说说"}) as r:
        name = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                got.append((name, json.loads(line.split(":", 1)[1])))
                if name == "text":
                    mid = got[-1][1]["message"]
                    assert client.post(f"/api/conversations/{cid}/messages/{mid}/stop").status_code == 200
                    gate.set()
    assert [d["markdown"] for k, d in got if k == "text"] == ["第一段。"]
    assert got[-1] == ("end", got[-1][1]) and got[-1][1]["status"] == "stopped"
    saved = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]
    assert saved["status"] == "stopped" and [p["markdown"] for p in saved["parts"] if p["type"] == "text"] == ["第一段。"]


def test_a_second_question_is_refused_while_one_is_generating(make):
    gate = threading.Event()
    _, client, cid = make([{"text": ["想一想"], "wait": gate}])
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "一"}) as r:
        for line in r.iter_lines():
            if line.startswith("event: step") and not gate.is_set():
                assert client.post(f"/api/conversations/{cid}/messages", json={"question": "二"}).status_code == 409
                gate.set()


def test_after_reconnecting_the_saved_answer_and_focus_come_back(make):
    _, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"text": ["[[f1]]不能关。"]}])
    focus = [{"类型": "甲单", "id": "o1", "名称": "一号"}]
    assert client.put(f"/api/conversations/{cid}/focus", json={"focus": focus}).status_code == 200
    streamed = ask(client, cid, focus=focus)
    saved = client.get(f"/api/conversations/{cid}/messages").json()
    assert saved["focus"] == focus
    m = saved["messages"][0]
    assert m["question"] == "甲单能关吗" and m["focus"] == focus and m["status"] == "completed"
    assert [p["type"] for p in m["parts"]] == ["card", "text"]
    assert m["parts"][1]["refs"][0]["value"]["名称"] == "一号"
    assert m["run_id"] == streamed[-1][1]["run_id"]


def test_a_failure_says_which_step_failed_and_keeps_what_was_sent(make):
    _, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}], fail_at=1)
    evs = ask(client, cid)
    assert kinds(evs) == ["card", "end"]
    assert evs[-1][1]["status"] == "failed" and evs[-1][1]["failed_step"]


def test_messages_left_generating_by_a_restart_are_marked_failed(make, empty_db):
    app, client, cid = make([{"text": ["x"]}])
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("INSERT INTO conversation_message (conversation_id, seq, question, status, model_version)"
                  " VALUES (%s, 1, '旧的', 'generating', 'v')", (cid,))
    with TestClient(create_app(empty_db, ask=Ask(model=ScriptedChat(script=[]), tools=TOOLS))):
        pass  # 进程启动
    assert client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]["status"] == "failed"


def ends_within(seconds, fn):
    """在另一个线程里跑，超时算失败：流一直不结束时测试不跟着卡住。"""
    out = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    t.start()
    t.join(seconds)
    assert out, "回答一直没有结束"
    return out[0]


def test_an_answer_that_cites_a_date_is_saved(make):
    """工具读业务表返回日期、UUID，引用和卡片带着原值：保存时转成文字。"""
    _, client, cid = make([{"tools": [("dated", {})]}, {"text": ["截止[[t1.日期]]，编号[[t1.编号]]。"]}])
    evs = ends_within(5, lambda: ask(client, cid))
    assert evs[-1][1]["status"] == "completed"
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["status"] == "completed"
    assert [r["value"] for p in m["parts"] if p["type"] == "text" for r in p["refs"]] == ["2027-01-15", str(uuid.UUID(int=7))]


def test_an_answer_that_cannot_be_saved_ends_as_failed_instead_of_generating_forever(make):
    _, client, cid = make([{"text": ["坏\x00字"]}, {"text": ["好了"]}])  # 数据库不收空字符
    evs = ends_within(5, lambda: ask(client, cid))
    assert evs[-1][1]["status"] == "failed" and "保存" in evs[-1][1]["failed_step"]
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["status"] == "failed"
    assert ends_within(5, lambda: ask(client, cid))[-1][1]["status"] == "completed"  # 可以接着问


def test_an_old_run_that_only_counted_its_steps_still_opens(make, empty_db):
    """早期的运行只记了步数，没有步骤：照常打开，只是没有步骤可看。"""
    _, client, cid = make([{"text": ["x"]}])
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "旧的"}) as r:
        events(r)
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("DELETE FROM run_step")
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["question"] == "旧的" and m["steps"] == []


def test_conversations_belong_to_their_owner(make, empty_db):
    app, client, cid = make([{"text": ["x"]}])
    with psycopg.connect(empty_db, autocommit=True) as c:  # 另一位顾问
        auth.create_user(c, "second", "consultant", "correct horse")
    other = TestClient(app, headers={"origin": "http://testserver"})
    assert other.post("/api/session", json={"login": "second", "password": "correct horse"}).status_code == 200
    assert other.get(f"/api/conversations/{cid}/messages").status_code == 404
    assert [c["id"] for c in client.get("/api/conversations").json()["conversations"]] == [cid]
    assert client.delete(f"/api/conversations/{cid}").status_code == 200
    assert client.get("/api/conversations").json()["conversations"] == []


def test_sending_again_with_the_same_key_replays_the_answer_instead_of_asking_twice(make):
    _, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"text": ["好了"]}])
    body = {"question": "甲单能关吗", "idempotency_key": "k1"}
    with client.stream("POST", f"/api/conversations/{cid}/messages", json=body) as r:
        first = events(r)
    with client.stream("POST", f"/api/conversations/{cid}/messages", json=body) as r:
        again = events(r)
    assert kinds(again) == kinds(first) == ["card", "text", "end"]
    assert again[-1][1]["run_id"] == first[-1][1]["run_id"]
    assert len(client.get(f"/api/conversations/{cid}/messages").json()["messages"]) == 1


def test_with_a_configured_model_the_app_asks_with_the_real_read_tools(empty_db):
    migrate(empty_db)

    class Llm:
        def __init__(self):
            self.runs, self.config = [], __import__("server.llm", fromlist=["Config"]).Config("u", "k", {"default": "m"}, 0, 0)

        def chat(self, task, run_id):
            from server.llm.chat import Chat
            self.runs.append((task, run_id))
            model = ScriptedChat(script=[{"tools": [("read_definition", {})]}, {"text": ["见[[t1.业务能力]]"]}])
            return Chat(lambda watch: model)

    llm = Llm()
    client = login(TestClient(create_app(empty_db, llm_client=llm)), "consultant")
    cid = client.post("/api/conversations", json={}).json()["id"]
    evs = ask(client, cid, "能做什么")
    assert evs[-1][1]["status"] == "completed" and llm.runs == [("ask_ai", evs[-1][1]["run_id"])]
    assert [d["refs"][0]["ok"] for k, d in evs if k == "text"] == [True]


def test_the_run_keeps_each_step_and_a_reasoning_graph_marking_what_the_answer_used(make):
    app, client, cid = make([{"tools": [("lookup", {}), ("judge", {"对象": "o1"})]}, {"text": ["是[[t2.结果]]。"]}])
    evs = ask(client, cid)
    done = [d for k, d in evs if k == "step" and d["status"] == "done"]
    judge_done = next(d for d in done if d["node"] == "judge")
    assert {n["id"] for n in judge_done["nodes"]} == {"act.t.close", "obj.t.order/status"}
    assert judge_done["edges"] == [["act.t.close", "条件引用", "pre_check", "被引用于前置条件", "obj.t.order/status"]]
    with psycopg.connect(app.state.db_url) as c:
        actor, actor_id = c.execute("SELECT actor, actor_id::text FROM run WHERE id = %s", (evs[-1][1]["run_id"],)).fetchone()
        owner = c.execute("SELECT id::text FROM app_user WHERE login = 'gate-consultant'").fetchone()[0]
    assert (actor, actor_id) == ("consultant", owner)
    detail = run_detail(app, evs)
    steps = [x for x in detail["steps"] if x["tool"]]
    assert [(x["tool"], x["args"], x["ret"]) for x in steps] == [("lookup", {}, "t1"), ("judge", {"对象": "o1"}, "t2")]
    assert all(isinstance(x["ms"], int) for x in steps)
    used = {n["id"]: n["used"] for n in detail["graph"]["nodes"]}
    assert used == {"obj.t.other": False, "act.t.close": True, "obj.t.order/status": True}
    assert detail["graph"]["nodes"][0]["name"] == "乙物"


def test_graph_nodes_keep_their_element_kind_when_the_element_has_a_kind_field_of_its_own(make):
    _, client, cid = make([{"tools": [("lookup", {})]}, {"text": ["好了"]}])
    nodes = [n for k, d in ask(client, cid) if k == "step" for n in d.get("nodes") or []]
    assert [(n["id"], n["kind"]) for n in nodes] == [("obj.t.other", "业务对象")]


def test_saved_answers_come_back_with_their_reasoning_graph_and_steps(make):
    _, client, cid = make([{"tools": [("lookup", {}), ("judge", {"对象": "o1"})]}, {"text": ["是[[t2.结果]]。"]}])
    ask(client, cid)
    m = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]
    assert [(s["actor"], s["tool"]) for s in m["steps"] if s["tool"]] == [("读取", "lookup"), ("系统", "judge")]
    assert {n["id"]: n["used"] for n in m["graph"]["nodes"]}["obj.t.other"] is False


def test_each_model_turn_is_an_ai_step_and_the_run_keeps_the_history_the_model_saw(make):
    app, client, cid = make([{"text": ["第一问的回答。"]}, {"tools": [("judge", {"对象": "o1"})]}, {"text": ["是[[t1.结果]]。"]}])
    ask(client, cid, question="先问一句")
    evs = ask(client, cid, question="那能关吗")
    ai = [(d["node"], d["status"]) for k, d in evs if k == "step" and d["actor"] == "AI"]
    assert ai == [("思考", "running"), ("决定下一步", "done"), ("思考", "running"), ("写回答", "done")]
    detail = run_detail(app, evs)
    assert [(x["actor"], x["tool"] or x["label"]) for x in detail["steps"]] == [
        ("AI", "决定下一步"), ("系统", "judge"), ("AI", "写回答")]
    assert detail["history"] == [{"question": "先问一句", "answer": "第一问的回答。"}]


def test_saved_answers_say_whether_the_asker_already_marked_them_wrong(make):
    _, client, cid = make([{"text": ["好。"]}])
    ask(client, cid)
    rid = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]["run_id"]
    assert client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]["marked_wrong"] is False
    client.post(f"/api/runs/{rid}/feedback", json={"note": "不对"}, headers={"idempotency-key": "k"}).raise_for_status()
    assert client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]["marked_wrong"] is True


def test_a_tool_error_goes_back_to_the_model_without_making_a_card(make):
    _, client, cid = make([{"tools": [("refuse", {})]}, {"text": ["换个对象再试。"]}])
    evs = ask(client, cid)
    assert "card" not in kinds(evs)


# ---------- 护栏：步数上限、重复调用、工具超时（架构设计第 6 节；工单 18） ----------

def run_detail(app, evs):
    from server.observe.queries import original
    with psycopg.connect(app.state.db_url) as c:
        return original(c, evs[-1][1]["run_id"], app.state.topics, app.state.semantic)


def test_at_the_step_limit_tools_are_refused_and_the_model_answers_with_what_it_has(make):
    app, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"tools": [("judge", {"对象": "o2"})]},
                             {"text": ["只查到一张。"]}], max_steps=3)
    evs = ask(client, cid)
    assert kinds(evs) == ["card", "text", "end"] and evs[-1][1]["status"] == "completed"
    detail = run_detail(app, evs)
    assert list(detail["returns"]) == ["t1"] and detail["limited"] is True


def test_a_model_that_keeps_calling_tools_past_the_limit_is_cut_off(make):
    app, client, cid = make([{"tools": [("judge", {"对象": f"o{k}"})]} for k in range(20)], max_steps=3)
    evs = ask(client, cid)
    assert evs[-1][1]["status"] == "failed" and "步" in evs[-1][1]["failed_step"]
    assert kinds(evs) == ["card", "end"]  # 已显示的保留
    assert len([s for s in run_detail(app, evs)["steps"] if s["actor"] == "AI"]) <= 3


def test_the_same_call_twice_is_not_run_again_but_pointed_to_the_earlier_return(make):
    ran = []

    def count(args, ctx):
        ran.append(args)
        return ok(编号="act.t.close", 结果类别="判定", 对象类型="甲单", 结果="能")
    tool = ToolSpec("judge", "判定", ONE, count, card=True)
    app, client, cid = make([{"tools": [("judge", {"对象": "o1"})]}, {"tools": [("judge", {"对象": "o1"})]}, {"text": ["好了"]}], tools=[tool])
    evs = ask(client, cid)
    assert len(ran) == 1 and kinds(evs) == ["card", "text", "end"]
    assert [s["returned"] for s in run_detail(app, evs)["steps"] if s["tool"]] == ["正常", "重复调用"]


def test_a_call_that_failed_may_be_tried_again(make):
    _, client, cid = make([{"tools": [("offer_choices", {"对象": "甲单", "选项": ["o1"]})]}, {"tools": [("orders", {})]},
                           {"tools": [("offer_choices", {"对象": "甲单", "选项": ["o1"]})]}, {"text": ["选吧"]}])
    assert "choices" in kinds(ask(client, cid))


def test_a_tool_that_does_not_return_in_time_is_reported_to_the_model_and_its_late_result_is_ignored(make):
    gate, late = threading.Event(), threading.Event()

    def slow(args, ctx):
        gate.wait(10)
        ctx.touch(["obj.t.other"])
        ctx.emit("late", {})
        late.set()
        return ok(定义="太晚了")

    def then(args, ctx):
        gate.set()
        assert late.wait(5)
        return ok(定义="及时")
    app, client, cid = make([{"tools": [("slow", {})]}, {"tools": [("then", {})]}, {"text": ["没查到"]}],
                            tools=[ToolSpec("slow", "慢", {}, slow), ToolSpec("then", "快", {}, then)], tool_timeout=0.2)
    evs = ends_within(8, lambda: ask(client, cid))
    assert evs[-1][1]["status"] == "completed" and "late" not in [k for k, _ in evs]
    detail = run_detail(app, evs)
    assert "没有返回" in detail["returns"]["t1"]["说明"] and detail["graph"]["nodes"] == []


def test_a_tool_that_breaks_is_reported_as_a_failure_not_as_no_data(make):
    def broken(args, ctx):
        raise RuntimeError("连不上")
    app, client, cid = make([{"tools": [("broken", {})]}, {"text": ["查询出了故障"]}], tools=[ToolSpec("broken", "坏的", {}, broken)])
    evs = ask(client, cid)
    assert evs[-1][1]["status"] == "completed" and run_detail(app, evs)["returns"]["t1"]["状态"] == "查询失败"


def test_a_component_is_pushed_and_saved_with_the_content_of_that_moment(make):
    def show(args, ctx):
        ctx.show({"type": "component", "component": "thing", "name": "某组件", "args": {}, "data": {"n": 1}})
        return ok(已显示="是", 摘要="一件")
    _, client, cid = make([{"tools": [("show_component", {})]}, {"text": ["见上。"]}], tools=[ToolSpec("show_component", "显示", {}, show)])
    evs = ask(client, cid)
    [part] = [d for k, d in evs if k == "component"]
    assert part["data"] == {"n": 1} and part["at"]
    saved = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]["parts"][0]
    assert saved == {k: v for k, v in part.items() if k != "message"}


NAMES = {"林晓": "学生-1", "周远": "学生-2"}


@pytest.fixture
def named(empty_db):
    """两位学生：林晓归提问人负责，周远归别人。工具返回林晓的一行。"""
    migrate(empty_db)

    def build(script, tools=()):
        got: list = []

        def find(args, run):
            got.append(args)
            return {"状态": "正常", "数据": {"学生": {"类型": "学生", "id": "s1", "名称": args.get("姓名", "林晓")}}} if args.get("姓名", "林晓") == "林晓" else {"状态": "没有找到"}

        def broken(args, run):
            raise ValueError(f"没有这个取值：{args}")
        chat = ScriptedChat(script=script)
        app = create_app(empty_db, ask=Ask(model=chat, tools=[ToolSpec("find", "查学生", {"type": "object", "properties": {"姓名": {"type": "string"}}}, find),
                                                              ToolSpec("broken", "出错", {"type": "object", "properties": {"姓名": {"type": "string"}}}, broken)]))
        app.state.registry.hidden = [(lambda conn: NAMES, lambda conn, scope: {"学生-1": "林晓"})]
        client = login(TestClient(app), "consultant")
        return app, client, client.post("/api/conversations", json={}).json()["id"], chat, got
    return build


def said(chat) -> str:
    return json.dumps([[str(m.content) for m in ms] for ms in chat.seen], ensure_ascii=False)


def test_the_model_sees_codes_while_tools_and_the_asker_see_names(named):
    app, client, cid, chat, got = named([{"tools": [("find", {"姓名": "学生-1"})]}, {"text": ["学生-", "1 有", "申请：[[t1.学生.名称]]"]}, {"text": ["好"]}])
    evs = ask(client, cid, "林晓有申请吗")
    assert got == [{"姓名": "林晓"}]
    text = next(d for k, d in evs if k == "text")
    assert text["markdown"] == "林晓 有申请：[[1]]" and text["refs"][0]["value"] == "林晓"
    ask(client, cid, "再说一遍")  # 前文也换成代号
    assert "林晓" not in said(chat) and "学生-1" in said(chat)
    first = client.get(f"/api/conversations/{cid}/messages").json()["messages"][0]
    assert first["question"] == "林晓有申请吗" and next(s for s in first["steps"] if s["tool"])["args"] == {"姓名": "林晓"}
    with psycopg.connect(app.state.db_url) as c:
        assert "林晓" not in c.execute("SELECT (SELECT string_agg(request::text || detail::text, '') FROM run) || (SELECT string_agg(coalesce(input::text, '') || output::text, '') FROM run_step)").fetchone()[0]


def test_a_code_of_another_consultants_student_is_not_turned_into_a_name(named):
    """代号从别处得来的，不能借回答得知是谁；自己在问题里写了姓名的，照原样显示，看不出系统中有没有这个人。"""
    _, client, cid, _, _ = named([{"text": ["学生-2 不清楚"]}, {"text": ["没有找到学生-2"]}])
    assert next(d for k, d in ask(client, cid, "学生-2 是谁") if k == "text")["markdown"] == "学生-2 不清楚"
    assert next(d for k, d in ask(client, cid, "周远是谁") if k == "text")["markdown"] == "没有找到周远"


@pytest.mark.parametrize("given, looked_up", [("f809b8", "林晓"), ("student-f809b8", "林晓"), ("a1b2c3", "a1b2c3"), ("f809b8fe-e8e2", "f809b8fe-e8e2")])
def test_a_code_without_its_prefix_is_still_turned_into_the_name_for_a_tool(named, given, looked_up):
    """大模型常把代号“学生-f809b8”的前缀去掉或译成英文，当作编号去查（Q-333）。没有权限查看的代号和更长的编号照原样。"""
    app, client, cid, _, got = named([{"tools": [("find", {"姓名": given})]}, {"text": ["好"]}])
    app.state.registry.hidden = [(lambda conn: {"林晓": "学生-f809b8", "周远": "学生-a1b2c3"}, lambda conn, scope: {"学生-f809b8": "林晓"})]
    ask(client, cid)
    assert got == [{"姓名": looked_up}]


def test_a_broken_tool_leaves_no_business_value_in_the_log(named, caplog):
    _, client, cid, _, _ = named([{"tools": [("broken", {"姓名": "学生-1"})]}, {"text": ["没有查到"]}])
    ask(client, cid)
    assert "ValueError" in caplog.text and "林晓" not in caplog.text


# ---------- 思考内容 ----------

def shown_thinking(evs) -> dict[int, str]:
    """页面的拼法：每段写明从第几个字开始，重复收到或重试时覆盖。"""
    out: dict[int, str] = {}
    for d in (d for k, d in evs if k == "thinking"):
        out[d["step"]] = out.get(d["step"], "")[:d["at"]] + d["text"]
    return out


def test_thinking_is_streamed_apart_from_the_answer_and_kept_with_its_step(make):
    app, client, cid = make([{"think": ["先看", "定义。再", "回答"], "tools": [("lookup", {})]}, {"think": ["够了。"], "text": ["能关"]}])
    evs = ask(client, cid)
    assert shown_thinking(evs) == {1: "先看定义。再回答", 3: "够了。"}
    assert [d["markdown"] for k, d in evs if k == "text"] == ["能关"]
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert [s["thinking"] for s in m["steps"]] == ["先看定义。再回答", None, "够了。"]
    assert [s["thinking"] for s in run_detail(app, evs)["steps"]] == ["先看定义。再回答", None, "够了。"]


def test_thinking_does_not_count_as_the_first_part_of_the_answer(make):
    app, client, cid = make([{"think": ["想。"], "raise": RuntimeError("x")}])
    evs = ask(client, cid)
    assert shown_thinking(evs) == {1: "想。"} and evs[-1][1]["status"] == "failed"
    assert run_detail(app, evs).get("first_ms") is None


def test_a_retry_starts_the_thinking_of_its_step_again(make):
    import httpx
    _, client, cid = make([{"think": ["第一次想。想到"], "raise": httpx.ReadError("断了")}, {"think": ["重想。"], "text": ["好"]}], waits=(0.01,))
    assert shown_thinking(ask(client, cid)) == {1: "重想。"}
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["steps"][0]["thinking"] == "重想。"


def test_stopping_keeps_the_thinking_so_far(make):
    gate = threading.Event()
    _, client, cid = make([{"think": ["想到一半"], "text": ["第一段。\n\n", "第二段还没"], "wait": gate}])
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"question": "说说"}) as r:
        for line in r.iter_lines():
            if line.startswith("data:") and "markdown" in (d := json.loads(line.split(":", 1)[1])):
                client.post(f"/api/conversations/{cid}/messages/{d['message']}/stop")
                gate.set()
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["status"] == "stopped" and m["steps"][0]["thinking"] == "想到一半"


def test_the_asker_sees_names_in_the_thinking_while_the_record_and_the_model_have_codes(named):
    """代号可能被拆在两段中：拼完整后再还原。没有权限查看的照原样。"""
    app, client, cid, chat, _ = named([{"think": ["先查学生-", "1 和学生-", "2。完"], "text": ["好"]}, {"text": ["好"]}])
    assert shown_thinking(ask(client, cid, "怎样了")) == {1: "先查林晓 和学生-2。完"}
    [m] = client.get(f"/api/conversations/{cid}/messages").json()["messages"]
    assert m["steps"][0]["thinking"] == "先查林晓 和学生-2。完"
    with psycopg.connect(app.state.db_url) as c:
        assert c.execute("SELECT output->>'thinking' FROM run_step").fetchone()[0] == "先查学生-1 和学生-2。完"
    ask(client, cid, "再说一遍")
    assert "先查" not in said(chat)  # 思考不作为以后追问的前文
