"""问 AI 的工具（agent-tools.md 第 3、5、7 节）：假投影 + 测试库，以某个用户的身份直接调用工具。
判断与业务事实的正确性由规则引擎和关键例子保证，这里只看参数的核对、取数范围和返回结构。"""
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from server import views
from server.ask_ai import tools as T
from server.projection import Projection
from server.query import Queries
from server.registration import SHARED
from server.schema import errors
from server.semantic import Semantic

from .fake_app import Registry

DATA = json.loads(Path(__file__).with_name("fake_projection.json").read_text(encoding="utf-8"))
P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
SCHEMA = """
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL, note text);
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text);
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text);
CREATE TABLE box_tag (id serial PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), tag text NOT NULL);
CREATE TABLE tag (id int PRIMARY KEY, box_id int REFERENCES box(id), word text);
CREATE TABLE fact_box_inspected (box_id int PRIMARY KEY REFERENCES box(id), value text NOT NULL);
"""
ORDER = {"among": "盒子", "include": ["盒子.状态", "=", "打开"], "order": [{"key": "盒子.颜色", "rank": ["蓝", "红"]}, {"key": "盒子.容量"}]}


def node(kind, name, owner=None, aliases=(), **fields):
    return {"kind": kind, "name": name, "aliases": list(aliases), "owner": owner, "refs": ["S1"], "fields": fields}


INDEX = {"nodes": {
    "rule.t.order": node("规则", "装箱顺序", use="calculation", check=ORDER),
    "cap.t.pack": node("业务能力", "装箱", boundary="只管装箱"),
    "act.t.seal": node("业务活动", "封箱", aliases=["封口"], capability="cap.t.pack"),
    "act.t.resize": node("业务活动", "改容量"),
    "obj.t.box": node("业务对象", "盒子"),
    "obj.t.box/status": node("状态", "状态", "obj.t.box"),
    "obj.t.box/color": node("记录属性", "颜色", "obj.t.box", type="枚举"),
    "obj.t.box/capacity": node("记录属性", "容量", "obj.t.box", type="数值"),
    "obj.t.crate": node("业务对象", "木箱"),
    "fact.t.overweight": node("业务事实", "超重"),
    "page:/boxes": node("页面", "盒子列表页", address="/boxes"),
    "obj.t.many": node("业务对象", "枢纽"), **{f"rule.t.m{k}": node("规则", f"第{k}条") for k in range(48)}},
    "edges": [["page:/boxes", "提供", "offers", "可以操作的页面", "act.t.seal"], ["act.t.seal", "属于", "capability", "包括的活动", "cap.t.pack"],
              *(["rule.t.m%d" % k, "作用于", "applies_to", "约束" if k < 45 else "计算", "obj.t.many"] for k in range(48))]}


class Run:
    actor, roles = (None, "consultant"), ("consultant",)

    def __init__(self):
        self.events, self.touched, self.parts = [], [], []

    def touch(self, ids):
        self.touched += [i for i in ids if i]

    def emit(self, kind, data):
        self.events.append((kind, data))

    def show(self, part):
        self.parts.append(part)

    def offer(self, kind, ids, note):
        return len(ids)


@pytest.fixture
def tools(empty_db):
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        c.execute("INSERT INTO box VALUES (1, 'red', 10, 'open', NULL), (2, 'blue', 10, 'sealed', '旧'), (3, 'red', 5, 'open', NULL)")
        c.execute("INSERT INTO item VALUES (11, 1, 3, 'a'), (12, 1, 4, 'b'), (21, 2, 30, 'c')")
        c.execute("INSERT INTO lid VALUES (1, 1, '铁')")
    data = json.loads(json.dumps(DATA))
    data["objects"]["盒子"] |= {"id": "obj.t.box", "label": ["颜色", "备注"]}
    data["semantic"] = {**INDEX, "dangling": []}
    data["tools"] = [{"id": "tool.t.box_list", "name": "盒子列表", "purpose": "列出盒子", "objects": ["盒子"], "needs": [{"name": "颜色"}],
                      "returns": [{"name": "盒子"}]}]
    p = Projection(data)
    q = Queries(p, Registry(), lambda: datetime.now(timezone.utc))
    q.query("box_list", SHARED)(lambda ctx: ctx.at.all("盒子"))
    q.view("box_list", views.params({"颜色": views.text("可选。颜色", ("红", "蓝"))}), ("盒子",), own=("颜色",))(
        lambda ctx, args: views.Listing(ctx.query("box_list"), lambda r: {"盒子": ctx.at.ref("盒子", r["id"], r)}))
    q.component("盒子", "box", {"id": views.text("盒子 id")}, ("盒子",), ("id",))(lambda ctx, args: ({"id": args["id"]}, "一个盒子"))
    semantic = Semantic(INDEX, "fake-1", released={"act.t.seal"})
    specs = {t.name: t for t in T.build(q, semantic, empty_db)}

    def call(name, **args):
        call.run = Run()
        out = specs[name].fn(args, call.run)
        json.dumps(out, default=str)
        assert out["状态"] and set(out) <= {"状态", "数据", "共", "已列出", "使用的条件", "可用的筛选", "错误", "候选", "目录", "说明"}
        return out
    call.specs, call.q, call.semantic = specs, q, semantic
    return call


def ids(ret):
    return [x["对象"]["id"] for x in ret["数据"]["列表"]]


def where(*conditions):
    return [dict(zip(("字段", "比较", "值"), c)) for c in conditions]


def given(**values):
    return [{"字段": f"盒子.{k}", "值": v} for k, v in values.items()]


# ---------- 参数 ----------

def test_the_same_structure_is_sent_to_the_model_and_checked_on_the_server(tools):
    for t in tools.specs.values():
        assert t.params["additionalProperties"] is False and all(x.get("description") for x in t.params["properties"].values())
    out = tools("explore_relations", 编号="act.t.seal", 方向="往里", 多余=1)
    assert out["状态"] == "参数错误" and {e["参数"] for e in out["错误"]} == {"方向", "多余"}
    assert errors(tools.specs["search_definition"].params, {}) == [{"参数": "关键词", "原因": "没有填写"}]


# ---------- 查定义 ----------

def test_searching_keeps_exact_matches_apart_from_close_ones(tools):
    exact = tools("search_definition", 关键词="封口")
    assert [x["编号"] for x in exact["数据"]["精确匹配"]] == ["act.t.seal"] and "说明" not in exact
    near = tools("search_definition", 关键词="封箱子")
    assert near["数据"]["精确匹配"] == [] and near["数据"]["相近的结果"][0]["名称"] == "封箱" and "没有精确匹配" in near["说明"]
    assert "名称中含“第”的共 48 个，这里列出 8 个" in tools("search_definition", 关键词="第")["说明"]
    assert tools("search_definition", 关键词="zzz")["状态"] == "没有找到"
    assert "业务活动" in tools("search_definition", 关键词="封口", 类型=["活动"])["错误"][0]["可选值"]


def test_reading_a_definition_or_the_contents_and_what_it_is_related_to(tools):
    got = tools("read_definition", 编号="act.t.seal")["数据"]
    assert (got["名称"], got["类别"], got["来源"], got["已上线"]) == ("封箱", "业务活动", ["S1"], "是")
    assert got["相关元素"] == [{"编号": "cap.t.pack", "名称": "装箱"}]
    assert got["操作页面"] == [{"名称": "盒子列表页", "地址": "/boxes"}] and "操作页面" not in tools("read_definition", 编号="cap.t.pack")["数据"]
    assert tools("read_definition")["数据"]["业务能力"] == [{"编号": "cap.t.pack", "名称": "装箱", "边界": "只管装箱"}]
    assert tools("read_definition", 编号="act.t.nope")["状态"] == "模型未定义"
    assert tools("explore_relations", 编号="cap.t.pack", 方向="被引用")["数据"]["关系"] == [
        {"编号": "act.t.seal", "名称": "封箱", "类别": "业务活动", "关系": "包括的活动", "方向": "被引用"}]
    assert tools("explore_relations", 编号="cap.t.pack", 方向="引用了")["数据"]["关系"] == []


# ---------- 查数据 ----------

def test_a_predefined_query_answers_in_the_same_structure(tools):
    assert tools("run_query", 查询="盒子列表", 参数={})["共"] == 3
    assert tools("run_query", 查询="盒子列表", 参数={"颜色": "绿"})["错误"][0]["可选值"] == ["红", "蓝"]
    assert tools("run_query", 查询="别的", 参数={})["错误"][0]["可选值"] == ["盒子列表"]


def test_filtering_by_attributes_facts_names_and_related_objects(tools):
    def boxes(*c):
        return ids(tools("filter_objects", 对象="盒子", 条件=where(*c)))
    assert boxes() == ["1", "2", "3"]
    assert boxes(("颜色", "等于", "红"), ("状态", "等于", "打开")) == ["1", "3"]
    assert boxes(("超重", "等于", "是")) == ["2"] and boxes(("容量", "等于", "5")) == ["3"]
    assert boxes(("备注", "未填写")) == ["1", "3"] and boxes(("名称", "包含", "旧 蓝")) == ["2"] and boxes(("id", "等于", "3")) == ["3"]
    assert boxes(("物品.名称", "等于", "b")) == ["1"]
    assert ids(tools("filter_objects", 对象="物品", 条件=where(("盒子.颜色", "等于", "蓝")))) == ["21"]
    assert ids(tools("filter_objects", 对象="物品", 条件=where(("盒子.超重", "等于", "否")))) == ["11", "12"]


def test_a_field_may_be_written_through_several_related_objects(tools):
    """错误提示列出“对象.…”，照着逐层写的要能用。"""
    assert ids(tools("filter_objects", 对象="物品", 条件=where(("盒子.盖子.材质", "等于", "铁")))) == ["11", "12"]
    wrong = tools("filter_objects", 对象="物品", 条件=where(("盒子.盖子.厚度", "等于", "1")))
    assert wrong["状态"] == "参数错误" and "材质" in wrong["错误"][0]["可选值"]


def test_a_listed_object_carries_its_values_related_objects_and_facts(tools):
    [row] = tools("filter_objects", 对象="盒子", 条件=where(("id", "等于", "1")))["数据"]["列表"]
    assert row["对象"] == {"类型": "盒子", "id": "1", "名称": "红"} and row["属性"] == {"容量": 10, "状态": "打开", "颜色": "红"}
    assert (row["业务事实"]["可封箱"], row["业务事实"]["超重"]) == ("是", "否")
    item = tools("filter_objects", 对象="物品", 条件=where(("id", "等于", "21")))["数据"]["列表"][0]
    assert item["相连的对象"] == {"盒子": {"类型": "盒子", "id": "2", "名称": "蓝 · 旧"}}


@pytest.mark.parametrize("condition, options", [
    (("颜色", "等于", "绿"), ["红", "蓝"]), (("重量", "等于", "3"), ["颜色", "超重"]), (("木桶.颜色", "等于", "红"), ["物品"]),
    (("颜色", "不早于", "2027-01-01"), ["等于"]), (("超重", "等于", "很重"), ["是", "否"])])
def test_a_wrong_condition_gives_the_choices_and_never_an_unfiltered_list(tools, condition, options):
    out = tools("filter_objects", 对象="盒子", 条件=where(condition))
    assert out["状态"] == "参数错误" and "数据" not in out and set(options) <= set(out["错误"][0]["可选值"])


def test_undefined_not_released_and_not_found_are_told_apart(tools):
    assert tools("filter_objects", 对象="箱子")["状态"] == "参数错误"
    assert tools("filter_objects", 对象="木箱")["状态"] == "功能未上线"
    assert tools("filter_objects", 对象="盒子", 条件=where(("id", "等于", "99")))["状态"] == "没有找到"


def test_grouping_counts_by_attribute_fact_or_related_attribute(tools):
    def groups(obj, by, *c):
        out = tools("filter_objects", 对象=obj, 分组=by, 条件=where(*c))
        return {x["取值"]: x["数量"] for x in out["数据"]["分组"]}, out["共"]
    assert groups("盒子", "颜色") == ({"红": 2, "蓝": 1}, 3) and groups("盒子", "颜色", ("状态", "等于", "打开")) == ({"红": 2}, 2)
    assert groups("盒子", "超重") == ({"否": 2, "是": 1}, 3) and groups("物品", "盒子.颜色") == ({"红": 2, "蓝": 1}, 3)
    assert groups("盒子", "备注") == ({"未填写": 2, "旧": 1}, 3)


def test_a_long_result_tells_the_total_and_a_long_text_is_left_out_by_name(tools, empty_db):
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("INSERT INTO item SELECT g, 3, 1, 'x' FROM generate_series(100, 169) g")
        c.execute("UPDATE box SET note = repeat('长', 300) WHERE id = 3")
    r = tools("filter_objects", 对象="物品", 条件=where(("盒子.id", "等于", "3")))
    assert (len(r["数据"]["列表"]), r["已列出"], r["共"]) == (20, 20, 70) and r["可用的筛选"]
    r = tools("filter_objects", 对象="盒子")
    assert "备注" in r["说明"] and "备注" not in r["数据"]["列表"][2]["属性"]
    assert len(tools("filter_objects", 对象="盒子", 条件=where(("id", "等于", "3")))["数据"]["列表"][0]["属性"]["备注"]) == 300


# ---------- 假设判断 ----------

def test_an_assumption_uses_only_what_is_given_and_lists_what_is_missing(tools):
    r = tools("evaluate_assumption", 编号="act.t.seal", 假设=given(状态="打开", 颜色="红"))["数据"]
    assert (r["结果类别"], r["结果"], r["需要补充"]) == ("判定", "需要补充信息", ["盒子.超重"])
    assert tools("evaluate_assumption", 编号="封箱", 假设=given(状态="打开", 颜色="红", 超重="否"))["数据"]["结果"] == "允许"
    r = tools("evaluate_assumption", 编号="act.t.seal", 假设=given(状态="打开", 颜色="红", 容量="10"),
              记录=[{"名称": "甲", "取值": [{"字段": "物品.重量", "值": "99"}]}])["数据"]
    assert r["结果"] == "拒绝" and "盒子.超重 = 否" in r["不满足的条件"]
    assert tools("evaluate_assumption", 编号="act.t.resize", 假设=[], 输入=[{"名称": "容量", "值": "200"}])["数据"]["命中的规则"][0]["结果"] == "拒绝"


def test_an_assumed_fact_and_an_assumed_order(tools):
    assert tools("evaluate_assumption", 编号="盒子.可封箱", 假设=given(状态="打开", 超重="否"))["数据"]["结果"] == "是"
    r = tools("evaluate_assumption", 编号="fact.t.sealable", 假设=given(状态="打开"))["数据"]
    assert r["结果"] is None and r["需要补充"] == ["盒子.超重"]

    def order(*rows):
        return tools("evaluate_assumption", 编号="装箱顺序", 假设=[], 记录=[{"名称": n, "取值": given(状态="打开", 颜色=c, 容量=v)} for n, c, v in rows])
    assert order(("a", "红", "1"), ("b", "蓝", "9"))["数据"]["结果"] == ["b", "a"]
    tie = order(("a", "红", "1"), ("b", "红", "1"))
    assert tie["数据"]["结果"] == "未定义" and "相同" in tie["说明"]
    assert order(("a", "红", "1"))["状态"] == "参数错误"


def test_an_assumption_with_wrong_names_gives_the_choices(tools):
    out = tools("evaluate_assumption", 编号="act.t.seal", 假设=[{"字段": "盒子.大小", "值": "大"}, {"字段": "盒子.颜色", "值": "绿"}])
    assert [e["参数"] for e in out["错误"]] == ["假设.1.字段", "假设.2.值"] and "盒子.颜色" in out["错误"][0]["可选值"]
    assert tools("evaluate_assumption", 编号="cap.t.pack", 假设=[])["状态"] == "参数错误"
    assert tools("evaluate_assumption", 编号="act.t.nope", 假设=[])["状态"] == "模型未定义"


# ---------- 界面、提示 ----------

def test_a_component_is_filled_by_the_server_and_the_model_gets_only_a_summary(tools):
    out = tools("show_component", 组件="盒子", id="1")
    assert out["数据"] == {"已显示": "是", "摘要": "一个盒子"}
    assert tools.run.parts[0] == {"type": "component", "component": "box", "name": "盒子", "args": {"id": "1"}, "data": {"id": "1"}}
    assert tools("show_component", 组件="盒子")["错误"] == [{"参数": "id", "原因": "没有填写"}]
    assert tools("offer_choices", 对象="盒子", 选项=["1"], 说明="选")["状态"] == "参数错误"


def test_tools_report_the_model_elements_each_step_touched(tools):
    def touched(name, **args):
        tools(name, **args)
        return set(tools.run.touched)
    assert touched("evaluate_assumption", 编号="act.t.seal", 假设=given(状态="打开")) >= {"act.t.seal", "obj.t.box/status", "obj.t.box/color", "fact.t.overweight"}
    assert touched("filter_objects", 对象="盒子", 条件=where(("颜色", "等于", "红"))) >= {"obj.t.box", "obj.t.box/color", "fact.t.overweight"}
    assert touched("read_definition", 编号="act.t.seal") == {"act.t.seal"}
    assert touched("run_query", 查询="盒子列表", 参数={}) == {"tool.t.box_list", "obj.t.box"}


def test_the_system_prompt_carries_the_queries_the_object_names_and_boundaries_and_a_focused_type_is_described_apart(tools):
    prompt = T.system_prompt(tools.q, tools.semantic)
    for said in ("[[tN.", "fake-1", "装箱：只管装箱", "盒子列表：列出盒子", "颜色：可选。颜色。可选值：红、蓝", "物品"):
        assert said in prompt
    said = T.describe_type(tools.q.p, "obj.t.box")
    assert "焦点对象类型“盒子”" in said and "颜色（蓝、红）" in said and T.describe_type(tools.q.p, "没有的") is None


def test_the_rules_ask_to_say_who_is_meant_what_is_missing_and_when_nothing_is_found():
    """效果由真实模型决定，在发布验收核对；这里只保证提示里有这几条。"""
    from server.ask_ai.runtime import RULES
    for said in ("指的是", "没有找到", "缺什么", "不猜", "查询失败"):
        assert said in RULES


def test_reading_the_database_is_cut_off_by_the_database_itself(tools, empty_db):
    """超时的工具在库里也停下，不留着查询继续跑。"""
    tools.q.component("钟", "clock", {}, ())(lambda ctx, args: ({}, ctx.conn.execute("SHOW statement_timeout").fetchone()[0]))
    specs = {t.name: t for t in T.build(tools.q, tools.semantic, empty_db)}
    assert specs["show_component"].fn({"组件": "钟"}, Run())["数据"]["摘要"] == "20s"


def test_an_instance_leads_to_the_nearest_instance_that_has_a_page(tools, empty_db):
    """对话中的对象“在页面中打开”：有的对象没有自己的页面，沿模型中的到一关联找到最近的、有页面的那个。"""
    from server.auth import Subject
    with psycopg.connect(empty_db) as c:
        at = tools.q.context(Subject("", "", ("consultant",)), c).at
        assert at.home("物品", "21", {"盒子"}) == {"类型": "obj.t.box", "id": "2"} == at.home("盒子", "2", {"盒子"})
        assert at.home("盒子", "2", {"没有的"}) is None and at.home("物品", "99", {"盒子"}) is None


# ---------- 分次列出与长度 ----------

def test_many_relations_give_the_counts_first_and_then_every_one_exactly_once(tools):
    first = tools("explore_relations", 编号="obj.t.many", 方向="全部")
    groups = first["数据"]["按类"]
    assert "关系" not in first["数据"] and first["共"] == sum(g["数量"] for g in groups) == 48
    seen = []
    for g in groups:
        start = 1
        while start:
            out = tools("explore_relations", 编号="obj.t.many", 方向=g["方向"], 关系=g["关系"], 类别=g["类别"], 从第几条=start)
            seen += [(x["编号"], x["关系"]) for x in out["数据"]["关系"]]
            start = start + out["已列出"] if "说明" in out else None
        assert out["共"] == g["数量"]
    assert len(seen) == len(set(seen)) == 48
    wrong = tools("explore_relations", 编号="obj.t.many", 方向="全部", 类别="没有的")
    assert wrong["状态"] == "参数错误" and "规则" in wrong["错误"][0]["可选值"]
    assert tools("explore_relations", 编号="obj.t.many", 方向="全部", 从第几条=0)["状态"] == "参数错误"


def test_a_list_that_is_too_long_drops_whole_rows_and_keeps_the_total(tools, monkeypatch):
    whole = tools("filter_objects", 对象="盒子")
    monkeypatch.setattr(views, "SIZE_LIMIT", views.size(whole["数据"]["列表"][:2]) - 2)
    out = tools("filter_objects", 对象="盒子")
    assert (out["共"], out["已列出"]) == (3, 2) and out["数据"]["列表"] == whole["数据"]["列表"][:2] and "没有全部列出" in out["说明"]
    monkeypatch.setattr(views, "SIZE_LIMIT", 10)
    assert tools("filter_objects", 对象="盒子")["数据"]["列表"] == whole["数据"]["列表"][:1]  # 至少一条，不截断
