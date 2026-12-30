"""门禁对“无法测试”的元素逐个要交代（工单 13 第 5 段）：写明由哪项测试覆盖，或写明本发布没有；交代过期也拦下。"""
from pathlib import Path

from server.gate import untestable, unwritten
from server.projection import Projection

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
ACT = next(iter(P.activities()))
HERE = "tests/platform/test_untestable.py::test_an_element_nobody_accounts_for_is_blocked"


def _run(listed, results=None, released=()):
    return untestable({ACT: {"status": "untestable", "details": []}} if results is None else results, listed, P, set(released))


def test_an_element_nobody_accounts_for_is_blocked():
    assert len(_run({})) == 1 and ACT in _run({})[0]


def test_a_covering_test_must_exist():
    assert _run({ACT: {"tests": [HERE]}}) == []
    assert _run({ACT: {"tests": [HERE + "_gone"]}}) and _run({ACT: {"tests": ["tests/platform/none.py::test_x"]}})
    assert _run({ACT: {"tests": []}}) and _run({ACT: {}})


def test_not_in_this_release_is_refused_once_the_activity_has_a_handler():
    assert _run({ACT: {"later": "以后做"}}) == []
    assert _run({ACT: {"later": "以后做"}}, released=[ACT])


def test_a_policy_or_a_constraint_on_an_activity_follows_that_activity():
    pol = next(x for x in P.policies())
    listed, results = {pol["id"]: {"later": "以后做"}}, {pol["id"]: {"status": "untestable", "details": []}}
    assert _run(listed, results) == [] and _run(listed, results, released=[pol["then"]])


def test_an_entry_for_an_element_that_is_tested_now_or_unknown_is_blocked():
    assert _run({ACT: {"later": "以后做"}}, {ACT: {"status": "pass", "details": []}})
    assert _run({"act.t.unknown": {"later": "以后做"}}, {})


def test_every_declared_write_no_case_reaches_is_accounted_for_and_no_more():
    results = {ACT: {"status": "pass", "details": [], "unwritten": ["甲.一", "乙"]}}
    assert len(unwritten(results, {})) == 2
    assert unwritten(results, {ACT: [{"writes": ["甲.一"], "tests": [HERE]}, {"writes": ["乙"], "later": "工单以后做"}]}) == []
    [gone] = unwritten(results, {ACT: [{"writes": ["甲.一", "乙", "丙"], "tests": [HERE]}]})
    assert "丙" in gone
    [missing] = unwritten(results, {ACT: [{"writes": ["甲.一", "乙"], "tests": ["tests/none.py::test_none"]}]})
    assert "不存在" in missing
    [bare] = unwritten(results, {ACT: [{"writes": ["甲.一", "乙"]}]})
    assert "没有写" in bare
