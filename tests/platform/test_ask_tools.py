"""问 AI 的只读工具（ask_ai.md 第 2 节“只读工具”）：假投影 + 测试库，以某个用户的身份直接调用工具。
判定与事实的正确性由规则引擎和关键例子保证，这里只看工具的输入核对、取数范围和返回形状。"""
from pathlib import Path

import psycopg
import pytest

from server.ask_ai import tools as T
from server.projection import Projection
from server.scope import Scope
from server.semantic import Semantic

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
SCHEMA = """
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL, note text);
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text);
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text);
CREATE TABLE box_tag (id serial PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), tag text NOT NULL);
CREATE TABLE tag (id int PRIMARY KEY, box_id int REFERENCES box(id), word text);
CREATE TABLE fact_box_inspected (box_id int PRIMARY KEY REFERENCES box(id), value text NOT NULL);
"""


class Run:
    actor = (None, "consultant")

    def __init__(self):
        self.events, self.touched = [], []

    def touch(self, ids):
        self.touched += ids

    def emit(self, kind, data):
        self.events.append((kind, data))


@pytest.fixture
def tools(empty_db):
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        c.execute("INSERT INTO box VALUES (1, 'red', 10, 'open', NULL), (2, 'blue', 10, 'sealed', '旧'), (3, 'red', 5, 'open', NULL)")
        c.execute("INSERT INTO item VALUES (11, 1, 3, 'a'), (12, 1, 4, 'b'), (21, 2, 30, 'c')")
    order = {"among": "盒子", "include": ["盒子.状态", "=", "打开"], "order": [{"key": "盒子.颜色", "rank": ["蓝", "红"]}, {"key": "盒子.容量"}]}
    index = {"nodes": {"rule.t.order": {"kind": "规则", "name": "装箱顺序", "aliases": [], "owner": None, "refs": [],
                                        "fields": {"use": "calculation", "check": order}},
                       "cap.t.pack": {"kind": "业务能力", "name": "装箱", "aliases": [], "owner": None, "refs": [],
                                      "fields": {"boundary": "只管装箱"}},
                       "act.t.seal": {"kind": "业务活动", "name": "封箱", "aliases": ["封口"], "owner": None, "refs": ["S1"],
                                      "fields": {"capability": "cap.t.pack"}}},
             "edges": [["act.t.seal", "所属", "capability", "包含的活动", "cap.t.pack"]]}
    specs = {t.name: t for t in T.build(P, Semantic(index, "fake-1", released={"act.t.seal"}), empty_db, None)}
    run = Run()
    call = lambda name, **args: specs[name].fn(args, run)  # noqa: E731
    call.run = run
    return call


def named(db):
    """给盒子、物品定了名称的同一组工具。"""
    import json
    data = json.loads(Path(__file__).with_name("fake_projection.json").read_text())
    data["objects"]["盒子"]["label"] = ["颜色", "备注"]
    data["objects"]["物品"]["label"] = ["盒子", "名称"]
    return {t.name: t for t in T.build(Projection(data), Semantic({"nodes": {}, "edges": []}, "fake-1"), db, None)}


def ids(ret):
    return [x["id"] for x in ret["实例"]]


def test_listing_filters_by_member_value_names_and_follows_relations(tools):
    assert ids(tools("list_instances", 对象="盒子")) == ["1", "2", "3"]
    assert ids(tools("list_instances", 对象="盒子", 条件={"颜色": "红", "状态": "打开"})) == ["1", "3"]
    assert ids(tools("list_instances", 对象="物品", 关联={"对象": "盒子", "id": "1"})) == ["11", "12"]
    assert tools("list_instances", 对象="盒子", 条件={"颜色": "红"})["实例"][0]["状态"] == "打开"


def test_a_listing_carries_the_facts_of_each_instance_so_states_are_not_read_alone(tools):
    """有的现状是算出来的，不在存储的状态里：列表也带上，与单个实例的一致。"""
    rows = {x["id"]: x["事实"] for x in tools("list_instances", 对象="盒子")["实例"]}
    assert (rows["1"]["可封箱"], rows["2"]["超重"]) == ("是", "是")
    assert rows["1"] == tools("get_instance", 对象="盒子", id="1")["事实"]
    assert "事实" not in tools("list_instances", 对象="物品")["实例"][0]  # 没有业务事实的对象不带


def test_listing_rejects_what_the_model_does_not_have(tools):
    assert "错误" in tools("list_instances", 对象="箱子")
    assert "错误" in tools("list_instances", 对象="盒子", 条件={"重量": 3})
    assert "错误" in tools("list_instances", 对象="盒子", 条件={"颜色": "绿"})


def test_listing_tells_the_real_total_when_it_shows_only_the_first_ones(tools, empty_db):
    """只列前几十条时，“共”是真实总数，模型不用拆开逐段加总（Q-276）。"""
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("INSERT INTO item SELECT g, 3, 1, 'x' FROM generate_series(100, 169) g")
    r = tools("list_instances", 对象="物品", 关联={"对象": "盒子", "id": "3"})
    assert len(r["实例"]) == T.LIMIT and r["共"] == 70 and "70" in r["说明"]


def test_listing_finds_instances_by_part_of_their_name(tools, empty_db):
    """用户只说得出名称的一部分时也找得到：几个词都要出现在名称里，先后不限（Q-276）。"""
    find = lambda **a: named(empty_db)["list_instances"].fn({"对象": "物品", **a}, Run())  # noqa: E731
    assert ids(find(名称包含="红")) == ["11", "12"]
    assert ids(find(名称包含="A 红")) == ["11"]
    assert ids(find(名称包含="红", 条件={"名称": "b"})) == ["12"]
    assert ids(find(名称包含="红", 关联={"对象": "盒子", "id": "2"})) == []
    assert find(名称包含="没有这个")["共"] == 0
    assert "错误" in tools("list_instances", 对象="盖子", 名称包含="红")  # 模型没给这类对象定名称


@pytest.mark.parametrize("name, args", [
    ("get_instance", {"对象": "盒子", "id": "1-抄错"}),
    ("list_instances", {"对象": "物品", "关联": {"对象": "盒子", "id": "1-抄错"}}),
    ("compute_fact", {"事实": "盒子.超重", "对象": {"类型": "盒子", "id": "1-抄错"}}),
    ("check_action", {"活动": "act.t.seal", "对象": {"类型": "盒子", "id": "1-抄错"}}),
    ("rank", {"规则": "rule.t.order", "实例": ["1-抄错"]})])
def test_a_miscopied_id_is_returned_to_the_model_instead_of_ending_the_answer(tools, name, args):
    """大模型偶尔抄错 id：格式不对时数据库会报错，要交回模型改正，不中断回答（Q-276）。"""
    assert "id" in tools(name, **args)["错误"]


def test_an_instance_shows_members_by_value_name_related_instances_and_facts(tools):
    r = tools("get_instance", 对象="盒子", id="1")
    assert r["成员"]["颜色"] == "红" and r["成员"]["备注"] is None and r["成员"]["标签"] == []
    assert r["关联"]["物品"] == [{"类型": "物品", "id": "11"}, {"类型": "物品", "id": "12"}] and r["关联"]["盖子"] is None
    assert r["事实"]["超重"] == "否" and r["事实"]["可封箱"] == "是"
    assert tools("get_instance", 对象="盒子", id="2")["事实"]["超重"] == "是"
    assert tools("get_instance", 对象="物品", id="11")["关联"]["盒子"] == {"类型": "盒子", "id": "1"}
    assert "错误" in tools("get_instance", 对象="盒子", id="9")


def test_judging_an_action_on_an_instance_reads_the_data(tools):
    r = tools("check_action", 活动="act.t.seal", 对象={"类型": "盒子", "id": "1"})
    assert (r["指标"], r["对象"], r["判定"]) == ("act.t.seal", {"类型": "盒子", "id": "1"}, "允许")
    r = tools("check_action", 活动="act.t.seal", 对象={"类型": "盒子", "id": "2"})
    assert r["判定"] == "拒绝" and r["前置条件"]["结果"] == "不满足" and r["前置条件"]["不满足的条件"]
    assert tools("check_action", 活动="act.t.resize", 对象={"类型": "盒子", "id": "1"}, 参数={"容量": 200})["判定"] == "拒绝"
    assert tools("check_action", 活动="act.t.resize", 对象={"类型": "盒子", "id": "1"}, 参数={"容量": 7})["判定"] == "提示"


def test_judging_an_action_on_a_supposed_situation_uses_only_what_is_given(tools):
    sit = {"盒子.状态": "打开", "盒子.颜色": "红"}
    r = tools("check_action", 活动="act.t.seal", 情境=sit)
    assert r["对象"] == {"类型": "盒子", "假设": True} and r["判定"] == "需要补充信息" and r["需要补充"] == ["盒子.超重"]
    assert tools("check_action", 活动="act.t.seal", 情境={**sit, "盒子.超重": "否"})["判定"] == "允许"
    assert tools("check_action", 活动="act.t.seal", 情境={**sit, "盒子.物品": [{"物品.重量": 99}], "盒子.容量": 10})["判定"] == "拒绝"
    assert "错误" in tools("check_action", 活动="act.t.nope", 情境={})
    assert "错误" in tools("check_action", 活动="act.t.seal", 对象={"类型": "物品", "id": "11"})  # 活动作用于盒子


def test_a_fact_is_computed_with_its_basis_or_from_a_supposed_situation(tools):
    r = tools("compute_fact", 事实="盒子.超重", 对象={"类型": "盒子", "id": "2"})
    assert (r["指标"], r["对象"], r["取值"]) == ("fact.t.overweight", {"类型": "盒子", "id": "2"}, "是")
    assert r["依据"]["盒子.容量"] == 10
    assert tools("compute_fact", 事实="fact.t.sealable", 情境={"盒子.状态": "打开", "盒子.超重": "否"})["取值"] == "是"
    r = tools("compute_fact", 事实="fact.t.sealable", 情境={"盒子.状态": "打开"})
    assert r["取值"] is None and r["需要补充"] == ["盒子.超重"]


def test_ranking_orders_real_instances_or_supposed_records(tools):
    r = tools("rank", 规则="rule.t.order", 实例=["1", "2", "3"])
    assert (r["指标"], r["结果"]) == ("rule.t.order", ["3", "1"])
    recs = [{"id": "a", "盒子.状态": "打开", "盒子.颜色": "红", "盒子.容量": 1},
            {"id": "b", "盒子.状态": "打开", "盒子.颜色": "蓝", "盒子.容量": 9}]
    assert tools("rank", 规则="rule.t.order", 记录=recs)["结果"] == ["b", "a"]
    assert tools("rank", 规则="rule.t.order", 记录=recs + [{**recs[0], "id": "c"}])["结果"] == "未定义"
    assert "错误" in tools("rank", 规则="rule.t.nope", 实例=["1"])


def test_counting_groups_by_a_member_or_by_a_fact_and_reports_progress(tools):
    r = tools("count", 对象="盒子", 按="颜色")
    assert r["分组"] == {"红": 2, "蓝": 1} and r["共"] == 3
    assert tools("count", 对象="盒子", 按="颜色", 条件={"状态": "打开"})["分组"] == {"红": 2}
    r = tools("count", 对象="盒子", 按="超重")
    assert r["分组"] == {"否": 2, "是": 1}
    progress = [d for k, d in tools.run.events if k == "progress"]
    assert progress[-1]["done"] == progress[-1]["total"] == 3
    assert "错误" in tools("count", 对象="盒子", 按="重量")


def test_model_tools_locate_read_and_walk_the_semantic_index(tools):
    assert tools("search", 关键词="封口")["candidates"][0]["id"] == "act.t.seal"
    got = tools("get", id="act.t.seal")
    assert got["name"] == "封箱" and got["refs"] == ["S1"] and got["已上线"] is True
    assert "错误" in tools("get", id="act.t.nope")
    top = tools("browse")
    assert top["业务能力"] == [{"id": "cap.t.pack", "名称": "装箱", "边界": "只管装箱"}]
    assert [x["id"] for x in tools("browse", id="cap.t.pack")["包含"]] == ["act.t.seal"]
    assert tools("explore", id="cap.t.pack", 方向="in")["关系"][0]["id"] == "act.t.seal"
    assert tools("explore", id="act.t.seal", 方向="out")["关系"][0] == {"类别": "所属", "含义": "capability", "id": "cap.t.pack",
                                                                     "名称": "装箱", "类型": "业务能力"}


def test_the_system_prompt_carries_rules_version_boundaries_and_the_focused_types(empty_db):
    index = {"nodes": {"cap.t.pack": {"kind": "业务能力", "name": "装箱", "aliases": [], "owner": None, "refs": [],
                                      "fields": {"boundary": "只管装箱"}}}, "edges": []}
    prompt = T.system_prompt(P, Semantic(index, "fake-1"))
    text = prompt([{"类型": "盒子", "id": "1", "名称": "一号"}])
    assert "[[tN." in text and "fake-1" in text and "装箱：只管装箱" in text
    assert "盒子" in text and "颜色（蓝、红）" in text and "物品" in text
    assert "盒子" not in prompt([])
    import json
    data = json.loads(Path(__file__).with_name("fake_projection.json").read_text())
    data["objects"]["盒子"]["id"] = "obj.t.box"
    by_id = T.system_prompt(Projection(data), Semantic(index, "fake-1"))([{"类型": "obj.t.box", "id": "1"}])
    assert "焦点对象类型“盒子”" in by_id


def test_instances_are_named_by_their_identity_following_relations(empty_db, tools):
    specs = named(empty_db)
    listed = specs["list_instances"].fn({"对象": "物品", "关联": {"对象": "盒子", "id": "2"}}, Run())
    assert listed["实例"] == [{"类型": "物品", "id": "21", "名称": "蓝 · 旧 · c"}]
    got = specs["get_instance"].fn({"对象": "物品", "id": "11"}, Run())
    assert got["对象"]["名称"] == "红 · a" and got["关联"]["盒子"]["名称"] == "红"


def test_tools_report_the_model_elements_each_step_touched(empty_db, tools):
    def node(kind, name, owner=None):
        return {"kind": kind, "name": name, "aliases": [], "owner": owner, "refs": [], "fields": {}}
    index = {"nodes": {"obj.t.box": node("业务对象", "盒子"), "obj.t.box/status": node("状态", "状态", "obj.t.box"),
                       "obj.t.box/color": node("记录属性", "颜色", "obj.t.box"), "act.t.seal": node("业务活动", "封箱")},
             "edges": []}
    specs = {t.name: t for t in T.build(P, Semantic(index, "fake-1"), empty_db, None)}

    def touched(name, **args):
        run = Run()
        specs[name].fn(args, run)
        return run.touched
    assert set(touched("check_action", 活动="act.t.seal", 对象={"类型": "盒子", "id": "1"})) >= {
        "act.t.seal", "obj.t.box/status", "obj.t.box/color", "fact.t.overweight"}
    assert set(touched("compute_fact", 事实="盒子.超重", 对象={"类型": "盒子", "id": "1"})) >= {"fact.t.overweight", "obj.t.box"}
    assert set(touched("list_instances", 对象="盒子", 条件={"颜色": "红"})) == {"obj.t.box", "obj.t.box/color", "fact.t.overweight", "fact.t.sealable", "fact.t.inspected"}
    assert touched("get", id="act.t.seal") == ["act.t.seal"]


def test_the_rules_ask_to_say_who_is_meant_what_is_missing_and_when_nothing_is_found():
    """效果由真实模型决定，在发布验收核对；这里只保证提示里有这几条。"""
    from server.ask_ai.runtime import RULES
    for said in ("指的是", "没有找到", "缺什么", "不猜"):
        assert said in RULES


def test_reading_the_database_is_cut_off_by_the_database_itself(empty_db):
    """超时的工具在库里也停下，不留着查询继续跑。"""
    with T.Tools(P, Semantic({"nodes": {}, "edges": []}, "v"), empty_db, Scope(P, None, None)).conn() as c:
        assert c.execute("SHOW statement_timeout").fetchone()[0] not in ("0", None)


def test_an_instance_leads_to_the_nearest_instance_that_has_a_page(empty_db, tools):
    """对话中的对象“在页面中打开”：有的对象没有自己的页面，沿模型中的到一关联找到最近的、有页面的那个。"""
    t = T.Tools(P, Semantic({"nodes": {}, "edges": []}, "v"), empty_db, Scope(P, None, None))
    assert t.home("物品", "21", {"盒子"}) == {"类型": "盒子", "id": "2"}
    assert t.home("盒子", "2", {"盒子"}) == {"类型": "盒子", "id": "2"}
    assert t.home("盒子", "2", {"没有的"}) is None and t.home("物品", "99", {"盒子"}) is None and t.home("没有", "1", {"盒子"}) is None
