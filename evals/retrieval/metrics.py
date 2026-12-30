"""检索评测的指标和检验（语义服务设计 5.4）。"""
from __future__ import annotations

from math import comb

import numpy as np


def measure(got: list[str], main: set[str], related: set[str], k: int) -> dict[str, float]:
    """一个说法的各项指标。got：按名次返回的编号。main：正是要找的。related：有关但不够。"""
    top, wanted = got[:k], main | related
    first = next((r for r, i in enumerate(top, 1) if i in main), None)
    return {"hit": float(first is not None), "mrr": 1 / first if first else 0.0, "noise": sum(i not in wanted for i in top),
            "recall": sum(i in wanted for i in top) / len(wanted)}


def mcnemar(a: list[float], b: list[float]) -> tuple[int, int, float]:
    """逐个说法比较命中与否：只有 a 命中的个数，只有 b 命中的个数，双侧精确检验的 p。"""
    more, less = sum(x > y for x, y in zip(a, b, strict=True)), sum(x < y for x, y in zip(a, b, strict=True))
    n = more + less
    return more, less, min(1.0, 2 * sum(comb(n, i) for i in range(min(more, less) + 1)) / 2 ** n)


def randomized(a: list[float], b: list[float], times: int = 20000) -> float:
    """比较平均数：随机交换每个说法的两个结果，差不小于实际的差的比例。种子固定，重跑结果相同。"""
    diff = np.asarray(a) - np.asarray(b)
    signs = np.random.default_rng(336).choice([-1, 1], size=(times, len(diff)))
    return (int((np.abs(signs @ diff) >= abs(diff.sum()) - 1e-9).sum()) + 1) / (times + 1)


def holm(ps: list[float]) -> list[float]:
    """同时做几次检验时校正 p。"""
    out, last = [0.0] * len(ps), 0.0
    for r, i in enumerate(sorted(range(len(ps)), key=ps.__getitem__)):
        last = out[i] = max(last, min(1.0, ps[i] * (len(ps) - r)))
    return out
