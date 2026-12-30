"""受限表达式：解析、概念引用校验、按情景求值（白皮书 5.6、附录 E 的 W4；Q-107）。

确定性计算，不调用大模型。写法见 model/README.md“受限表达式”。

条件
  原子      [引用, 比较符, 值] 或 [引用, 已录入|未录入]
  组合      {all: [条件...]}、{any: [条件...]}、{not: 条件}
  量词      {exists: 集合引用, where: 条件}、{every: 集合引用, then: 条件}
            集合引用是“对象.关联对象”，在 where/then 中用“关联对象.属性”引用每一项
  值        字面量、列表、{ref: 引用}、{max: [集合引用, 关联对象.属性]}、{member: 对象.属性}（指名某个要求项这类成员本身；例题中即名称，投影中换成成员编号）
口径（业务事实）
  {cases: [{when: 条件, value: 值}...], else: 值}
计算规则
  {among: 对象, include: 条件, order: [{key: 引用, rank: [值...]} | {key: 引用}], undefined_when: 条件}
引用
  对象.属性、对象.状态、对象.业务事实、对象.关系名称、对象.标识部分、参数.名称（规则的 params、活动的 needs）、
  事件.名称（触发策略的事件携带的数据）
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
    if isinstance(v, dict) and "member" in v:
        return [(v["member"], scope)]
    if isinstance(v, list):
        return [r for x in v for r in refs_value(x, scope)]
    return []


# ---------- 重复 ----------

def repeated(exprs: dict[str, list]) -> list[list[str]]:
    """元素编号 -> 它的条件和口径；返回写法完全相同的组合条件（不含单个比较）出现在哪些元素中，每组编号升序。
    同一组元素的外层条件已重复时，不再列其中的内层条件。只比较写法，写成相反条件的查不出来。"""
    import json
    where: dict[str, set[str]] = {}
    inside: dict[str, set[str]] = {}  # 条件 -> 包含它的外层条件

    def walk(c, owner, outer):
        if isinstance(c, dict):
            if {"all", "any", "exists", "every"} & set(c) and set(c) != {"exists"}:
                key = json.dumps(c, ensure_ascii=False, sort_keys=True)
                where.setdefault(key, set()).add(owner)
                inside.setdefault(key, set()).update(outer)
                outer = (*outer, key)
            for x in c.values():
                walk(x, owner, outer)
        elif isinstance(c, list):
            for x in c:
                walk(x, owner, outer)

    for owner, items in exprs.items():
        for c in items:
            walk(c, owner, ())
    return sorted(sorted(ids) for key, ids in where.items()
                  if len(ids) > 1 and not any(where[o] == ids for o in inside[key]))


def ambiguous(exprs: dict[str, list], relations: list[tuple[str, str, str]]) -> list[str]:
    """元素编号 -> 它的条件；relations：(起点对象, 关系名称, 终点对象)。两个对象之间有几条关系，条件却只写对方名称的，返回说明。"""
    between: dict[frozenset, list[str]] = {}
    for a, name, b in relations:
        between.setdefault(frozenset((a, b)), []).append(name)
    out = []
    for owner, items in exprs.items():
        for ref in dict.fromkeys(r for c in items for r, _ in refs(c)):
            head, _, tail = ref.partition(".")
            names = between.get(frozenset((head, tail)), []) if tail else []
            if len(names) > 1 and tail not in names:
                out.append(f"{owner} 的“{ref}”：两个对象之间有{'、'.join(names)}几条关系，写明是哪一条")
    return out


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
    if isinstance(v, dict) and "member" in v:
        return v["member"].partition(".")[2]
    if isinstance(v, list):
        return [_val(x, sit, local) for x in v]
    return v


def _items(v) -> list:
    """量词的集合：多值关系给出列表；单值引用给出一个实例（或 None），当作零或一个元素的集合。"""
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _same_kind(a, b):
    """日期与 ISO 日期文本比较时（如系统参数“今天”），把文本转成日期。"""
    import datetime as _dt
    for x, y, swap in ((a, b, False), (b, a, True)):
        if isinstance(x, _dt.date) and not isinstance(x, _dt.datetime) and isinstance(y, str):
            try:
                y = _dt.date.fromisoformat(y)
            except ValueError:
                return a, b
            return (y, x) if swap else (x, y)
    return a, b


def compare(a, op, b, ref=""):
    """原子比较。a 为 None（未录入）时，除“未录入”外都不成立。"""
    if op == "已录入":
        return a not in (None, "", [])
    if op == "未录入":
        return a in (None, "", [])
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
    a, b = _same_kind(a, b)
    try:
        return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]
    except TypeError as e:
        raise ExprError(f"无法比较 {ref}={a!r} 与 {b!r}") from e


def holds(c, sit: Situation, local: list[dict] | None = None) -> bool:
    local = local or []
    if isinstance(c, list):
        a = sit.get(c[0], local)
        b = _val(c[2], sit, local) if len(c) == 3 else None
        return compare(a, c[1], b, c[0])
    if "all" in c:
        return all(holds(x, sit, local) for x in c["all"])
    if "any" in c:
        return any(holds(x, sit, local) for x in c["any"])
    if "not" in c:
        return not holds(c["not"], sit, local)
    if "exists" in c:
        return any(holds(c.get("where") or {"all": []}, sit, local + [it]) for it in _items(sit.get(c["exists"], local)))
    if "every" in c:
        return all(holds(c["then"], sit, local + [it]) for it in _items(sit.get(c["every"], local)))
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


# ---------- 三值求值（供控制层和语义服务判定假设情景，Q-109） ----------
# 情景中没有给出、也无法按口径算出的概念记为“缺少”，结果为 None，由调用方报告需要补充的信息。
# 给出且值为 null 的才是“未录入”。

class Missing(Exception):
    pass


class Situation3(Situation):
    def __init__(self, given: dict, facts: dict[str, dict]):
        super().__init__(given, facts)
        self.missing: set[str] = set()

    def get3(self, ref: str, local: list[dict]):
        for item in reversed(local):
            if ref in item:
                return item[ref]
        if ref in self.given:
            return self.given[ref]
        f = self.facts.get(ref)
        if f is not None and f.get("expr") is not None:
            outer, self.missing = self.missing, set()
            v = value_of3(f["expr"], self, local)
            self.missing = outer
            if v is not None:
                return v
        # 业务事实算不出时报告事实本身：调用方可以直接给出它，或按它的口径补充数据
        self.missing.add(ref)
        raise Missing(ref)


def _val3(v, sit: Situation3, local):
    if isinstance(v, dict) and "ref" in v:
        return sit.get3(v["ref"], local)
    if isinstance(v, dict) and "max" in v:
        coll, attr = v["max"]
        vals = [sit.get3(attr, local + [it]) for it in sit.get3(coll, local) or []]
        vals = [x for x in vals if x is not None]
        return max(vals) if vals else None
    if isinstance(v, dict) and "member" in v:
        return v["member"].partition(".")[2]
    if isinstance(v, list):
        return [_val3(x, sit, local) for x in v]
    return v


def _children(sit: Situation3, thunks, decisive):
    """逐个求子条件，各自收集缺少的概念；结果由 decisive（False 或 True）决定时丢弃缺少，
    结果为 None 时只保留导致 None 的子条件所缺的概念。"""
    outer, vals, miss = sit.missing, [], []
    for t in thunks:
        sit.missing = set()
        vals.append(t())
        miss.append(sit.missing)
    sit.missing = outer
    if decisive in vals:
        return decisive
    if None in vals:
        for v, m in zip(vals, miss):
            if v is None:
                sit.missing |= m
        return None
    return not decisive


def _k_all(sit, thunks):
    return _children(sit, thunks, False)


def _k_any(sit, thunks):
    return _children(sit, thunks, True)


def holds3(c, sit: Situation3, local: list[dict] | None = None):
    """Kleene 三值：True / False / None（信息不足）。"""
    local = local or []
    try:
        if isinstance(c, list):
            a = sit.get3(c[0], local)
            b = _val3(c[2], sit, local) if len(c) == 3 else None
            return compare(a, c[1], b, c[0])
        if "all" in c:
            return _k_all(sit, [lambda x=x: holds3(x, sit, local) for x in c["all"]])
        if "any" in c:
            return _k_any(sit, [lambda x=x: holds3(x, sit, local) for x in c["any"]])
        if "not" in c:
            v = holds3(c["not"], sit, local)
            return None if v is None else not v
        if "exists" in c:
            items = _items(sit.get3(c["exists"], local))
            return _k_any(sit, [lambda it=it: holds3(c.get("where") or {"all": []}, sit, local + [it]) for it in items])
        if "every" in c:
            items = _items(sit.get3(c["every"], local))
            return _k_all(sit, [lambda it=it: holds3(c["then"], sit, local + [it]) for it in items])
    except Missing:
        return None
    raise ExprError(f"无法识别的条件：{c!r}")


def value_of3(e, sit: Situation3, local=None):
    """按顺序取第一个成立的情况；遇到无法判断的情况时返回 None，不越过它取后面的值。"""
    for case in e["cases"]:
        v = holds3(case["when"], sit, local)
        if v is None:
            return None
        if v:
            return case["value"]
    return e["else"]


# ---------- 说明 ----------

def text(e) -> str:
    """把条件写成一句话，给人和大模型看。"""
    if isinstance(e, list):
        return f"{e[0]} {e[1]}" if len(e) == 2 else f"{e[0]} {e[1]} {_text(e[2])}"
    for key, word in (("all", "，且 "), ("any", " 或 ")):
        if key in e:
            return word.join(f"（{text(x)}）" if isinstance(x, dict) and ("any" in x or "all" in x) else text(x) for x in e[key])
    if "not" in e:
        return f"不满足（{text(e['not'])}）"
    if "exists" in e:
        return f"有 {e['exists']}" + (f" 满足（{text(e['where'])}）" if e.get("where") else "")
    return f"每个 {e['every']} 都满足（{text(e['then'])}）"


def _text(v) -> str:
    if isinstance(v, dict):
        return v.get("ref") or v.get("member") or f"最大的 {v['max'][1]}"
    return "、".join(map(_text, v)) if isinstance(v, list) else str(v)


def unmet(c, sit: Situation3, local: list[dict] | None = None) -> list[str]:
    """条件为什么不成立：写到最底层，不写由它们得出的结论。没有列出的部分都已成立；缺少数据、不能判断的也列出并注明。
    只在 holds3 为 False 时用。"""
    local = local or []
    if isinstance(c, dict) and "all" in c:
        out = []
        for x in c["all"]:
            v = holds3(x, sit, local)
            out += unmet(x, sit, local) if v is False else [f"{text(x)}（缺少数据，不能判断）"] if v is None else []
        return list(dict.fromkeys(out))
    if isinstance(c, dict) and "exists" in c:
        items = _items(sit.get3(c["exists"], local))
        if not items:
            return [f"有 {c['exists']}"]
        if len(items) == 1:  # 有几个时，不能确定该由哪一个满足，写整个条件
            return unmet(c["where"], sit, [*local, items[0]])
    if isinstance(c, dict) and "every" in c:
        items = _items(sit.get3(c["every"], local))
        bad = sum(holds3(c["then"], sit, [*local, it]) is False for it in items)
        return [f"{text(c)}：{len(items)} 个中有 {bad} 个不满足"]
    f = sit.facts.get(c[0]) if isinstance(c, list) and len(c) == 3 and c[1] == "=" else None
    if f and f.get("expr"):  # 要求业务事实取某值：看它的口径中取这个值的条件
        cases = [x for x in f["expr"]["cases"] if x["value"] == c[2]]
        if len(cases) == 1 and holds3(cases[0]["when"], sit, local) is False:
            return unmet(cases[0]["when"], sit, local)
    return [text(c)]
