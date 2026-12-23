"""业务活动能否执行、排序（rules.md 第 4 节）：真实对象和假设的情况得到同样形状的结果。"""
import psycopg
import pytest

from server.rules import judge as J

from .test_ask_tools import P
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
