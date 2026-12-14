"""受限表达式：解析、概念引用校验、按情景求值（白皮书 5.6、附录 E 的 W4；Q-107）。

确定性计算，不调用大模型。写法见 model/README.md“受限表达式”。

条件
  原子      [引用, 比较符, 值] 或 [引用, 已录入|未录入]
  组合      {all: [条件...]}、{any: [条件...]}、{not: 条件}
  量词      {exists: 集合引用, where: 条件}、{every: 集合引用, then: 条件}
            集合引用是“对象.关联对象”，在 where/then 中用“关联对象.属性”引用每一项
  值        字面量、列表、{ref: 引用}、{max: [集合引用, 关联对象.属性]}
口径（业务事实）
  {cases: [{when: 条件, value: 值}...], else: 值}
计算规则
  {among: 对象, include: 条件, order: [{key: 引用, rank: [值...]} | {key: 引用}], undefined_when: 条件}
引用
  对象.属性、对象.状态、对象.业务事实、对象.标识部分、参数.名称（在元素的 params 中声明）
"""
from __future__ import annotations

CMP = {"=", "!=", ">", ">=", "<", "<=", "in", "not in", "含任一"}
UNARY = {"已录入", "未录入"}


class ExprError(Exception):
    pass


# ---------- 遍历：取出全部引用 ----------

def refs(x, scope: tuple = ()) -> list[tuple[str, tuple]]:
    """返回 (引用, 当前量词作用域中的集合引用) 列表，供概念校验。"""
    out: list[tuple[str, tuple]] = []
    if isinstance(x, list):
        if x and isinstance(x[0], str) and len(x) in (2, 3) and (len(x) == 2 and x[1] in UNARY or len(x) == 3 and x[1] in CMP):
            out.append((x[0], scope))
            if len(x) == 3:
                out += refs_value(x[2], scope)
            return out
        for y in x:
            out += refs(y, scope)
        return out
    if isinstance(x, dict):
        if "all" in x or "any" in x:
            return refs(x.get("all") or x.get("any"), scope)
        if "not" in x:
            return refs(x["not"], scope)
        if "exists" in x or "every" in x:
            coll = x.get("exists") or x.get("every")
            out.append((coll, scope))
            body = x.get("where") if "exists" in x else x.get("then")
            return out + (refs(body, scope + (coll,)) if body is not None else [])
        if "cases" in x:
            for c in x["cases"]:
                out += refs(c["when"], scope)
            return out
        if "among" in x:
            for k in ("include", "undefined_when"):
                if k in x:
                    out += refs(x[k], scope)
            for o in x.get("order", []):
                out.append((o["key"], scope))
            return out
    raise ExprError(f"无法识别的表达式：{x!r}")


def refs_value(v, scope) -> list:
    if isinstance(v, dict) and "ref" in v:
        return [(v["ref"], scope)]
    if isinstance(v, dict) and "max" in v:
        coll, attr = v["max"]
        return [(coll, scope), (attr, scope + (coll,))]
    return []


# ---------- 求值 ----------

class Situation:
    """情景：引用到值的映射。集合引用（对象.关联对象）对应一个列表，每项也是引用到值的映射。
    业务事实未给出时，按口径从情景计算。"""

    def __init__(self, given: dict, facts: dict[str, dict]):
        self.given = given
        self.facts = facts  # “对象.事实名” -> 事实元素（含 expr）

    def get(self, ref: str, local: list[dict]):
        for item in reversed(local):
            if ref in item:
                return item[ref]
        if ref in self.given:
            return self.given[ref]
        f = self.facts.get(ref)
        if f is not None and f.get("expr") is not None:
            return value_of(f["expr"], self, local)
        return None


def _val(v, sit: Situation, local):
    if isinstance(v, dict) and "ref" in v:
        return sit.get(v["ref"], local)
    if isinstance(v, dict) and "max" in v:
        coll, attr = v["max"]
        vals = [sit.get(attr, local + [it]) for it in sit.get(coll, local) or []]
        vals = [x for x in vals if x is not None]
        return max(vals) if vals else None
    return v


def holds(c, sit: Situation, local: list[dict] | None = None) -> bool:
    local = local or []
    if isinstance(c, list):
        ref, op = c[0], c[1]
        a = sit.get(ref, local)
        if op == "已录入":
            return a not in (None, "", [])
        if op == "未录入":
            return a in (None, "", [])
        b = _val(c[2], sit, local)
        if a is None or b is None:
            return False
        if op == "=":
            return a == b
        if op == "!=":
            return a != b
        if op == "in":
            return a in b
        if op == "not in":
            return a not in b
        if op == "含任一":
            return bool(set(a if isinstance(a, list) else [a]) & set(b))
        try:
            return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]
        except TypeError as e:
            raise ExprError(f"无法比较 {ref}={a!r} 与 {b!r}") from e
    if "all" in c:
        return all(holds(x, sit, local) for x in c["all"])
    if "any" in c:
        return any(holds(x, sit, local) for x in c["any"])
    if "not" in c:
        return not holds(c["not"], sit, local)
    if "exists" in c:
        return any(holds(c.get("where") or {"all": []}, sit, local + [it]) for it in sit.get(c["exists"], local) or [])
    if "every" in c:
        return all(holds(c["then"], sit, local + [it]) for it in sit.get(c["every"], local) or [])
    raise ExprError(f"无法识别的条件：{c!r}")


def value_of(e, sit: Situation, local=None):
    for case in e["cases"]:
        if holds(case["when"], sit, local):
            return case["value"]
    return e["else"]


def order_of(e, items: list[dict], sit: Situation) -> list | str:
    """计算规则：返回排序后的 id 列表；命中 undefined_when 时返回“未定义”。"""
    inc = [it for it in items if holds(e.get("include") or {"all": []}, sit, [it])]
    if "undefined_when" in e and any(holds(e["undefined_when"], sit, [it]) for it in inc):
        return "未定义"

    def key(it):
        k = []
        for o in e["order"]:
            v = sit.get(o["key"], [it])
            k.append(o["rank"].index(v) if "rank" in o and v in o["rank"] else (len(o.get("rank", [])) if "rank" in o else v))
        return tuple(k)

    keys = [key(it) for it in inc]
    if len(set(keys)) < len(keys):
        return "未定义"
    return [it["id"] for it in sorted(inc, key=key)]
