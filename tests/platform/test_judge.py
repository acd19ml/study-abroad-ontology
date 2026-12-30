"""业务活动能否执行、排序（rules.md 第 4 节）：真实对象和假设的情况得到同样形状的结果。"""
import json

import psycopg
import pytest

from model import expr as X
from server.projection import Projection
from server.rules import judge as J

from .test_ask_tools import DATA, P
from .test_rules import SCHEMA, box

ORDER = {"among": "盒子", "include": ["盒子.状态", "=", "打开"], "undefined_when": ["盒子.颜色", "=", "未知"],
         "order": [{"key": "盒子.颜色", "rank": ["蓝", "红"]}, {"key": "盒子.容量"}]}


@pytest.fixture
def conn(empty_db):
    with psycopg.connect(empty_db) as c:
        c.execute(SCHEMA)
        yield c


def supposed(aid, given, **inputs):
    return J.judge(P, aid, lambda: J.supposed(P, given, inputs))


def test_a_real_object_that_fails_says_which_conditions_down_to_the_facts_behind_them(conn):
    box(conn, 1, weights=[3])
    box(conn, 2, color="blue", weights=[30])
    ok, bad = (J.judge(P, "act.t.seal", lambda: J.real(P, ("盒子", k), conn)) for k in (1, 2))
    assert ok == {"判定": "允许", "不满足的条件": [], "命中的规则": [], "需要补充": []}
    assert bad["判定"] == "拒绝" and bad["不满足的条件"] == ["盒子.颜色 = 红", "盒子.超重 = 否"]


# 甲单能交 = 齐了 且 有一份单子全部勾过
READY = {"甲单.能交": {"expr": {"cases": [{"value": "是", "when": {"all": [["甲单.齐了", "=", "是"], {"exists": "甲单.单子", "where": ["单子.勾完", "=", "是"]}]}}], "else": "否"}},
         "单子.勾完": {"expr": {"cases": [{"value": "是", "when": {"every": "单子.行", "then": ["行.日期", "已录入"]}}], "else": "否"}}}


def unmet(given, condition=("甲单.能交", "=", "是")):
    s = X.Situation3(given, READY)
    assert X.holds3(list(condition), s) is False
    return X.unmet(list(condition), X.Situation3(given, READY))


def test_a_condition_that_fails_is_told_by_what_is_missing_underneath_not_by_the_conclusion():
    lines = [{"行.日期": None}, {"行.日期": "2026-01-02"}, {"行.日期": None}]
    assert unmet({"甲单.齐了": "是", "甲单.单子": [{"单子.行": lines}]}) == ["每个 单子.行 都满足（行.日期 已录入）：3 个中有 2 个不满足"]
    assert unmet({"甲单.齐了": "否", "甲单.单子": []}) == ["甲单.齐了 = 是", "有 甲单.单子"]


def test_when_several_objects_could_satisfy_a_condition_the_whole_condition_is_given():
    two = [{"单子.行": [{"行.日期": None}]}, {"单子.行": [{"行.日期": None}]}]
    assert unmet({"甲单.齐了": "是", "甲单.单子": two}) == ["有 甲单.单子 满足（单子.勾完 = 是）"]


def test_a_part_that_cannot_be_judged_is_not_left_out():
    """没有列出的就是已满足，所以缺数据的也要列出来。"""
    assert unmet({"甲单.单子": []}) == ["甲单.齐了 = 是（缺少数据，不能判断）", "有 甲单.单子"]


def test_a_rule_that_is_hit_gives_its_result_and_name():
    assert supposed("act.t.resize", {}, 容量=200)["判定"] == "拒绝"
    odd = supposed("act.t.resize", {}, 容量=7)
    assert odd["判定"] == "提示" and odd["命中的规则"] == [{"编号": "rule.t.odd_note", "名称": "rule.t.odd_note", "结果": "提示"}]


def test_a_supposed_case_lists_what_is_missing_instead_of_guessing():
    given = {"盒子.状态": "打开", "盒子.颜色": "红"}
    r = supposed("act.t.seal", given)
    assert (r["判定"], r["需要补充"]) == ("需要补充信息", ["盒子.超重"])
    assert supposed("act.t.seal", {**given, "盒子.超重": "否"})["判定"] == "允许"
    assert supposed("act.t.seal", {**given, "盒子.物品": [{"物品.重量": 99}], "盒子.容量": 10})["判定"] == "拒绝"


def test_ranking_orders_or_says_why_it_cannot():
    def rec(i, color, capacity):
        return {"id": i, "盒子.状态": "打开", "盒子.颜色": color, "盒子.容量": capacity}
    assert J.rank(ORDER, [rec("a", "红", 1), rec("b", "蓝", 9)]) == ["b", "a"]
    for records, why in (([rec("a", "红", 1), rec("b", "红", 1)], "相同"), ([rec("a", "未知", 1), rec("b", "红", 1)], "未知"),
                         ([rec("a", "红", None), rec("b", "红", 1)], "没有填写"), ([{"id": "a"}], "缺少")):
        with pytest.raises(J.CannotRank, match=why):
            J.rank(ORDER, records)


# ---------- 真实对象：提交时还要检查什么（agent-tools.md 第 5.4 节） ----------

def real(conn, activity, rules=(), nodes=None, pk=1):
    """在假投影上换一个活动和几条规则，对真实的盒子判断。"""
    data = json.loads(json.dumps(DATA))
    data["activities"]["act.t.try"] = {"object": "盒子", "targeted": True, "pre": None, "executor": "human", "writes": {}, **activity}
    data["constraints"] = [{"id": f"rule.t.{k}", "result": "deny", **r} for k, r in enumerate(rules)]
    data["semantic"] = {"nodes": {"act.t.try": {"kind": "业务活动", "name": "试", "fields": {"needs": [{"name": "容量"}]}}, **(nodes or {})}, "edges": []}
    p = Projection(data)
    return J.available(p, "act.t.try", lambda: J.real(p, ("盒子", pk), conn))


def test_what_is_filled_in_on_submitting_is_told_apart_from_data_that_is_missing(conn):
    box(conn, 1)
    r = real(conn, {}, [{"applies_to": "act.t.try", "check": ["参数.容量", ">", 100]}])
    assert (r["判定"], r["需要补充"]) == ("允许", []) and r["提交时检查"] == [{"编号": "rule.t.0", "名称": "rule.t.0", "检查": "参数.容量 > 100", "要看": ["容量"]}]
    pre = real(conn, {"pre": {"all": [["盒子.颜色", "=", "红"], ["参数.容量", ">", 1]]}})
    assert pre["判定"] == "允许" and [x["名称"] for x in pre["提交时检查"]] == ["前置条件"]
    unread = real(conn, {}, [{"applies_to": "act.t.try", "check": {"all": [["参数.容量", ">", 100], ["盒子.已检查", "=", "否"]]}}])
    assert (unread["判定"], unread["需要补充"]) == ("需要补充信息", ["盒子.已检查"]) and unread["提交时检查"][0]["要看"] == ["容量"]


def test_a_rule_on_the_object_counts_as_broken_now_unless_the_activity_changes_what_it_looks_at(conn):
    box(conn, 1, color="blue", capacity=2)
    on_box = {"applies_to": "盒子", "check": {"all": [["盒子.颜色", "=", "蓝"], ["盒子.容量", "<", 3]]}}
    broken = real(conn, {"writes": {"box": ["note"]}}, [on_box])
    assert broken["判定"] == "拒绝" and [x["编号"] for x in broken["命中的规则"]] == ["rule.t.0"] and broken["提交时检查"] == []
    changes = real(conn, {"writes": {"box": ["capacity"]}}, [on_box])
    assert (changes["判定"], changes["命中的规则"]) == ("允许", []) and changes["提交时检查"][0]["要看"] == ["盒子.容量"]
    box(conn, 2, color="red", capacity=2)
    assert real(conn, {"writes": {"box": ["capacity"]}}, [on_box], pk=2)["提交时检查"] == []  # 改了也不会违反


def test_information_the_activity_never_asks_for_is_not_mentioned(conn):
    box(conn, 1)
    r = real(conn, {}, [{"applies_to": "盒子", "check": ["参数.别处填的", ">", 1]}, {"applies_to": "盒子", "check": ["参数.容量", ">", 1]}])
    assert r["判定"] == "允许" and r["需要补充"] == [] and [x["编号"] for x in r["提交时检查"]] == ["rule.t.1"]


def test_rules_on_one_item_and_on_objects_it_creates_wait_for_the_submission(conn):
    box(conn, 1)
    item = {"applies_to": "act.t.try", "scope": "item", "param": "部件", "check": ["盒子.颜色", "=", "红"]}
    label = {"applies_to": "物品", "check": ["物品.名称", "=", "禁运"]}
    r = real(conn, {"writes": {"item": ["label"]}}, [item, label])
    assert r["判定"] == "允许" and [x["要看"] for x in r["提交时检查"]] == [["部件"], ["物品.名称"]]
    assert [x["编号"] for x in real(conn, {"writes": {"item": ["weight"]}}, [item, label])["提交时检查"]] == ["rule.t.0"]


def test_only_written_rules_are_left_to_people_unless_an_activity_checks_them(conn):
    box(conn, 1)

    def rule(**f):
        return {"kind": "规则", "name": "看情况", "fields": {"applies_to": "act.t.try", "condition": "看起来不对", "result": "deny", **f}}
    r = real(conn, {}, nodes={"rule.t.a": rule(), "rule.t.b": rule(enforced_by="act.t.try"), "rule.t.c": rule(result="allow"), "rule.t.d": rule(applies_to="act.t.other")})
    assert r["由人判断"] == [{"编号": "rule.t.a", "名称": "看情况", "条件": "看起来不对"}]


def test_a_supposed_object_that_breaks_a_rule_on_it_is_refused():
    assert supposed("act.t.dump", {"盒子.状态": "封好", "盒子.容量": 2})["命中的规则"][0]["编号"] == "rule.t.small_sealed"
    assert supposed("act.t.dump", {"盒子.状态": "封好"})["判定"] == "允许"  # 没有给出的，不追问
