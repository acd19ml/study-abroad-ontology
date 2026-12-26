"""判断一个业务活动能否执行、按排序规则排序（rules.md 第 4 节）。B 类。

真实对象和假设的情况用同一套条件，只是情景的来源不同：前者读数据库，后者只有给出的条件。
真实对象另说明哪些规则要到提交时才能检查、哪些只能由人判断（agent-tools.md 第 5.4 节）。
"""
from __future__ import annotations

from typing import Callable

from model import expr as X
from server import rules
from server.projection import Projection

ALLOW, FLAG, NEED, ESCALATE, DENY = "允许", "提示", "需要补充信息", "转人工", "拒绝"
_RESULT = {"deny": DENY, "escalate": ESCALATE, "flag": FLAG}
STATE = "status"  # 状态所在的列（数据表约定）
_RANK = [ALLOW, FLAG, NEED, ESCALATE, DENY]


def supposed(p: Projection, given: dict, inputs: dict | None = None) -> X.Situation3:
    """假设的情景：只有给出的条件，没有给的按缺少处理，不读数据库。"""
    facts = {ref: {"expr": f.expr} for ref, f in p.facts().items() if f.expr is not None}
    return X.Situation3({**given, **{rules.PARAM + k: v for k, v in (inputs or {}).items()}}, facts)


def real(p: Projection, target, conn, inputs: dict | None = None, scope=None) -> X.Situation3:
    return rules._situation(p, target, inputs or {}, conn, scope=scope)


def judge(p: Projection, activity_id: str, situation: Callable[[], X.Situation3]) -> dict:
    """{判定, 不满足的条件, 命中的规则, 需要补充}。situation：每个条件各用一份情景，缺少的信息分开记。"""
    a = p.activity(activity_id)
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
    own, subject, _ = _rules(p, a)
    unknown = altered(p, a)
    broken = [c for c in own if c.get("scope") != "item" and check(c["check"])[0]]
    for c in broken + [c for c in subject if X.holds3(c["check"], _Unwritten(situation(), unknown))]:
        result = _RESULT[c["result"]]
        hits.append({**_named(p, c), "结果": result})
        verdict = max(verdict, result, key=_RANK.index)
    if missing and verdict in (ALLOW, FLAG):
        verdict = NEED
    return {"判定": verdict, "不满足的条件": unmet, "命中的规则": hits, "需要补充": sorted(missing) if verdict == NEED else []}


def available(p: Projection, activity_id: str, situation: Callable[[], X.Situation3]) -> dict:
    """真实对象上的活动：按当前数据判断，要看提交时填写的信息的规则另列。"""
    a = p.activity(activity_id)
    unknown, needs = altered(p, a), _needs(p, activity_id)
    verdict, unmet, hits, missing, later = ALLOW, [], [], set(), []

    def at_submit(rule: dict, expr, refs) -> None:
        later.append({**rule, "检查": rule.get("检查") or X.text(expr), "要看": [r.removeprefix(rules.PARAM) for r in sorted(refs)]})
    if a.pre is not None:
        s = situation()
        ok = X.holds3(a.pre, s)
        if ok is False:
            verdict, unmet = DENY, X.unmet(a.pre, s)
        elif ok is None:
            asked = {r for r in s.missing if r.startswith(rules.PARAM)}
            missing |= s.missing - asked
            if asked:
                at_submit({"名称": "前置条件"}, a.pre, asked)
    own, subject, others = _rules(p, a)
    for c in own + subject:
        said = _named(p, c, "检查")
        if c.get("scope") == "item":  # 要看写入的是哪一项
            at_submit(said, c["check"], [rules.PARAM + c["param"]])
            continue
        s = _Unwritten(situation(), unknown)
        v = X.holds3(c["check"], s)
        if v:
            result = _RESULT[c["result"]]
            hits.append({**_named(p, c), "结果": result})
            verdict = max(verdict, result, key=_RANK.index)
        elif v is None:
            asked = {r for r in s.missing if r in unknown or r in needs or c in own and r.startswith(rules.PARAM)}
            if c in own:
                missing |= s.missing - asked
            if asked:
                at_submit(said, c["check"], asked)
    for c in others:  # 新建或另外写入的对象，现在还没有
        if asked := {r for r, _ in X.refs(c["check"])} & (unknown | needs):
            at_submit(_named(p, c, "检查"), c["check"], asked)
    if missing and verdict in (ALLOW, FLAG):
        verdict = NEED
    return {"判定": verdict, "不满足的条件": unmet, "命中的规则": hits, "需要补充": sorted(missing) if verdict == NEED else [],
            "提交时检查": later, "由人判断": by_people(p, activity_id)}


class _Unwritten(X.Situation3):
    """活动会改写的属性当作未知：现在的值不代表提交之后的值。"""

    def __init__(self, base: X.Situation3, unknown: set[str]):
        super().__init__(base.given, base.facts)
        self.unknown = unknown

    def get3(self, ref: str, local: list[dict]):
        if ref in self.unknown and not any(ref in item for item in local):
            self.missing.add(ref)
            raise X.Missing(ref)
        return super().get3(ref, local)


def altered(p: Projection, a) -> set[str]:
    """活动会改写的“对象.成员”：写入和固定写入的列、保存的事实、状态。"""
    out: set[str] = set()
    cols = {t: {*a.writes.get(t, []), *a.fixed.get(t, {})} for t in (*a.writes, *a.fixed)}
    for o in p.objects().values():
        mine = cols.get(o.table, set()) | ({STATE} if any(t["by"] == a.id for t in o.transitions) else set())
        out |= {f"{o.name}.{n}" for n, m in o.members.items() if (m.list["table"] in cols if m.list else m.column in mine)}
        out |= {f"{o.name}.{n}" for n, r in o.relations.items() if not r.many and not r.inverse and r.column in mine}
    return out | {ref for ref, f in p.facts().items() if f.retained and f.retained["table"] in cols}


def _needs(p: Projection, activity_id: str) -> set[str]:
    """活动的所需信息：“参数.名称”；对应对象属性的，另写成“对象.属性”。"""
    out: set[str] = set()
    for x in _fields(p, activity_id).get("needs") or []:
        ref = x.get("attribute")
        out |= {rules.PARAM + (x.get("name") or ref.partition(".")[2])} | ({ref} if ref else set())
    return out


def _fields(p: Projection, element_id: str) -> dict:
    return p.semantic_index()["nodes"].get(element_id, {}).get("fields", {})


def _named(p: Projection, c: dict, text: str | None = None) -> dict:
    """规则的编号和名称；text：另加模型中写的条件。"""
    said = _fields(p, c["id"]).get("condition")
    return {"编号": c["id"], "名称": p.labels()["elements"].get(c["id"], {}).get("name", c["id"]), **({text: said} if text and said else {})}


def _rules(p: Projection, a) -> tuple[list[dict], list[dict], list[dict]]:
    """与活动有关、有表达式的约束：作用于活动的；作用于它所改的这个对象的；作用于它新建或另外写入的对象的。"""
    own, subject, others = [], [], []
    for c in p.constraints():
        to = c.get("applies_to")
        if c.get("check") is None:
            continue
        if to == a.id:
            own.append(c)
        elif to == a.object and a.targeted:
            subject.append(c)
        elif p.has_object(to) and (to == a.object or p.object(to).table in {*a.writes, *a.creates, *a.fixed}):
            others.append(c)
    return own, subject, others


def by_people(p: Projection, activity_id: str) -> list[dict]:
    """只有文字、也没有写明由哪个活动检查的规则：系统不判断，由办理的人判断。"""
    out = []
    for i, n in p.semantic_index()["nodes"].items():
        f, to = n["fields"], n["fields"].get("applies_to")
        if f.get("result") in _RESULT and f.get("check") is None and not f.get("enforced_by") and activity_id in (to if isinstance(to, list) else [to]):
            out.append({"编号": i, "名称": n["name"], "条件": f.get("condition")})
    return out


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
