"""检索评测的指标（模块设计 semantic.md 5.4）：用手算过的例子核对。"""
import pytest

from evals.retrieval.metrics import holm, mcnemar, measure, randomized

MAIN, RELATED = {"甲"}, {"乙", "丙"}


@pytest.mark.parametrize("got, k, hit, mrr, noise, recall", [
    (["一", "甲", "二", "乙", "三"], 5, 1, 1 / 2, 3, 2 / 3),
    (["乙", "一", "二", "三", "甲"], 5, 1, 1 / 5, 3, 2 / 3),  # 第一个相关的不是正是要找的，名次按正是要找的算
    (["乙", "一", "二", "三", "甲"], 4, 0, 0, 3, 1 / 3),
    (["甲", "乙"], 8, 1, 1, 0, 2 / 3),  # 返回的不足 k 个
    ([], 8, 0, 0, 0, 0),
])
def test_the_measures_of_one_query(got, k, hit, mrr, noise, recall):
    assert measure(got, MAIN, RELATED, k) == pytest.approx({"hit": hit, "mrr": mrr, "noise": noise, "recall": recall})


def test_only_the_queries_with_different_outcomes_count():
    assert mcnemar([1] * 50 + [1] * 6 + [0], [1] * 50 + [0] * 6 + [1]) == (6, 1, pytest.approx(2 * (1 + 7) / 2 ** 7))
    assert mcnemar([1, 0], [1, 0]) == (0, 0, 1)


def test_p_values_are_corrected_together():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_averages_are_compared_by_swapping_each_pair():
    assert randomized([1, 1, 1, 1], [0, 0, 0, 0]) == pytest.approx(2 / 16, abs=0.01)  # 只有全部同号的两种交换不小于实际的差
    assert randomized([1, 0], [1, 0]) == 1
