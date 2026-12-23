"""判断一个业务活动能否执行、按排序规则排序（rules.md 第 4 节）。B 类。

真实对象和假设的情况用同一份判断，只是情景的来源不同：前者读数据库，后者只有给出的条件。
"""
from __future__ import annotations

from typing import Callable

from model import expr as X
from server import rules
from server.projection import Projection

ALLOW, FLAG, NEED, ESCALATE, DENY = "允许", "提示", "需要补充信息", "转人工", "拒绝"
_RESULT = {"deny": DENY, "escalate": ESCALATE, "flag": FLAG}
_RANK = [ALLOW, FLAG, NEED, ESCALATE, DENY]


def supposed(p: Projection, given: dict, inputs: dict | None = None) -> X.Situation3:
    """假设的情景：只有给出的条件，没有给的按缺少处理，不读数据库。"""
    facts = {ref: {"expr": f.expr} for ref, f in p.facts().items() if f.expr is not None}
    return X.Situation3({**given, **{rules.PARAM + k: v for k, v in (inputs or {}).items()}}, facts)


def real(p: Projection, target, conn, inputs: dict | None = None, scope=None) -> X.Situation3:
    return rules._situation(p, target, inputs or {}, conn, scope=scope)


def judge(p: Projection, activity_id: str, situation: Callable[[], X.Situation3]) -> dict:
    """{判定, 不满足的条件, 命中的规则, 需要补充}。situation：每个条件各用一份情景，缺少的信息分开记。"""
    a, names = p.activity(activity_id), p.labels()["elements"]
    verdict, unmet, hits, missing = ALLOW, [], [], set()

    def check(expr):
        s = situation()
        v = X.holds3(expr, s)
        if v is None:
            missing.update(s.missing)
        return v, s
    if a.pre is not None:
        ok, s = check(a.pre)
        if ok is False:
            verdict, unmet = DENY, X.unmet(a.pre, s)
    for c in p.constraints():
        if c.get("applies_to") != activity_id or c.get("scope") == "item" or c.get("check") is None:
            continue
        if check(c["check"])[0]:
            result = _RESULT[c["result"]]
            hits.append({"编号": c["id"], "名称": names.get(c["id"], {}).get("name", c["id"]), "结果": result})
            verdict = max(verdict, result, key=_RANK.index)
    if missing and verdict in (ALLOW, FLAG):
        verdict = NEED
    return {"判定": verdict, "不满足的条件": unmet, "命中的规则": hits, "需要补充": sorted(missing) if verdict == NEED else []}


class CannotRank(Exception):
    """排不出先后，消息说明原因。"""


def rank(check: dict, records: list[dict]) -> list:
    """按排序规则排列，记录带 id，其余键为“对象.成员”。返回参与排序的 id；排不出先后时说明原因。"""
    for r in records:
        for ref, _ in X.refs(check):
            if ref not in r:
                raise CannotRank(f"{r['id']} 缺少 {ref}")
    try:
        out = X.order_of(check, records, X.Situation({}, {}))
    except TypeError:
        raise CannotRank("有的记录没有填写排序用到的取值") from None
    if out == "未定义":
        undefined = check.get("undefined_when")
        why = f"有的记录 {X.text(undefined)}" if undefined and any(X.holds(undefined, X.Situation({}, {}), [r]) for r in records) else "有的记录排序用到的取值相同"
        raise CannotRank(f"{why}，规则没有规定先后")
    return list(out)


def rank_real(p: Projection, name: str, pks: list, conn, scope=None) -> list[str]:
    """按名称为 name 的规则排列真实的对象。"""
    _, check = p.orders()[name]
    refs = sorted({r for r, _ in X.refs(check)})
    return rank(check, [{"id": str(pk), **rules.read(p, refs, (check["among"], pk), conn, scope)} for pk in pks])
