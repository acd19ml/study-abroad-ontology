"""语义服务（semantic.md；Q-245）：不含业务内容的假模型经投影生成（model/semantic_index.py）得到索引，
再检验 locate、describe 两个接口和关系。名称都是假的，证明代码不认任何具体元素。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "model"))
import semantic_index  # noqa: E402

from server.semantic import Semantic

ELEMENTS = [
    {"id": "obj.t.order", "name": "甲单", "description": "一张甲单", "identity": ["单号"], "refs": ["Q-1"],
     "attributes": [{"key": "amount", "name": "金额", "type": "数值", "meaning": "甲单的金额", "refs": ["Q-2"]},
                    {"key": "kind", "name": "类型", "type": "枚举",
                     "values": [{"key": "big", "name": "大单"}, {"key": "small", "name": "小单"}], "when_empty": "没分类"}],
     "states": {"key": "status", "values": [{"key": "open", "name": "开着"}, {"key": "closed", "name": "关了"}],
                "initial": "开着", "transitions": [{"from": "开着", "to": "关了", "by": "act.t.close"}]}},
    {"id": "obj.t.item", "name": "乙项", "description": "甲单中的一项",
     "extension_points": [{"id": "ext.t.count", "name": "数乙项", "serves": ["act.t.close"], "description": "按规则数乙项"}],
     "attributes": [{"key": "qty", "name": "数量", "type": "数值"}]},
    {"id": "obj.t.other", "name": "丙物", "description": "名称与术语甲同名的另一样东西"},
    {"id": "rel.t.order_items", "name": "甲单含乙项", "from": "obj.t.order", "to": "obj.t.item", "kind": "composition",
     "cardinality": "1:n"},
    {"id": "act.t.close", "name": "关闭甲单", "executor": "human", "acts_on": "obj.t.order",
     "pre": "甲单.状态 = 开着", "pre_check": ["甲单.状态", "=", "开着"], "post": {"effect": "甲单关了", "emits": ["evt.t.closed"]}},
    {"id": "act.t.reopen", "name": "重开甲单", "executor": "human", "acts_on": "obj.t.order", "confirmed_by": "term.t.gone",
     "pre": "甲单.是大额 = 是", "pre_check": ["甲单.是大额", "=", "是"]},
    {"id": "flow.t.main", "name": "甲单流程", "activities": ["act.t.close", {"activity": "act.t.reopen", "kind": "correction"}], "main_object": "obj.t.order"},
    {"id": "evt.t.closed", "name": "甲单已关闭"},
    {"id": "fact.t.big", "name": "是大额", "of": "obj.t.order", "expr": ["甲单.金额", ">", 10], "definition": "金额超过 10",
     "values": [{"key": "yes", "name": "是"}, {"key": "no", "name": "否"}]},
    {"id": "rule.t.min", "name": "金额下限", "use": "constraint", "applies_to": "act.t.close", "check": ["甲单.金额", "<", 1],
     "condition": "甲单.金额 小于 1", "result": "拦下"},
    {"id": "cap.t.one", "name": "管甲单", "description": "甲单的处理", "boundary": "不管乙项的价格"},
    {"id": "scn.t.one", "name": "要不要关", "description": "甲单金额太小时决定是否关闭",
     "plans": [{"id": "plan.t.close", "name": "直接关", "chosen_by": "term.t.one"}]},
    {"id": "rule.t.spot", "name": "认出要不要关", "use": "recognize", "result": "scn.t.one", "check": ["甲单.金额", "<", 1]},
    {"id": "term.t.one", "name": "术语甲", "definition": "GLOSSARY.md", "maps_to": "obj.t.order", "aliases": ["别名甲"]},
    {"id": "term.t.two", "name": "丙物", "definition": "GLOSSARY.md", "maps_to": "obj.t.other"},
]
MAPS = [{"from": "plan.t.close", "to": ["tool.t.close"], "kind": "plan_tool"}]
GLOSSARY = "## 词\n\n**术语甲**:\n术语甲的定义，写在词汇表里。\n别名：别名甲\n出处：Q-7、Q-8\n\n**丙物**:\n丙物的定义。\n"


@pytest.fixture(scope="module")
def sem() -> Semantic:
    index = semantic_index.build({e["id"]: e for e in ELEMENTS}, GLOSSARY, MAPS)
    return Semantic(index, version="v1", released={"act.t.close"})


def test_locate_finds_an_element_by_a_term_alias_and_says_why(sem):
    hits = sem.locate("别名甲", version="v1")["candidates"]
    assert hits[0]["id"] == "obj.t.order"
    assert "别名甲" in hits[0]["why"]


def test_locate_keeps_every_candidate_when_a_name_is_ambiguous(sem):
    ids = {h["id"] for h in sem.locate("丙物", version="v1")["candidates"]}
    assert {"obj.t.other", "term.t.two"} <= ids


def test_locate_resolves_object_dot_member_to_the_member_node(sem):
    hit = sem.locate("甲单.金额", version="v1")["candidates"][0]
    assert (hit["id"], hit["owner"]) == ("obj.t.order/amount", "obj.t.order")


def test_locate_ranks_free_text_by_overlap_with_names_and_descriptions(sem):
    hits = sem.locate("甲单的金额是怎么算的", version="v1")["candidates"]
    assert hits[0]["id"] == "obj.t.order/amount"
    assert hits[0]["why"] == "文字相近"


def test_locate_with_another_model_version_returns_missing_not_the_current_version(sem):
    r = sem.locate("甲单", version="v0")
    assert r["candidates"] == [] and r["missing"]


def test_describe_gives_names_meanings_value_labels_sources_and_glossary_definitions(sem):
    r = sem.describe(["obj.t.order/kind", "obj.t.order/amount", "term.t.one", "obj.t.nope"], version="v1")
    kind, amount, term = (r["items"][i] for i in ("obj.t.order/kind", "obj.t.order/amount", "term.t.one"))
    assert kind["name"] == "甲单.类型" and kind["values"] == {"big": "大单", "small": "小单"} and kind["when_empty"] == "没分类"
    assert amount["meaning"] == "甲单的金额" and amount["refs"] == ["Q-2"]
    assert term["definition"] == "术语甲的定义，写在词汇表里。\n别名：别名甲"
    assert r["missing"] == [{"id": "obj.t.nope", "why": "找不到"}]


def test_the_sources_of_a_term_are_listed_apart_from_its_definition(sem):
    term = sem.describe(["term.t.one"], version="v1")["items"]["term.t.one"]
    assert "Q-7" not in term["definition"]
    assert term["refs"] == ["Q-7", "Q-8"]


def test_a_member_without_its_own_source_has_that_of_its_object(sem):
    """元模型：属性不写出处的，与所属对象相同。"""
    assert sem.describe(["obj.t.order/kind"], version="v1")["items"]["obj.t.order/kind"]["refs"] == ["Q-1"]


def test_describe_never_falls_back_to_the_loaded_version(sem):
    r = sem.describe(["obj.t.order"], version="v0")
    assert r["items"] == {} and r["missing"][0]["why"] == "版本不匹配"


def test_relations_can_be_read_in_both_directions(sem):
    assert ["obj.t.order", "组合", "rel.t.order_items", "甲单含乙项", "obj.t.item"] in sem.out["obj.t.order"]
    assert ["rule.t.min", "约束", "constrains", "对它的约束", "act.t.close"] in sem.inc["act.t.close"]
    assert "obj.t.order/amount" in sem.members["obj.t.order"]


def test_a_reference_to_a_missing_element_is_kept_aside(sem):
    assert ("act.t.reopen", "confirmed_by", "term.t.gone") in [tuple(x) for x in sem.dangling]


def test_the_real_projection_numbers_elements_and_members_the_same_way_as_the_labels():
    import json

    from server.main import PROJECTION
    from server.projection import Projection
    data = json.loads(PROJECTION.read_text(encoding="utf-8"))
    p = Projection.load(PROJECTION, expect_version=data["version"])
    nodes = p.semantic_index()["nodes"]
    labels = p.labels()
    assert set(labels["members"]) <= set(nodes)
    assert {i for i in labels["elements"] if i.split(".")[0] in ("obj", "act", "fact", "rule")} <= set(nodes)
    assert all(n["kind"] != "业务术语" or n["fields"].get("definition") for n in nodes.values())  # 术语都取到了定义


def test_extension_points_are_nodes_of_their_object_linked_to_the_activities_they_serve(sem):
    r = sem.describe(["ext.t.count"], version="v1")["items"]["ext.t.count"]
    assert (r["kind"], r["description"]) == ("扩展点", "按规则数乙项")
    assert sem.nodes["ext.t.count"]["owner"] == "obj.t.item"
    assert ["ext.t.count", "用于", "serves", "用到的扩展点", "act.t.close"] in sem.edges
    assert sem.dangling == [["act.t.reopen", "confirmed_by", "term.t.gone"]]


def test_every_edge_is_a_relation_of_the_metamodel(sem):
    names = {r["key"]: r["name"] for r in semantic_index.relations()}
    for _src, kind, field, _inv, _dst in sem.edges:
        assert kind == (names[field] if field in names else kind) and kind in names.values()


def test_an_object_contains_its_attributes_and_an_activity_writes_them():
    index = semantic_index.build({e["id"]: e for e in [
        {"id": "ctx.t", "name": "范围"},
        {"id": "obj.t.box", "name": "盒子", "identity": ["颜色"], "attributes": [{"key": "color", "name": "颜色"}]},
        {"id": "act.t.paint", "name": "刷漆", "acts_on": "obj.t.box", "post": {"effect": "换了颜色", "writes": ["盒子.颜色"]}},
        {"id": "scn.t.which", "name": "用哪种漆", "about": "obj.t.box", "plans": [{"id": "plan.t.a", "name": "甲", "chosen_by": "term.t.painter"}]},
        {"id": "term.t.painter", "name": "漆工"}]})
    got = {(a, kind, b) for a, kind, _f, _i, b in index["edges"]}
    assert {("obj.t.box", "包含", "obj.t.box/color"), ("obj.t.box", "由…标识", "obj.t.box/color"), ("act.t.paint", "写入", "obj.t.box/color"),
            ("act.t.paint", "作用于", "obj.t.box"), ("scn.t.which", "候选", "plan.t.a"), ("plan.t.a", "由…选定", "term.t.painter"),
            ("ctx.t", "包含", "obj.t.box")} <= got


# ---------- 系统角色与权限（Q-298）：从授权表采集，只供查询 ----------

ACCESS = {"permissions": {"order:close": {"name": "关闭", "interfaces": ["close"]}, "order:read": {"name": "看甲单", "interfaces": ["orders"]}},
          "roles": {"clerk": {"name": "办事员", "permissions": ["order:close", "order:read"]}, "guest": {"name": "访客", "permissions": ["order:read"]}}}


@pytest.fixture(scope="module")
def granted() -> Semantic:
    return Semantic(semantic_index.build({e["id"]: e for e in ELEMENTS}, GLOSSARY, MAPS, ACCESS), version="v1", released={"act.t.close"})


def test_the_roles_that_can_do_an_activity_are_reached_through_its_interface_and_permission(granted):
    up = lambda i, rel: [e[0] for e in granted.inc.get(i, []) if e[1] == rel]  # noqa: E731
    [interface] = [e[4] for e in granted.out["act.t.close"] if e[1] == "实现"]
    [permission] = up(interface, "允许")
    assert up(permission, "拥有") == ["system_role:clerk"]
    assert granted.roles_for("act.t.close") == ["办事员"]
    assert granted.nodes["act.t.close"]["fields"]["executor"] == "人工"  # 给人和 AI 看的是名称


def test_permissions_and_interfaces_do_not_crowd_the_definitions_unless_asked_for(granted, sem):
    name = granted.nodes["act.t.close"]["name"]
    assert granted.locate(name, version="v1") == sem.locate(name, version="v1")
    assert [c["id"] for c in granted.locate("关闭", kinds=["权限点"], version="v1")["candidates"]] == ["permission:order:close"]
    assert [c["id"] for c in granted.locate("办事员", version="v1")["candidates"]] == ["system_role:clerk"]


# ---------- 检索（semantic.md 第 5 节） ----------

MEANS = {"停用": 0, "关闭": 0, "金额": 1, "价钱": 1, "乙项": 2}


class FakeEncoder:
    """按写明的同义关系给出向量；记下算过几次。"""
    name = "fake"

    def __init__(self):
        self.asked = []

    def texts(self, texts):
        return self._encode(texts)

    def query(self, text):
        self.asked.append(text)
        return self._encode([text])[0]

    def _encode(self, texts):
        import numpy as np
        out = np.full((len(texts), 4), 0.01)
        for row, t in zip(out, texts):
            for word, k in MEANS.items():
                row[k] += word in t
        return out / np.linalg.norm(out, axis=1, keepdims=True)


@pytest.fixture
def meant() -> Semantic:
    return Semantic(semantic_index.build({e["id"]: e for e in ELEMENTS}, GLOSSARY, MAPS, ACCESS), version="v1", encoder=FakeEncoder())


def test_a_definition_is_found_by_other_words_of_the_same_meaning(meant):
    hits = meant.locate("停用")["candidates"]
    assert hits[0]["id"] == "act.t.close" and hits[0]["why"] == "意思相近"


def test_names_with_the_keyword_come_first_and_their_number_is_told(meant):
    got = meant.locate("甲单", limit=3)
    assert got["candidates"][0]["id"] == "obj.t.order" and got["candidates"][0]["why"] == "名称"
    assert all("甲单" in h["name"] for h in got["candidates"]) and len(got["candidates"]) == 3
    assert got["named"] == sum("甲单" in e["name"] for e in ELEMENTS)


def test_an_exact_match_is_followed_by_close_ones(meant):
    hits = meant.locate("金额")["candidates"]
    assert hits[0]["id"] == "obj.t.order/amount" and hits[0]["why"] == "名称"
    assert "rule.t.min" in [h["id"] for h in hits[1:]]


def test_only_the_asked_kinds_are_searched_and_permissions_stay_aside(meant):
    assert {h["kind"] for h in meant.locate("停用", ["业务事实"])["candidates"]} == {"业务事实"}
    assert not {h["kind"] for h in meant.locate("停用", limit=99)["candidates"]} & {"权限点", "接口"}


def test_each_candidate_says_in_one_sentence_what_it_is(meant):
    assert next(h for h in meant.locate("金额")["candidates"] if h["id"] == "obj.t.order/amount")["text"] == "甲单的金额"


def test_the_vectors_are_kept_on_disk_until_a_definition_or_the_model_changes(tmp_path):
    from server.semantic.vectors import vectors
    first, again = FakeEncoder(), FakeEncoder()
    count = []
    first.texts = again.texts = lambda t: count.append(len(t)) or FakeEncoder()._encode(t)
    a = vectors(first, ["甲", "关闭"], tmp_path)
    assert (vectors(again, ["甲", "关闭"], tmp_path) == a).all() and count == [2]
    vectors(again, ["甲", "关闭了"], tmp_path)
    assert count == [2, 2]
    again.name = "other"
    vectors(again, ["甲", "关闭了"], tmp_path)
    assert count == [2, 2, 2] and len(list(tmp_path.iterdir())) == 1  # 旧的不留


def test_a_configured_model_that_is_missing_stops_the_service(tmp_path):
    from server.semantic.vectors import Encoder
    assert Encoder.from_env({}) is None
    with pytest.raises(FileNotFoundError, match="EMBED_MODEL"):
        Encoder.from_env({"EMBED_MODEL": str(tmp_path)})


def test_a_business_scope_is_listed_only_when_its_kind_is_asked_for():
    """业务范围与全部元素相连，列出来占名额却没有帮助（Q-340）。"""
    index = semantic_index.build({e["id"]: e for e in [*ELEMENTS, {"id": "ctx.t", "name": "甲单业务"}]}, GLOSSARY, MAPS)
    s = Semantic(index, version="v1")
    assert "ctx.t" not in [c["id"] for c in s.locate("甲单业务", limit=99)["candidates"]]
    assert [c["id"] for c in s.locate("甲单业务", kinds=["业务范围"])["candidates"]] == ["ctx.t"]


# ---------- 页面（Q-340）：在哪里做一件事 ----------

PAGES = [{"address": "/orders/:id", "name": "甲单详情", "needs": "order:read", "activities": ["act.t.close"]},
         {"address": "/orders", "name": "甲单列表", "menu": "甲单", "needs": "order:read", "activities": ["act.t.close"]}]


def test_the_pages_where_an_activity_is_done(granted):
    s = Semantic(semantic_index.build({e["id"]: e for e in ELEMENTS}, GLOSSARY, MAPS, ACCESS, PAGES), version="v1")
    assert s.pages_for("act.t.close") == [{"名称": "甲单列表", "地址": "/orders"}, {"名称": "甲单详情", "地址": "/orders/:id"}]
    assert s.pages_for("act.t.reopen") == []
    assert [e[4] for e in s.out["page:/orders"] if e[1] == "进入需要"] == ["permission:order:read"]
    assert s.locate("甲单") == {**granted.locate("甲单")}  # 页面不占检索的名额，指明类别时才返回
    assert [c["id"] for c in s.locate("甲单列表", kinds=["页面"])["candidates"]][0] == "page:/orders"
