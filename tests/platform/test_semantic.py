"""语义服务（semantic.md；Q-245）：不含业务内容的假模型经投影生成（model/semantic_index.py）得到索引，
再检验 locate、assemble、paths、describe 四个接口。名称都是假的，证明代码不认任何具体元素。"""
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
    {"id": "role.t.clerk", "name": "办事员", "description": "办事的人"},
    {"id": "act.t.close", "name": "关闭甲单", "role": "role.t.clerk", "acts_on": "obj.t.order",
     "pre": "甲单.状态 = 开着", "pre_check": ["甲单.状态", "=", "开着"], "post": {"effect": "甲单关了", "emits": ["evt.t.closed"]}},
    {"id": "act.t.reopen", "name": "重开甲单", "role": "role.t.clerk", "acts_on": "obj.t.order", "confirmed_by": "role.t.gone",
     "pre": "甲单.是大额 = 是", "pre_check": ["甲单.是大额", "=", "是"]},
    {"id": "flow.t.main", "name": "甲单流程", "activities": ["act.t.close", {"activity": "act.t.reopen", "kind": "correction"}], "main_object": "obj.t.order"},
    {"id": "evt.t.closed", "name": "甲单已关闭"},
    {"id": "fact.t.big", "name": "是大额", "of": "obj.t.order", "expr": ["甲单.金额", ">", 10], "definition": "金额超过 10",
     "values": [{"key": "yes", "name": "是"}, {"key": "no", "name": "否"}]},
    {"id": "rule.t.min", "name": "金额下限", "use": "constraint", "applies_to": "act.t.close", "check": ["甲单.金额", "<", 1],
     "condition": "甲单.金额 小于 1", "result": "拦下"},
    {"id": "cap.t.one", "name": "管甲单", "description": "甲单的处理", "boundary": "不管乙项的价格"},
    {"id": "scn.t.one", "name": "要不要关", "description": "甲单金额太小时决定是否关闭",
     "plans": [{"id": "plan.t.close", "name": "直接关", "chosen_by": "role.t.clerk"}]},
    {"id": "rule.t.spot", "name": "认出要不要关", "use": "recognize", "result": "scn.t.one", "check": ["甲单.金额", "<", 1]},
    {"id": "term.t.one", "name": "术语甲", "definition": "GLOSSARY.md", "maps_to": "obj.t.order", "aliases": ["别名甲"]},
    {"id": "term.t.two", "name": "丙物", "definition": "GLOSSARY.md", "maps_to": "obj.t.other"},
]
MAPS = [{"from": "plan.t.close", "to": ["tool.t.close"], "kind": "plan_tool"}]
GLOSSARY = "## 词\n\n**术语甲**:\n术语甲的定义，写在词汇表里。\n别名：别名甲\n\n**丙物**:\n丙物的定义。\n"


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


def test_paths_follow_relations_in_both_directions_with_cardinality(sem):
    there = sem.paths("obj.t.order", "obj.t.item", version="v1")["paths"]
    back = sem.paths("obj.t.item", "obj.t.order", version="v1")["paths"]
    assert there == [{"steps": [{"relation": "rel.t.order_items", "direction": "正向", "cardinality": "1:n", "kind": "组合"}]}]
    assert back[0]["steps"][0]["direction"] == "反向"


def test_paths_say_there_is_none_rather_than_guessing(sem):
    assert sem.paths("obj.t.order", "obj.t.other", version="v1")["paths"] == []


def test_describe_gives_names_meanings_value_labels_sources_and_glossary_definitions(sem):
    r = sem.describe(["obj.t.order/kind", "obj.t.order/amount", "term.t.one", "obj.t.nope"], version="v1")
    kind, amount, term = (r["items"][i] for i in ("obj.t.order/kind", "obj.t.order/amount", "term.t.one"))
    assert kind["name"] == "甲单.类型" and kind["values"] == {"big": "大单", "small": "小单"} and kind["when_empty"] == "没分类"
    assert amount["meaning"] == "甲单的金额" and amount["refs"] == ["Q-2"]
    assert term["definition"] == "术语甲的定义，写在词汇表里。\n别名：别名甲"
    assert r["missing"] == [{"id": "obj.t.nope", "why": "找不到"}]


def test_describe_never_falls_back_to_the_loaded_version(sem):
    r = sem.describe(["obj.t.order"], version="v0")
    assert r["items"] == {} and r["missing"][0]["why"] == "版本不匹配"


def test_assemble_rules_brings_every_constraint_and_the_full_definition_of_what_they_read(sem):
    r = sem.assemble(["act.t.close"], "M4", version="v1")
    assert {"rule.t.min", "obj.t.order/status", "obj.t.order/amount"} <= set(r["nodes"])
    assert r["nodes"]["rule.t.min"]["condition"] == "甲单.金额 小于 1"
    assert ["rule.t.min", "约束", "constrains", "对它的约束", "act.t.close"] in r["edges"]


def test_assemble_rules_follows_a_fact_in_a_precondition_down_to_the_members_its_expression_reads(sem):
    r = sem.assemble(["act.t.reopen"], "M4", version="v1")
    assert {"fact.t.big", "obj.t.order/amount"} <= set(r["nodes"])


def test_assemble_flow_places_an_activity_in_its_flow_with_roles_transitions_events_and_neighbours(sem):
    r = sem.assemble(["act.t.close"], "M3", version="v1")
    assert {"flow.t.main", "role.t.clerk", "obj.t.order/status", "evt.t.closed", "act.t.reopen"} <= set(r["nodes"])
    assert r["nodes"]["flow.t.main"]["activities"][0] == "act.t.close"


def test_assemble_marks_activities_outside_this_release(sem):
    r = sem.assemble(["act.t.close"], "M3", version="v1")
    assert r["nodes"]["act.t.close"]["released"] is True and r["nodes"]["act.t.reopen"]["released"] is False
    assert {"id": "act.t.reopen", "why": "当前未上线"} in r["missing"]


def test_assemble_tells_a_missing_entry_from_a_missing_dependency(sem):
    assert sem.assemble(["obj.t.nope"], "M1", version="v1")["missing"] == [{"id": "obj.t.nope", "why": "找不到入口"}]
    r = sem.assemble(["act.t.reopen"], "M3", version="v1")
    assert {"id": "role.t.gone", "why": "必需依赖缺失", "from": "act.t.reopen", "field": "confirmed_by"} in r["missing"]


def test_assemble_definition_of_a_term_reaches_the_element_its_members_facts_and_neighbours(sem):
    r = sem.assemble(["term.t.one"], "M1", version="v1")
    assert {"obj.t.order", "obj.t.order/amount", "obj.t.order/kind", "obj.t.order/status", "fact.t.big", "obj.t.item"} <= set(r["nodes"])
    assert r["nodes"]["obj.t.order"]["identity"] == ["单号"]
    assert ["obj.t.order", "组合", "rel.t.order_items", "甲单含乙项", "obj.t.item"] in r["edges"]


def test_assemble_boundary_lists_capabilities_and_what_this_release_runs(sem):
    r = sem.assemble(["cap.t.one"], "M8", version="v1")
    assert r["nodes"]["cap.t.one"]["boundary"] == "不管乙项的价格"
    assert r["released"] == ["act.t.close"]


def test_assemble_keeps_required_definitions_beyond_the_budget_and_lists_the_rest_to_continue(sem):
    r = sem.assemble(["term.t.one"], "M1", version="v1", budget=2)
    assert {"term.t.one", "obj.t.order", "obj.t.order/amount", "fact.t.big"} <= set(r["nodes"])
    assert "obj.t.item" in r["more"] and "obj.t.item" not in r["nodes"]


def test_a_decision_scene_brings_its_recognition_rule_plans_and_the_activity_a_plan_runs(sem):
    r = sem.assemble(["scn.t.one"], "M5", version="v1")
    assert {"rule.t.spot", "plan.t.close", "act.t.close", "obj.t.order/amount"} <= set(r["nodes"])
    assert ["plan.t.close", "办理", "handles", "办理时执行它的方案", "act.t.close"] in r["edges"]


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
    assert sem.dangling == [["act.t.reopen", "confirmed_by", "role.t.gone"]]


def test_every_edge_is_a_relation_of_the_metamodel(sem):
    names = {r["key"]: r["name"] for r in semantic_index.relations()}
    for _src, kind, field, _inv, _dst in sem.edges:
        assert kind == (names[field] if field in names else kind) and kind in names.values()


def test_an_object_contains_its_attributes_and_an_activity_writes_them():
    index = semantic_index.build({e["id"]: e for e in [
        {"id": "ctx.t", "name": "范围"},
        {"id": "obj.t.box", "name": "盒子", "identity": ["颜色"], "attributes": [{"key": "color", "name": "颜色"}]},
        {"id": "act.t.paint", "name": "刷漆", "acts_on": "obj.t.box", "post": {"effect": "换了颜色", "writes": ["盒子.颜色"]}},
        {"id": "scn.t.which", "name": "用哪种漆", "about": "obj.t.box", "plans": [{"id": "plan.t.a", "name": "甲", "chosen_by": "role.t.painter"}]},
        {"id": "role.t.painter", "name": "漆工"}]})
    got = {(a, kind, b) for a, kind, _f, _i, b in index["edges"]}
    assert {("obj.t.box", "包含", "obj.t.box/color"), ("obj.t.box", "由…标识", "obj.t.box/color"), ("act.t.paint", "写入", "obj.t.box/color"),
            ("act.t.paint", "作用于", "obj.t.box"), ("scn.t.which", "候选", "plan.t.a"), ("plan.t.a", "由…选定", "role.t.painter"),
            ("ctx.t", "包含", "obj.t.box")} <= got
