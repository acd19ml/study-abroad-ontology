"""受限表达式求值（model/expr.py）：规则求值与运行时同用。这里只放平台的取值约定，业务口径由关键例子保证（ADR 0004）。"""
from datetime import date

from model import expr as X

ROUND = {"批次.截止日期": date(2026, 12, 21)}
WHEN = {"exists": "申请.目标批次", "where": ["批次.截止日期", ">=", {"ref": "参数.今天"}]}


def test_exists_over_a_single_valued_reference_tests_the_referenced_instance():
    given = {"申请.目标批次": ROUND, "参数.今天": date(2026, 12, 21)}
    assert X.holds(WHEN, X.Situation(given, {})) is True
    assert X.holds3(WHEN, X.Situation3(given, {})) is True
    assert X.holds3({"exists": "申请.目标批次"}, X.Situation3({"申请.目标批次": None}, {})) is False


def test_a_date_compares_with_an_iso_date_text():
    """系统参数“今天”以 ISO 日期文本给出，与日期列比较（截止当天算开放中）。"""
    given = {"申请.目标批次": ROUND, "参数.今天": "2026-12-21"}
    assert X.holds3(WHEN, X.Situation3(given, {})) is True
    assert X.compare(date(2026, 12, 20), ">=", "2026-12-21") is False


def test_repeated_finds_the_same_condition_in_different_elements():
    both = {"all": [["甲.一", "=", "是"], ["甲.二", "已录入"]]}
    found = X.repeated({
        "a": [{"cases": [{"when": {"any": [both, ["甲.三", "=", "是"]]}, "value": "是"}], "else": "否"}],
        "b": [both, both],
        "c": [["甲.一", "=", "是"]],
    })
    assert found == [["a", "b"]]


def test_repeated_reports_only_the_outermost_condition():
    inner = {"every": "甲.项", "then": ["项.日期", "已录入"]}
    outer = {"all": [{"exists": "甲.项"}, inner]}
    assert X.repeated({"a": [outer], "b": [{"any": [outer, ["甲.三", "=", "是"]]}]}) == [["a", "b"]]


def test_repeated_ignores_a_single_comparison():
    assert X.repeated({"a": [["甲.一", "=", "是"]], "b": [["甲.一", "=", "是"]]}) == []
