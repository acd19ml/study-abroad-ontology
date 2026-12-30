"""基于模型的测试执行器（白皮书 9.7；工单 04）。B 类：不含业务内容，用例全部从投影现场展开，不落成代码文件。

做法：
1. 展开：对每个有实现边的业务活动，按前置条件求“满足”“不满足”的情景，按约束求“违反”的情景，
   再加授权、状态转换、后置写入、事件、策略登记的检查。情景用模型概念书写（与 model/cases.yaml 的 given 同形），
   先用 model/expr.py 核对确实满足或不满足，核对不过的不用。
2. 准备数据：按投影把情景写进库（对象 → 表、成员 → 列、关联 → 外键），其余非空列填占位值。
   按最短业务活动序列准备数据留到有真实接口后（工单 06）。
3. 执行：按实现边（operationId = 活动 ID 的名称部分）调用接口。
   由系统执行的活动经任务处理函数执行，扩展点换成按签名生成的假实现（server/mbt/system.py，Q-236）。
4. 报告：按元素 ID 列通过、失败、无法测试，附原因。

不声称检验表达式本身的逻辑（由关键例子保证，ADR 0004）；检验的是取数、接线、状态转换、后置写入和事件。
"""
from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any

import psycopg

from model import expr as X
from server import rules
from server.auth.grants import Grants
from server.projection import Projection

COMMON = {"id", "created_at", "updated_at", "updated_by", "row_version", "model_version"}
PARAM, EVENT = rules.PARAM, rules.EVENT


# ---------- 情景求解：给出满足 / 不满足某条件的情景 ----------

class Unsolvable(Exception):
    pass


TEXT = "样例"  # 没有取值范围的文字的样例


@dataclass
class Domain:
    """引用的取值范围：枚举取名称；数值按列类型。"""
    p: Projection
    numeric: set = field(default_factory=set)  # 数值型的引用
    params: dict = field(default_factory=dict)  # 当前活动接口字段的取值范围：参数名称（title）-> enum

    def values(self, ref):
        if ref.startswith(PARAM):
            return list(self.params.get(ref[len(PARAM):], []))
        head, _, tail = ref.partition(".")
        if self.p.has_object(head):
            m = self.p.object(head).members.get(tail)
            if m and m.values:
                return list(m.values.values())
        f = self.p.facts().get(ref)
        if f and f.values:
            return list(f.values.values())
        return []

    def other(self, ref, v):
        vals = [x for x in self.values(ref) if x != v and not (isinstance(v, list) and x in v)]
        if vals:
            return vals[0]
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v + 1
        if isinstance(v, list):
            return "另一值"
        return f"{v}之外"

    def sample(self, ref):
        vals = self.values(ref)
        if vals:
            return vals[0]
        return 5 if ref in self.numeric else TEXT


def _merge(*parts):
    out = {}
    for part in parts:
        if part is None:
            return None
        for k, v in part.items():
            if k in out and out[k] != v:
                if isinstance(out[k], list) and isinstance(v, list) and out[k] and v:
                    one = (_merge(out[k][0], v[0]) if len(out[k]) == len(v) == 1
                           and isinstance(out[k][0], dict) and isinstance(v[0], dict) else None)
                    out[k] = [one] if one is not None else out[k] + v  # 同一个元素能同时满足两边时合成一个
                    continue
                return None
            out[k] = v
    return out


def _atom(c, want, dom: Domain, facts):
    ref, op = c[0], c[1]
    v: Any = c[2] if len(c) == 3 else None
    if isinstance(v, dict) and "ref" in v:
        r2 = v["ref"]
        if op in ("=", "!=") and not ({ref, r2} & dom.numeric):
            # 相等比较：按两边的取值范围取样例（枚举取名称，否则文本），不默认为数字
            base = dom.sample(ref) if dom.values(ref) else dom.sample(r2)
            same, diff = {r2: base, ref: base}, {r2: base, ref: dom.other(ref, base)}
            return [same if (op == "=") == want else diff]
        base = 5
        sub = {r2: base}
        shifted = {"=": base, "!=": base + 1, ">": base + 1, ">=": base, "<": base - 1, "<=": base}
        flipped = {"=": base + 1, "!=": base, ">": base, ">=": base - 1, "<": base, "<=": base + 1}
        if op not in shifted:
            raise Unsolvable(f"不支持的比较 {op}")
        return [_merge(sub, {ref: (shifted if want else flipped)[op]})]
    if isinstance(v, dict) and "max" in v:
        # 与本集合同一成员的最大值比较（如“是最大的那个”）：集合里有这个元素本身（与它取值相同的一项）；
        # 不成立时另有一项更大的
        coll, attr = v["max"]
        if attr != ref or op not in ("=", ">="):
            raise Unsolvable(f"不支持与集合最大值的这种比较（{ref} {op}）")
        dom.numeric.add(ref)
        return [{ref: 1, coll: [{ref: 1}] if want else [{ref: 1}, {ref: 2}]}]
    f = facts.get(ref)
    if f is not None and f.get("expr") is not None:
        # 业务事实：求能得出所需取值的情景
        if op in ("=", "!="):
            targets = [v] if (op == "=") == want else [x for x in dom.values(ref) if x != v]
        elif op == "in":
            targets = list(v) if want else [x for x in dom.values(ref) if x not in v]
        elif op == "not in":
            targets = [x for x in dom.values(ref) if x not in v] if want else list(v)
        else:
            raise Unsolvable(f"业务事实 {ref} 不支持 {op}")
        out = []
        for t in targets:
            out += _fact(f["expr"], t, dom, facts)
        return out
    if op == "已录入":
        return [{ref: dom.sample(ref) if want else None}]
    if op == "未录入":
        return [{ref: None if want else dom.sample(ref)}]
    if op == "含任一":
        return [{ref: [v[0]] if want else [dom.other(ref, v)]}]
    num = isinstance(v, (int, float)) and not isinstance(v, bool)
    if num:
        dom.numeric.add(ref)
    table = {
        "=": (v, dom.other(ref, v)), "!=": (dom.other(ref, v), v),
        "in": (v[0] if isinstance(v, list) and v else None, dom.other(ref, v)),
        "not in": (dom.other(ref, v), v[0] if isinstance(v, list) and v else None),
    }
    if isinstance(v, (int, float)) and num:
        table.update({">": (v + 1, v), ">=": (v, v - 1), "<": (v - 1, v), "<=": (v, v + 1)})
    if op not in table:
        raise Unsolvable(f"不支持的比较 {op}（{ref}）")
    return [{ref: table[op][0 if want else 1]}]


def _fact(e, value, dom, facts):
    out = []
    cases = e.get("cases", [])
    for i, c in enumerate(cases):
        if c["value"] != value:
            continue
        parts = [solve(c["when"], True, dom, facts)] + [solve(cases[j]["when"], False, dom, facts) for j in range(i)]
        out += [m for m in (_merge(*combo) for combo in itertools.product(*parts)) if m is not None][:2]
    if e.get("else") == value:
        parts = [solve(c["when"], False, dom, facts) for c in cases]
        out += [m for m in (_merge(*combo) for combo in itertools.product(*parts)) if m is not None][:2]
    if not out:
        raise Unsolvable(f"求不出取值 {value}")
    return out


def solve(c, want: bool, dom: Domain, facts) -> list[dict]:
    """返回若干情景（引用 -> 值）。want=False 时，组合条件对每个子条件各给一个反例（用于逐条检验拦截）。"""
    if isinstance(c, list) and c and isinstance(c[0], str):
        return _atom(c, want, dom, facts)
    if isinstance(c, dict) and ("all" in c or "any" in c):
        kids = c["all"] if "all" in c else c["any"]
        conj = ("all" in c) == want  # 需要每个子条件都取 want
        if conj:
            parts = [solve(k, want, dom, facts) for k in kids]
            got = [m for m in (_merge(*combo) for combo in itertools.islice(itertools.product(*parts), 50)) if m is not None]
            if not got:
                # 取值冲突时先给的优先，再用求值器核对每个子条件仍成立（如“等于 7”与“不大于 100”）
                for combo in itertools.islice(itertools.product(*parts), 50):
                    m = {}
                    for part in combo:
                        for k, v in part.items():
                            m.setdefault(k, v)
                    if all(X.holds3(k, X.Situation3(m, facts)) is want for k in kids):
                        return [m]
            return got[:8] if want else got[:1]  # 正例多给几个，供挑选能经接口表达的
        out = []
        for i, k in enumerate(kids):
            others = [solve(o, not want, dom, facts)[:1] for j, o in enumerate(kids) if j != i]
            for alt in solve(k, want, dom, facts):
                m = _merge(alt, *[o[0] for o in others if o]) if all(others) else None
                if m is not None:
                    out.append(m)
        return out
    if isinstance(c, dict) and "not" in c:
        return solve(c["not"], not want, dom, facts)
    if isinstance(c, dict) and ("exists" in c or "every" in c):
        coll = c["exists"] if "exists" in c else c["every"]
        body = c.get("where") if "exists" in c else c.get("then")
        need_item = want if "exists" in c else not want
        if not need_item:
            if "every" in c and body is not None:  # 全称成立：空集合，或一个满足条件的元素（与同一集合上的“存在”合得上）
                prefix = coll.partition(".")[2] + "."
                its = solve(body, True, dom, facts)[:1]
                return [{coll: [{k: v for k, v in it.items() if k.startswith(prefix)}],
                         **{k: v for k, v in it.items() if not k.startswith(prefix)}} for it in its] + [{coll: []}]
            return [{coll: []}]
        items = solve(body, want if "exists" in c else False, dom, facts) if body is not None else [{}]
        prefix = coll.partition(".")[2] + "."
        out = []
        for it in items[:1]:
            inner = {k: v for k, v in it.items() if k.startswith(prefix)}
            outer = {k: v for k, v in it.items() if not k.startswith(prefix)}  # 量词内引用的外层成员
            m = _merge({coll: [inner]}, outer)  # 量词内的条件也可能说到同一集合（如与集合最大值比较）：合并而不覆盖
            if m is not None:
                out.append(m)
        return out
    raise Unsolvable(f"不支持的条件 {c}")


# ---------- 情景核对与补全 ----------

def _facts_for_expr(p: Projection):
    return {ref: {"expr": f.expr} for ref, f in p.facts().items() if f.expr is not None and not f.retained}


def _all_refs(c, facts, seen=None):
    seen = set() if seen is None else seen
    for ref, scope in X.refs(c):
        if scope or ref in seen:
            continue
        seen.add(ref)
        if ref in facts:
            _all_refs(facts[ref]["expr"], facts, seen)
    return seen


def complete(given: dict, conds: list, p: Projection, dom: Domain, notnull) -> dict:
    """把条件读到、情景里没有的引用补齐：非空列给样例值，其余为“未录入”，集合为空。与写库时一致。"""
    facts = _facts_for_expr(p)
    out = dict(given)
    for c in conds:
        for ref in _all_refs(c, facts):
            if ref in out or ref in facts or ref.startswith(PARAM):
                continue
            head, _, tail = ref.partition(".")
            if not p.has_object(head):
                continue
            o = p.object(head)
            if tail in o.relations and o.relations[tail].many:
                out[ref] = []
            elif tail in o.members and notnull(o.table, o.members[tail].column):
                out[ref] = dom.sample(ref)
            else:
                out[ref] = None
    return out


def check(c, given, p) -> bool | None:
    try:
        return X.holds(c, X.Situation(given, _facts_for_expr(p)))
    except (KeyError, X.ExprError, TypeError):
        return None


# ---------- 写库：把情景落成行 ----------

class Schema:
    def __init__(self, conn):
        self.cols, self.fks, self.checks = {}, {}, {}
        self.user: str | None = None  # 执行测试的顾问账号
        self.choices: dict[str, str] = {}  # 列名 -> 接口对同名参数限定的取值中的一个
        for t, c, typ, nullable, default in conn.execute(
                "SELECT table_name, column_name, data_type, is_nullable = 'YES', column_default FROM information_schema.columns"
                " WHERE table_schema = 'public'"):
            self.cols.setdefault(t, {})[c] = (typ, nullable, default)
        for t, c, rt in conn.execute(
                """SELECT cl.relname, a.attname, rc.relname FROM pg_constraint k
                   JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_class rc ON rc.oid = k.confrelid
                   JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
                   WHERE k.contype = 'f' AND array_length(k.conkey, 1) = 1"""):
            self.fks[(t, c)] = rt
        self.composite = {}  # 表 -> [(本表列, 对方表, 对方列)]：多列外键，插入前确保被引用的行存在
        for t, cols, rt, rcols in conn.execute(
                """SELECT cl.relname, array(SELECT attname FROM unnest(k.conkey) WITH ORDINALITY u(n, i)
                                             JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = u.n ORDER BY i),
                          rc.relname, array(SELECT attname FROM unnest(k.confkey) WITH ORDINALITY u(n, i)
                                             JOIN pg_attribute a ON a.attrelid = k.confrelid AND a.attnum = u.n ORDER BY i)
                   FROM pg_constraint k JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_class rc ON rc.oid = k.confrelid
                   WHERE k.contype = 'f' AND array_length(k.conkey, 1) > 1"""):
            self.composite.setdefault(t, []).append((list(cols), rt, list(rcols)))
        for t, d in conn.execute("SELECT cl.relname, pg_get_constraintdef(k.oid) FROM pg_constraint k"
                                 " JOIN pg_class cl ON cl.oid = k.conrelid WHERE k.contype = 'c'"):
            m = (re.search(r"\(\(?(\w+)\)? = ANY \(\(?ARRAY\[(.*?)\]", d) or re.search(r"\((\w+) IN \((.*?)\)\)", d)
                 or re.search(r"\(\((\w+) = ('[^']*')::text\)\)", d))  # 只有一个取值时显示为等式
            if m:
                self.checks[(t, m.group(1))] = re.findall(r"'([^']*)'", m.group(2))

    def notnull(self, table, col):
        info = self.cols.get(table, {}).get(col)
        return bool(info) and not info[1] and info[2] is None


_DUMMY = itertools.count(1000)


def _iso(v: str) -> bool:
    import datetime as dt
    try:
        dt.datetime.fromisoformat(v)
        return True
    except ValueError:
        return False


_NOPE = object()


# 有格式要求的文字参数的样例
SAMPLE_TEXT = {"date": "2027-01-01", "date-time": "2027-01-01T00:00:00Z"}


class Builder:
    def __init__(self, conn, p: Projection, schema: Schema):
        self.conn, self.p, self.s = conn, p, schema
        self.n = _DUMMY  # 同一次运行内共用，占位值不重复（唯一约束）
        self.made: dict = {}  # 本次构造中各表最近建的实例

    def _dummy(self, table, col):
        if (table, col) in self.s.checks:
            return self.s.checks[(table, col)][0]
        if (table, col) in self.s.fks:
            ref = self.s.fks[(table, col)]
            if ref == "app_user" and self.s.user:  # 数据归执行测试的账号，否则都不在它的范围内
                return self.s.user
            if ref in self.made:  # 同一次构造中已建过该表的实例：沿用，免得占位行另起一套（跨表一致，如版本属于同一申请）
                return self.made[ref]
            return self.insert(ref, {})
        typ = self.s.cols[table][col][0]
        if typ == "text" and any(col in cols for cols, *_ in self.s.composite.get(table, ())):
            return ""  # 复合外键中的文本列取空字符串：数据表约定的“没有”（如没有分支的默认分支），不凭空造出取值
        if typ == "text" and col in self.s.choices:
            return self.s.choices[col]
        n = next(self.n)
        return {"integer": n, "bigint": n, "numeric": n, "boolean": False, "date": "2027-01-01", "uuid": None,
                "jsonb": "{}", "ARRAY": [], "timestamp with time zone": "2027-01-01T00:00:00Z"}.get(typ, f"x{n}")

    def insert(self, table, values: dict):
        row = dict(values)
        for col, (typ, nullable, default) in self.s.cols[table].items():
            if col not in row and not nullable and default is None:
                row[col] = self._dummy(table, col)
        for chk in self.p.entry_checks():  # 按条件必填的列（入口检查的跨表一致性）：条件成立时也补上
            if chk["table"] == table and row.get(chk["column"]) is None and all(
                    row.get(k) == v for k, v in chk["required_when"].items()):
                row[chk["column"]] = self._dummy(table, chk["column"])
        row = {k: (json.dumps(v) if self.s.cols[table][k][0] == "jsonb" and not isinstance(v, str) else v) for k, v in row.items()}
        for k, v in row.items():  # 求解器给的文本样例不是日期：换成占位日期
            if self.s.cols[table][k][0] in ("date", "timestamp with time zone") and isinstance(v, str) and not _iso(v):
                row[k] = self._dummy(table, k)
        for cols, rt, rcols in self.s.composite.get(table, ()):
            vals = [row.get(c) for c in cols]
            if any(v is None for v in vals):
                continue  # MATCH SIMPLE：有空值不检查
            where = " AND ".join(f'"{rc}" = %s' for rc in rcols)
            if self.conn.execute(f'SELECT 1 FROM "{rt}" WHERE {where}', vals).fetchone() is None:
                self.insert(rt, dict(zip(rcols, vals)))
        names = list(row)
        sql = (f'INSERT INTO "{table}" ({", ".join(chr(34) + n + chr(34) for n in names)}) '
               f'VALUES ({", ".join(["%s"] * len(names))}) RETURNING id' if names else f'INSERT INTO "{table}" DEFAULT VALUES RETURNING id')
        pk = self.conn.execute(sql, [row[n] for n in names]).fetchone()[0]
        self.made[table] = pk
        return pk

    def _columns(self, obj, values: dict):
        """成员名称 -> 值，换成列 -> 存储值；列表成员另返回。"""
        o = self.p.object(obj)
        cols, lists = {}, {}
        for member, v in values.items():
            m = o.members[member]
            if m.list:
                lists[member] = v
            else:
                cols[m.column] = m.key_of(v) if isinstance(v, str) else v
        return cols, lists

    def build(self, target_obj: str, given: dict, extra=None):
        """按情景建目标实例及其关联实例，返回目标主键。extra：目标表上另给的列（如所属外键）。"""
        self.made = {}
        by_obj, colls, retained = {}, {}, {}
        facts = self.p.facts()
        queue, linked = list(given.items()), set()
        while queue:
            ref, v = queue.pop(0)
            if ref.startswith((PARAM, EVENT)):
                continue
            head, _, tail = ref.partition(".")
            if ref in facts and facts[ref].retained:
                retained[ref] = v
                continue
            o = self.p.object(head)
            if tail in o.relations and o.relations[tail].many:
                colls[ref] = v
            elif tail in o.relations:
                # 到一关联给出一个实例（单值引用上的量词）：它的成员并入情景，沿到一路径建出并关联
                items = v if isinstance(v, list) else [] if v is None else [v]
                if len(items) > 1 or any(not isinstance(it, dict) for it in items):
                    raise Unsolvable(f"到一关联给出多个或非实例的值：{ref}")
                if items:
                    linked.add(o.relations[tail].object)
                    queue += list(items[0].items())
            elif tail in o.members:
                by_obj.setdefault(head, {})[tail] = v
            else:
                raise Unsolvable(f"投影中没有 {ref}")
        tree = self._tree(target_obj, set(by_obj) | linked | {r.partition(".")[0] for r in colls}
                          | {r.partition(".")[0] for r in retained})
        pks = {}
        self._make(target_obj, by_obj, tree, pks, extra or {}, None)
        for ref, items in colls.items():
            head, _, rel_name = ref.partition(".")
            rel = self.p.object(head).relation(rel_name)
            own = {k: v for k, v in given.items() if k.partition(".")[0] == target_obj}
            for it in items:
                if rel.object == target_obj and it and all(own.get(k, _NOPE) == v for k, v in it.items()):
                    continue  # 与目标取值相同的一项就是目标本身（如目标版本在所属稿件的版本里），不另建
                vals = {k.partition(".")[2]: v for k, v in it.items()}
                cols, lists = self._columns(rel.object, vals)
                cols[rel.column] = pks[head]
                pk = self.insert(self.p.object(rel.object).table, cols)
                self._lists(rel.object, lists, pk)
        for ref, v in retained.items():
            f = facts[ref]
            head = ref.partition(".")[0]
            if v is not None and f.retained is not None:
                self.insert(f.retained["table"], {f.retained["column"]: pks[head], "value": f.key_of(v)})
        return pks[target_obj]

    def _lists(self, obj, lists, pk):
        o = self.p.object(obj)
        for member, vals in lists.items():
            spec = o.members[member].list
            for v in (vals or []) if spec else ():
                assert spec is not None
                self.insert(spec["table"], {spec["fk"]: pk, spec["column"]: o.members[member].key_of(v)})

    def _tree(self, start, needed):
        """从目标沿到一关联的最短路径树：对象 -> (父对象, 关联)。"""
        parent: dict[str, Any] = {start: None}
        frontier = [start]
        while frontier and not needed <= set(parent):
            nxt = []
            for obj in frontier:
                for r in self.p.object(obj).relations.values():
                    if not r.many and r.object not in parent:
                        parent[r.object] = (obj, r)
                        nxt.append(r.object)
            frontier = nxt
        missing = needed - set(parent)
        if missing:
            raise Unsolvable(f"从目标走不到 {sorted(missing)}")
        keep = set()
        for n in needed:
            while n is not None and n not in keep:
                keep.add(n)
                n = parent[n][0] if parent[n] else None
        return {k: v for k, v in parent.items() if k in keep}

    def _make(self, obj, by_obj, tree, pks, extra, inverse_fk):
        cols, lists = self._columns(obj, by_obj.get(obj, {}))
        cols.update(extra)
        children = [(child, rel) for child, link in tree.items() if link and link[0] == obj for rel in [link[1]]]
        for child, rel in children:
            if not rel.inverse:  # 外键在本表：先建对方
                self._make(child, by_obj, tree, pks, {}, None)
                cols[rel.column] = pks[child]
        if inverse_fk:
            cols[inverse_fk[0]] = inverse_fk[1]
        pks[obj] = self.insert(self.p.object(obj).table, cols)
        self._lists(obj, lists, pks[obj])
        for child, rel in children:
            if rel.inverse:
                self._make(child, by_obj, tree, pks, {}, (rel.column, pks[obj]))


# ---------- 执行与比对 ----------

@dataclass
class Result:
    status: str = "untestable"
    details: list = field(default_factory=list)
    exercised: bool = False
    wrote: dict = field(default_factory=dict)  # 正例写到的：表 -> 列

    def fail(self, msg):
        self.status = "fail"
        self.details.append(msg)

    def ok(self):
        if self.status != "fail":
            self.status = "pass"


def edges(openapi: dict) -> dict:
    """实现边：operationId -> (方法, 路径, 请求体模式)。"""
    out = {}
    schemas = openapi.get("components", {}).get("schemas", {})
    for path, ops in openapi.get("paths", {}).items():
        for method, op in ops.items():
            if "operationId" not in op:
                continue
            body = (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
            if body and "$ref" in body:
                body = schemas[body["$ref"].rsplit("/", 1)[1]]
            titles = {x["name"]: (x.get("schema") or {}).get("title") for x in op.get("parameters", []) if x.get("in") == "path"}
            out[op["operationId"]] = (method.upper(), path, body, titles)
    return out


def _choices(found: dict) -> dict[str, str]:
    """接口用枚举限定的参数：参数名 -> 各接口都收的第一个取值。同名的文本列造占位数据时用它。"""
    enums: dict[str, list] = {}
    for _, _, body, _ in found.values():
        for name, prop in ((body or {}).get("properties") or {}).items():
            if prop.get("enum") and prop.get("type") == "string":
                enums.setdefault(name, []).append(prop["enum"])
    return {n: next(v for v in es[0] if all(v in e for e in es)) for n, es in enums.items() if set(es[0]).intersection(*es)}


RUNS_AS = "x-runs-as"  # 接口的 OpenAPI 扩展：值为 task 表示只登记任务，活动由任务入口以系统身份执行（Q-238）


def queued_ops(openapi: dict) -> set:
    return {op["operationId"] for ops in openapi.get("paths", {}).values() for op in ops.values()
            if isinstance(op, dict) and op.get(RUNS_AS) == "task" and "operationId" in op}


def _body(schema, given):
    if not schema:
        return None
    params = {k[len(PARAM):]: v for k, v in given.items() if k.startswith(PARAM)}
    body = {}
    for name, prop in schema.get("properties", {}).items():
        title = prop.get("title")
        given_value = params.get(title)
        # 规则只要求“有值”时给的是文本样例；接口收的不是文本，换成该类型的样例
        text_misfit = given_value == TEXT and not any(
            x.get("type") == "string" and "enum" not in x and "const" not in x for x in prop.get("anyOf", [prop]))
        if title in params and not text_misfit:
            body[name] = given_value
        elif text_misfit or name in schema.get("required", []):
            prop = next((x for x in prop.get("anyOf", []) if x.get("type") != "null"), prop)  # 几种类型都收的取第一种
            t = prop.get("type")
            body[name] = prop["enum"][0] if "enum" in prop else {"integer": 5, "number": 5, "boolean": False,
                                                                   "array": [], "object": {}}.get(t, SAMPLE_TEXT.get(prop.get("format"), TEXT))
    return body


class _Undo(Exception):
    pass


def _holds_before_transition(p, conn, obj, subject, was, when):
    """转换条件按写入后、转换前的数据求值（与入口一致）：在保存点里把状态放回原值求值，再撤销。"""
    out = None
    try:
        with conn.transaction():
            conn.execute(f'UPDATE "{obj.table}" SET status = %s WHERE id = %s', (was, subject))
            out = rules.holds(p, when, (obj.name, _pk(subject)), {}, conn) is True
            raise _Undo
    except _Undo:
        pass
    return out


def _drop_absent(c, fields):
    """不经本接口给出的参数取不到值：读它的原子比较不成立（“未录入”除外），换成恒假，免得为它求不出正例。"""
    if isinstance(c, list) and c and isinstance(c[0], str):
        refs = [c[0]] + [x["ref"] for x in c[2:] if isinstance(x, dict) and "ref" in x]
        absent = any(r.startswith(PARAM) and r[len(PARAM):] not in fields and r[len(PARAM):] not in rules._SYSTEM_PARAMS
                     for r in refs)
        if absent:
            return {"all": []} if c[1] == "未录入" else {"any": []}
        return c
    if isinstance(c, dict):
        out = dict(c)
        TRUE, FALSE = {"all": []}, {"any": []}
        if "all" in c:
            kids = [x for x in (_drop_absent(x, fields) for x in c["all"]) if x != TRUE]
            return FALSE if FALSE in kids else (kids[0] if len(kids) == 1 else {**c, "all": kids})
        if "any" in c:
            kids = [x for x in (_drop_absent(x, fields) for x in c["any"]) if x != FALSE]
            return TRUE if TRUE in kids else (kids[0] if len(kids) == 1 else {**c, "any": kids})
        for k in ("not", "where", "then"):
            if k in c:
                out[k] = _drop_absent(c[k], fields)
        return out
    return c


def _written_members(p, a) -> dict:
    """本活动写入的成员：成员名称 -> [(表, 列, 成员)]，主体对象的在前。请求体字段的 title 是成员名称，据此知道它应写到哪里。"""
    out: dict = {}
    for o in sorted(p.objects().values(), key=lambda o: o.name != a.object):
        for name, m in o.members.items():
            if not m.list and m.column in a.writes.get(o.table, ()):
                out.setdefault(name, []).append((o.table, m.column, m))
    return out


def _fill_optional(p, a, body, schema):
    """给请求体中选填的、对应写入成员的字段也填上样例：不填就看不出有没有写进去。"""
    known, out = _written_members(p, a), dict(body or {})
    for name, prop in ((schema or {}).get("properties") or {}).items():
        one = next((x for x in prop.get("anyOf", []) if x.get("type") != "null"), prop)
        if out.get(name) is not None or prop.get("title") not in known or one.get("type") in ("array", "object", None) or one.get("format") == "uuid":
            continue
        out[name] = one["enum"][0] if one.get("enum") else {"integer": 5, "number": 5, "boolean": True}.get(
            one["type"], SAMPLE_TEXT.get(one.get("format"), f"{TEXT}{prop['title']}"))
    return out


def _same(m, given, stored) -> bool:
    """给的值与库中的值是同一个：枚举比取值编号，日期、数字按各自的写法。"""
    v = m.key_of(given) if isinstance(given, str) else given
    if isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(stored, (int, float)) and not isinstance(stored, bool):
        return float(v) == float(stored)
    if isinstance(v, str) and isinstance(stored, str) and _iso(v) and _iso(stored):
        return v[:10] == stored[:10]
    return v == stored or isinstance(stored, str) and str(v) == stored  # 文字列也用来记数字


def _landed(p, a, given: list[tuple[str, Any]], before, after, res):
    """给了值的成员须原样写进库：同名成员在几个对象上都有的，写进其中一个即可。"""
    known = _written_members(p, a)
    for title, v in given:
        places = known.get(title)
        if not places or v is None:
            continue
        rows = [(m, row.get(col)) for t, col, m in places for k, row in after.get(t, {}).items() if row != before.get(t, {}).get(k)]
        if not rows and all(t != p.object(a.object).table for t, _, _ in places):
            continue  # 这次没有改到这个对象（如没有可确认的项）：由 _unwritten 列出
        if not any(_same(m, v, x) for m, x in rows):
            res.fail(f"给了“{title}”={v}，没有写入 {' 或 '.join(sorted({f'{t}.{c}' for t, c, _ in places}))}")


def _note(res, before, after):
    """记下正例写到了哪些表和列：新行中有值的，已有行中变了的。"""
    for t, rows in after.items():
        for k, row in rows.items():
            old = before.get(t, {}).get(k)
            if row != old:
                res.wrote.setdefault(t, set()).update(c for c, v in row.items() if (v not in (None, [], "") if old is None else v != old.get(c)))


def _unwritten(p, a, res) -> list[str]:
    """后置结果中声明写入、而正例都没有写到的：整个对象，或“对象.成员”。固定写入的另外检查。"""
    out = []
    for t in sorted({*a.writes, *a.creates}):
        cols = {*a.writes.get(t, ())} - set(a.fixed.get(t, {}))  # 只在新建时写的是所属实例的外键，非空，由数据库保证
        o = p.object_of_table(t)
        name = o.name if o else t
        if t not in res.wrote:
            out.append(name)
            continue
        said = {m.column: n for n, m in o.members.items() if m.column} | {r.column: n for n, r in o.relations.items() if not r.many and not r.inverse} if o else {}
        out += [f"{name}.{said.get(c, c)}" for c in sorted(cols - res.wrote[t])]
    return out


def _fill_refs(p, conn, builder, body, schema, given, tobj, pk):
    """请求体中必填的实例引用（uuid 字段）：title 是对象名称的，新建一个该对象的实例；是目标对象的关系的，取从目标能到达的实例，
    没有就建在目标能到达的所属实例下（被引用对象经组合关系所属的那个实例）。情景已给出的参数不动。"""
    if body is None or not schema:
        return
    given_params = {k[len(PARAM):] for k in given if k.startswith(PARAM)}
    for name, prop in (schema.get("properties") or {}).items():
        title = prop.get("title")
        if prop.get("format") != "uuid" or name not in schema.get("required", []) or title in given_params:
            continue
        if p.has_object(title):
            body[name] = str(builder.insert(p.object(title).table, {}))
            continue
        rel = p.object(tobj).relations.get(title) if tobj and pk is not None else None
        if rel is None:
            continue
        found = rules.reach(p, (tobj, str(pk)), rel.object, conn)
        if found:
            body[name] = str(found[0])
            continue
        owner = p.object(rel.object).owner
        under = rules.reach(p, (tobj, str(pk)), owner[0], conn) if owner else []
        if under:
            body[name] = str(builder.insert(p.object(rel.object).table, {owner[1]: under[0]}))


def _snapshot(conn, tables):
    snap = {}
    for t in tables:
        rows = conn.execute(f'SELECT to_jsonb(x) FROM "{t}" x').fetchall()
        # 关联表没有 id：以整行为键（Q-239）
        snap[t] = {str(r[0]["id"]) if "id" in r[0] else json.dumps(r[0], sort_keys=True): r[0] for r in rows}
    return snap


def _target_object(p: Projection, a) -> str | None:
    if a.pre is None:
        return a.object
    heads = {r.partition(".")[0] for r in _all_refs(a.pre, _facts_for_expr(p))} - {"参数"}
    heads = {h for h in heads if p.has_object(h)}
    if a.object in heads or not heads:
        return a.object
    return sorted(heads)[0] if len(heads) == 1 else None


def run(p: Projection, openapi: dict, db_url: str, call, registry=None) -> dict:
    """call(role, method, path, body) -> 响应（有 status_code、json()）。registry：给出时由系统执行的活动经任务处理函数
    执行、扩展点换成按签名生成的假实现（Q-236）。返回 {元素 ID: {status, details}}。"""
    report: dict[str, Result] = {}
    grants = registry.grants if registry is not None else Grants.load()
    found = edges(openapi)
    queued = queued_ops(openapi)
    with psycopg.connect(db_url, autocommit=True) as conn:
        schema = Schema(conn)
        schema.choices = _choices(found)
        if "me" in found:
            schema.user = call(next(iter(grants.roles)), *found["me"][:2], None).json()["user_id"]
        tables = sorted({t for t in schema.cols if t not in ("schema_migrations", "run", "app_user", "stored_file", "control_draft", "llm_call",
                                                                    "user_session", "idempotency_key")})
        dom = Domain(p)
        for c in p.constraints():
            report[c["id"]] = Result()
        for pol in p.policies():
            report[pol["id"]] = Result()
        for aid in sorted(p.activities()):
            a = p.activity(aid)
            res = report[aid] = Result()
            short = a.id.rpartition(".")[2]
            if grants.activity(aid) is None or (short in queued and registry is not None):
                # 系统执行的活动（含人经接口发起、接口声明由任务执行的，Q-238）：经任务入口执行
                if registry is None:
                    res.details.append("由后台任务以系统身份执行，经接口无法测试")
                    continue
                try:
                    _system_activity(p, a, conn, schema, tables, dom, registry, report, found.get(short))
                except Unsolvable as ex:
                    res.details.append(f"无法准备数据：{ex}")
                except psycopg.Error as ex:
                    res.fail(f"准备数据或执行时数据库报错（执行器或实现问题，需查看）：{type(ex).__name__}: {str(ex).splitlines()[0]}")
                continue
            edge = found.get(aid.rpartition(".")[2])
            if edge is None:
                res.details.append("缺实现边：OpenAPI 中没有对应的 operationId")
                continue
            try:
                _activity(p, a, edge, conn, schema, tables, dom, call, report, grants)
            except Unsolvable as ex:
                res.details.append(f"无法准备数据：{ex}")
            except psycopg.Error as ex:
                res.fail(f"准备数据或执行时数据库报错（执行器或实现问题，需查看）：{type(ex).__name__}: {str(ex).splitlines()[0]}")
        return {k: {"status": v.status if v.status != "pass" or v.exercised or k.startswith("act.") else "untestable", "details": v.details,
                    **({"unwritten": _unwritten(p, p.activity(k), v)} if k.startswith("act.") and v.status == "pass" else {})} for k, v in report.items()}


def _activity(p, a, edge, conn, schema, tables, dom, call, report, grants):
    res: Result = report[a.id]
    role = grants.role_for(grants.roles, grants.activity(a.id))
    method, path, body_schema, titles = edge if len(edge) == 4 else (*edge, {})
    params = re.findall(r"{(\w+)}", path)
    if len(params) > 1:
        raise Unsolvable("路径有多个参数")
    named = titles.get(params[0]) if params else None
    tobj = named if named and p.has_object(named) else _target_object(p, a)
    dom.params = {prop.get("title"): prop["enum"] for prop in ((body_schema or {}).get("properties") or {}).values()
                  if prop.get("title") and prop.get("enum")}
    if params and tobj is None:
        raise Unsolvable("推不出请求目标的对象")
    pre = a.pre
    pre_true = [] if pre is None else [(pre, True)]
    builder = Builder(conn, p, schema)

    # 新建实例的活动（目标是所属实例）：新实例的成员值由请求体给出（字段 title 为成员名称），不预先建行（Q-238）
    fields = {prop.get("title") for prop in ((body_schema or {}).get("properties") or {}).values()}
    created = a.object if a.object and a.object != tobj and not a.targeted else None

    def as_inputs(given):
        out = {}
        for ref, v in given.items():
            head, _, tail = ref.partition(".")
            if head == created and tail in fields and tail in p.object(created).members:
                out[f"{PARAM}{tail}"] = p.object(created).members[tail].key_of(v) if isinstance(v, str) else v
            else:
                out[ref] = v
        return out

    def prepare(given, conds):
        given = complete(given, [c for c, _ in conds], p, dom, schema.notnull)
        for c, want in conds:
            if check(c, given, p) is not want:
                return None, None
        given = as_inputs(given)
        pk = builder.build(tobj, given) if params and tobj else None
        if pk is not None and tobj:  # 建出的数据未必能体现情景（如从清单项出发，申请总有清单）：体现不了的不测
            inputs = {k[len(PARAM):]: v for k, v in given.items() if k.startswith(PARAM)}
            for c, want in conds:
                if rules.holds(p, c, (tobj, str(pk)), inputs, conn) is (not want):
                    report[a.id].details.append(f"建出的数据体现不了情景，未测：{c}")
                    return None, None
        return given, pk

    def invoke_case(role, given, pk, full=False):
        url = path.replace("{" + params[0] + "}", str(pk)) if params else path
        body = _body(body_schema, given)
        _fill_refs(p, conn, builder, body, body_schema, given, tobj, pk)
        if full:
            body = _fill_optional(p, a, body, body_schema)
        sent.clear()
        sent.extend((prop.get("title"), (body or {}).get(name)) for name, prop in ((body_schema or {}).get("properties") or {}).items())
        before = _snapshot(conn, tables)
        r = call(role, method, url, body)
        return r, before, _snapshot(conn, tables)

    sent: list = []  # 最近一次请求给的值：[(title, 值)]
    # 本活动的约束：正例和其他约束的用例都让它们不违反（否则正例会被约束拦下）
    # 作用于本活动对象的约束同样适用（入口在写入后按对象检查）；新建实例的成员由请求体给出，不在这里构造
    own = [(c["id"], _drop_absent(v, fields)) for c in p.constraints()
           if (c["applies_to"] == a.id or c["applies_to"] == a.object == tobj)
           and (v := _after_transition(c["check"], p, a, tobj)) is not None]

    def keep(except_id=None):
        return [(v, False) for cid, v in own if cid != except_id and v != {"any": []}]

    def conj(conds):
        return conds[0][0] if len(conds) == 1 and conds[0][1] else {"all": [c if w else {"not": c} for c, w in conds]}

    # 正例
    pos_conds = pre_true + keep()
    positives = [{}] if not pos_conds else solve(conj(pos_conds), True, dom, _facts_for_expr(p))

    def expressible(g):
        """去掉不经本接口给出的参数后，正例仍成立（如由别的字段推出的参数，取什么值都不影响结论）。"""
        if not pos_conds:
            return True
        ok = fields | set(rules._SYSTEM_PARAMS)
        kept = {k: v for k, v in g.items() if not k.startswith(PARAM) or k[len(PARAM):] in ok}
        return X.holds3(conj(pos_conds), X.Situation3(kept, _facts_for_expr(p))) is True
    positives = sorted(positives, key=lambda g: not expressible(g))
    for g in positives[:1]:
        given, pk = prepare(g, pos_conds)
        if given is None:
            res.fail("求得的正例经求值器核对不满足前置条件（求解器问题）")
            continue
        r, before, after = invoke_case(role, given, pk)
        if not 200 <= r.status_code < 300:
            res.fail(f"正例应放行，接口返回 {r.status_code}：{r.text[:200]}")
        else:
            _post_checks(p, a, tobj, pk, before, after, res, report, conn)
            _landed(p, a, sent, before, after, res)
            _note(res, before, after)
            res.ok()
            _mark_policies(p, before, after, report)
            given3, pk3 = prepare(g, pos_conds)
            r, before, after = invoke_case(role, given3, pk3, full=True)
            if 200 <= r.status_code < 300:  # 选填的都填上时不被接受的，不算；没有写到的由 _unwritten 列出
                _post_checks(p, a, tobj, pk3, before, after, res, report, conn)
                _landed(p, a, sent, before, after, res)
                _note(res, before, after)
        for other in grants.roles:
            if grants.allows((other,), grants.activity(a.id)):
                continue
            given2, pk2 = prepare(g, pre_true)
            r, *_ = invoke_case(other, given2, pk2)
            if r.status_code != 403:
                res.fail(f"授权：{other} 不应能执行，接口返回 {r.status_code}")
    # 反例：每个不满足的子条件一个
    for g in solve(pre, False, dom, _facts_for_expr(p)) if a.pre is not None else []:
        given, pk = prepare(g, [(pre, False)])
        if given is None:
            continue
        r, before, after = invoke_case(role, given, pk)
        if r.status_code != 409:
            res.fail(f"前置条件反例应拦下（409），接口返回 {r.status_code}；情景 {g}")
        elif before != after:
            res.fail("前置条件拦下后库中仍有写入")
        else:
            res.ok()
    # 约束：对作用于本活动、或作用于本活动对象的拒绝 / 提示规则，求“前置条件满足且违反”的情景
    for c in p.constraints():
        if c["applies_to"] not in (a.id, a.object):
            continue
        rule_res: Result = report[c["id"]]
        violated = _after_transition(c["check"], p, a, tobj)
        if violated is None:
            continue
        absent = sorted({r[len(PARAM):] for r in _all_refs(violated, _facts_for_expr(p)) if r.startswith(PARAM)}
                        - fields - set(rules._SYSTEM_PARAMS))
        if absent:  # 约束的参数不经本接口给出：经这个接口违反不了，由给出这些参数的活动测
            rule_res.details.append(f"{a.id}：约束的参数 {absent} 不经本接口给出，未测")
            continue
        written = [r for r in _written_refs(violated, p, a)  # 读到本活动写入的成员：写入后的值无法预先构造，只在拦下时算通过
                   if not (r.partition(".")[0] == created and r.partition(".")[2] in fields)]  # 请求体给出的新实例成员除外
        conds = pre_true + [(violated, True)] + keep(c["id"])
        try:
            cands = solve(conj(conds), True, dom, _facts_for_expr(p))
        except Unsolvable as ex:
            rule_res.details.append(f"{a.id}：无法准备数据（{ex}）")
            continue
        for g in cands[:1]:
            given, pk = prepare(g, conds)
            if given is None:
                continue
            r, before, after = invoke_case(role, given, pk)
            rule_res.exercised = True
            if c.get("scope") == "item":
                item = given.get(f"参数.{c['param']}")
                if not 200 <= r.status_code < 300 or [c["id"], item] not in _json(r).get("withheld", []):
                    msg = f"{a.id}：逐项约束违反时应照常执行、回执列出不写的项 {item}，接口返回 {r.status_code} {_json(r)}"
                    rule_res.fail(msg)
                    res.fail(msg)
                else:
                    rule_res.ok()
                continue
            if c["result"] == "deny":
                body = _json(r)
                if written and 200 <= r.status_code < 300:
                    rule_res.exercised = False
                    rule_res.details.append(f"{a.id}：约束读到本活动写入的 {written}，按写入前构造的违反情景没有拦下，"
                                            "无法区分是写入改变了结果还是没有执行约束，未测")
                elif r.status_code != 422 or body.get("rule_id") != c["id"]:
                    msg = f"{a.id}：违反时应拒绝（422，{c['id']}），接口返回 {r.status_code} {body}"
                    rule_res.fail(msg)
                    res.fail(msg)
                elif before != after:
                    rule_res.fail(f"{a.id}：拒绝后库中仍有写入")
                else:
                    rule_res.ok()
            else:
                if not 200 <= r.status_code < 300 or c["id"] not in _json(r).get("flags", []):
                    msg = f"{a.id}：{c['result']} 规则不拦截、应列入回执，接口返回 {r.status_code} {_json(r)}"
                    rule_res.fail(msg)
                    res.fail(msg)
                else:
                    rule_res.ok()
    # 策略：给事件所属实例挂一个满足策略条件的目标实例，看任务是否登记
    for e in a.emits:
        for pol in p.policies_for(e):
            then = p.activities().get(pol["then"])
            if then is None or then.object is None or not params or tobj != a.object:
                continue
            rel = next((r for r in p.object(a.object).relations.values() if r.object == then.object and r.many), None)
            if rel is None:
                continue
            item = solve(pol["when"], True, dom, _facts_for_expr(p))[0] if pol.get("when") else {}
            inner = {k: v for k, v in item.items() if k.startswith(rel.name + ".")}
            outer = {k: v for k, v in item.items() if not k.startswith(rel.name + ".")}
            outer = {k: v for k, v in outer.items() if not k.startswith(EVENT)}  # 事件的内容由活动写，不能预先给
            g = _merge({**positives[0], f"{a.object}.{rel.name}": [inner]}, outer)
            if g is None:
                continue
            given, pk = prepare(g, pre_true)
            if given is None:
                continue
            r, before, after = invoke_case(role, given, pk)
            new = [t for k, t in after["task"].items() if k not in before["task"]]
            pres: Result = report[pol["id"]]
            if not 200 <= r.status_code < 300:
                continue
            pres.exercised = True
            if any(t["params"].get("policy") == pol["id"] for t in new):
                pres.ok()
            else:
                pres.details.append(f"{a.id} 发出 {e} 后没有登记任务（目标活动未注册时属正常：策略未启用）")


def _written_refs(c, p, a):
    """条件中读到的、本活动会写的成员。"""
    out = []
    for ref, scope in X.refs(c):
        head, _, tail = ref.partition(".")
        if scope or not p.has_object(head):
            continue
        o = p.object(head)
        m = o.members.get(tail)
        if m and m.column and m.column in a.writes.get(o.table, ()):
            out.append(ref)
    return out


def _json(r):
    try:
        return r.json()
    except ValueError:
        return {}


def _after_transition(check, p, a, tobj):
    """约束按写入后的数据求值：把对“状态”的判断换成活动转换后的状态（只处理无条件的唯一转换）。"""
    obj = p.object(a.object)
    tos = {t["to"] for t in obj.transitions if t["by"] == a.id}
    status_ref = f"{a.object}.状态"
    if not tos:
        return check
    if len(tos) > 1 or tobj != a.object:
        return None
    to_name = obj.members["状态"].name_of(tos.pop()) if "状态" in obj.members else None

    def rw(c):
        """返回 True / False（已定）或化简后的条件。"""
        if isinstance(c, list) and c and c[0] == status_ref:
            return X.compare(to_name, c[1], c[2] if len(c) == 3 else None)
        if isinstance(c, dict):
            if "all" in c or "any" in c:
                conj = "all" in c
                kids = [rw(x) for x in c["all" if conj else "any"]]
                if (False if conj else True) in kids:
                    return not conj
                kids = [k for k in kids if k is not conj]
                return conj if not kids else (kids[0] if len(kids) == 1 else {("all" if conj else "any"): kids})
            if "not" in c:
                k = rw(c["not"])
                return (not k) if isinstance(k, bool) else {"not": k}
        return c
    out = rw(check)
    if out is False:
        return None  # 转换后不可能违反
    if out is True:
        raise Unsolvable("约束在转换后恒违反")
    return out


def _post_checks(p, a, tobj, pk, before, after, res: Result, report, conn):
    obj = p.object(a.object) if a.object else None
    subject = None
    for t in after:
        if t in ("event", "task"):
            continue
        for rid, row in after[t].items():
            old = before.get(t, {}).get(rid)
            allowed = set(a.writes.get(t, ())) | set(a.fixed.get(t, {}))
            if old is None:
                allowed |= set(a.creates.get(t, ())) | COMMON | {"status"} | set(row)  # 新行：只要表允许
                if t not in a.writes and t not in a.creates and t not in a.fixed:
                    res.fail(f"新建了不在后置结果中的 {t} 行")
                if obj and t == obj.table and subject is None:
                    subject = rid
            changed = {k for k in row if old is not None and row[k] != old.get(k)} - COMMON - {"status"}
            if changed - allowed:
                res.fail(f"写了后置结果以外的列：{t}.{sorted(changed - allowed)}")
            for col, key in a.fixed.get(t, {}).items():
                if (old is None or col in changed) and row.get(col) != key:
                    res.fail(f"固定写入 {t}.{col} 应为 {key}，实为 {row.get(col)}")
    # 删除：只允许本活动写的表（移除组合成员、解除关联，Q-215）和后置结果声明删除的对象（Q-239）
    for t, rows in before.items():
        if t in ("event", "task") or t in a.writes or t in a.removes:
            continue
        if any(rid not in after.get(t, {}) for rid in rows):
            res.fail(f"删除了后置结果以外的 {t} 行")
    if obj and tobj == a.object and pk is not None:
        subject = str(pk)
    if obj and subject is not None and "status" in after.get(obj.table, {}).get(subject, {}):
        was = before.get(obj.table, {}).get(subject, {}).get("status")
        now = after[obj.table][subject]["status"]
        cands = [t for t in obj.transitions if t["by"] == a.id and t["from"] == was]
        expect = was
        for t in cands:
            if t.get("when") is None or _holds_before_transition(p, conn, obj, subject, was, t["when"]):
                expect = t["to"]
                break
        if now != expect:
            res.fail(f"状态转换：从 {was} 应到 {expect}，实为 {now}")
    new_events = [e for k, e in after.get("event", {}).items() if k not in before.get("event", {})]
    for e in new_events:
        if e["event_id"] not in a.emits:
            res.fail(f"产生了活动不产生的事件 {e['event_id']}")
        elif obj and subject is not None and (e["object_table"], e["object_pk"]) != (obj.table, subject):
            res.fail(f"事件 {e['event_id']} 记在 {e['object_table']}:{e['object_pk']}，应在 {obj.table}:{subject}")
    emitted = {e["event_id"] for e in new_events}
    for k, t in after.get("task", {}).items():
        if k in before.get("task", {}):
            continue
        pol = t["params"].get("policy")
        if t["params"].get("split") is not None:
            continue  # 拆分出的子任务：同一活动的执行单位，不是事件触发
        if not any(pol == x["id"] for e in emitted for x in p.policies_for(e)):
            res.fail(f"登记了不由本次事件触发的任务 {pol}")


def _system_activity(p, a, conn, schema, tables, dom, registry, report, edge=None):
    """由系统执行的活动（Q-236）：经任务处理函数执行，扩展点用按签名生成的假实现。
    人经接口发起的（edge 为其接口，Q-238）：不带目标、新建实例有所属实例的，以所属实例为目标；
    输入取接口请求体中字符串字段的 title，给样例值。"""
    from server.mbt import system as S
    res: Result = report[a.id]
    if registry.get(a.id) is None:
        res.details.append("本发布没有处理函数")
        return
    tobj = a.object if a.targeted else None
    if tobj is None and edge is not None and a.object and p.object(a.object).owner:
        tobj = p.object(a.object).owner[0]
    body_schema = edge[2] if edge else None
    sample_inputs = {prop["title"]: "样例" for prop in ((body_schema or {}).get("properties") or {}).values()
                     if prop.get("title") and prop.get("type") == "string" and not prop.get("format") and not prop.get("enum")}
    builder = Builder(conn, p, schema)
    own_rules = [c for c in p.constraints() if c["applies_to"] == a.id]
    dom.params = {c["param"]: S.item_domain(p, a, c) for c in own_rules if c.get("scope") == "item"}
    pre_true = [] if a.pre is None else [(a.pre, True)]
    own = [(c["id"], v) for c in own_rules if (v := _after_transition(c["check"], p, a, a.object)) is not None]

    protects = {c["id"]: c.get("protects") for c in own_rules}

    def keep(except_id=None):
        """其他约束不违反。逐项约束保护的对象不同的，各管各的写入，不必排除（Q-254）。"""
        mine = protects.get(except_id)
        return [(v, False) for cid, v in own if cid != except_id and not (mine and protects[cid] and protects[cid] != mine)]

    def conj(conds):
        return conds[0][0] if len(conds) == 1 and conds[0][1] else {"all": [c if w else {"not": c} for c, w in conds]}

    def prepare(given, conds):
        given = complete(given, [c for c, _ in conds], p, dom, schema.notnull)
        for c, want in conds:
            if check(c, given, p) is not want:
                return None, None
        if tobj is None:
            return given, None
        owned, rest = {}, {}
        for k, v in given.items():
            head = k.partition(".")[0]
            spec = p.object(head) if head != PARAM.rstrip(".") and p.has_object(head) else None
            if spec is not None and head != tobj and spec.owner and spec.owner[0] == tobj:
                owned.setdefault(head, {})[k] = v
            else:
                rest[k] = v
        pk = builder.build(tobj, rest)
        for head, part in owned.items():
            builder.build(head, part, extra={p.object(head).owner[1]: pk})
        inputs = {k[len(PARAM):]: v for k, v in given.items() if k.startswith(PARAM)}
        for c, want in conds:  # 建出的数据体现不了情景的不测（同业务活动的用例）
            if rules.holds(p, c, (tobj, str(pk)), inputs, conn) is (not want):
                report[a.id].details.append(f"建出的数据体现不了情景，未测：{c}")
                return None, None
        return given, pk

    def invoke(given, pk, protect=None):
        target = (tobj, str(pk)) if tobj else None
        fakes = S.fakes_for(p, schema, builder, conn, a, target, protect)
        inputs = sample_inputs | {k[len(PARAM):]: v for k, v in given.items() if k.startswith(PARAM)}
        before = _snapshot(conn, tables)
        r = S.run_task(p, registry, conn, a.id, target, inputs, fakes)
        return r, before, _snapshot(conn, tables)

    # 正例
    pos = pre_true + keep()
    for g in ([{}] if not pos else solve(conj(pos), True, dom, _facts_for_expr(p)))[:1]:
        given, pk = prepare(g, pos)
        if given is None:
            res.fail("求得的正例经求值器核对不满足条件（求解器问题）")
            continue
        r, before, after = invoke(given, pk)
        if r.status_code != 200:
            res.fail(f"正例应执行，任务结果 {r.status_code}：{r.text[:300]}")
        else:
            _post_checks(p, a, tobj, pk, before, after, res, report, conn)
            _note(res, before, after)
            res.ok()
            _mark_policies(p, before, after, report)
    # 前置条件反例
    for g in solve(a.pre, False, dom, _facts_for_expr(p)) if a.pre is not None else []:
        given, pk = prepare(g, [(a.pre, False)])
        if given is None:
            continue
        r, before, after = invoke(given, pk)
        if r.status_code != 409:
            res.fail(f"前置条件反例应拦下，任务结果 {r.status_code}；情景 {g}")
        else:
            res.ok()
    # 约束
    for c in own_rules:
        rule_res: Result = report[c["id"]]
        violated = _after_transition(c["check"], p, a, a.object)
        if violated is None:
            continue
        conds = pre_true + [(violated, True)] + keep(c["id"])
        try:
            cands = solve(conj(conds), True, dom, _facts_for_expr(p))
        except Unsolvable as ex:
            rule_res.details.append(f"{a.id}：无法准备数据（{ex}）")
            continue
        for g in cands[:1]:
            given, pk = prepare(g, conds)
            if given is None:
                continue
            protect = (c["protects"], given.get(f"{PARAM}{c['param']}")) if c.get("protects") else None
            r, before, after = invoke(given, pk, protect)
            rule_res.exercised = True
            body = _json(r)
            if c.get("scope") == "item":
                item = given.get(f"{PARAM}{c['param']}")
                ok = r.status_code == 200 and [c["id"], item] in body.get("withheld", [])
                msg = f"{a.id}：逐项约束违反时应照常执行、结果列出不写的项 {item}，任务结果 {r.status_code} {body}"
            elif c["result"] == "deny":
                ok = r.status_code == 422 and body.get("rule_id") == c["id"] and before == after
                msg = f"{a.id}：违反时应拒绝（{c['id']}）且不写入，任务结果 {r.status_code} {body}"
            else:
                ok = r.status_code == 200 and c["id"] in body.get("flags", [])
                msg = f"{a.id}：{c['result']} 规则不拦截、应列入结果，任务结果 {r.status_code} {body}"
            if ok:
                rule_res.ok()
            else:
                rule_res.fail(msg)
                res.fail(msg)
    # 没有所属实例的事件（如发现新项目）：不带目标执行并跑完拆出的任务，看策略是否登记了目标活动的任务
    pending = [pol for e in a.emits for pol in p.policies_for(e) if report[pol["id"]].status == "untestable"]
    if pending:
        before = _snapshot(conn, tables)
        fakes = S.fakes_for(p, schema, builder, conn, a, None)
        r = S.run_task(p, registry, conn, a.id, None, {}, fakes)
        if r.status_code == 200:
            S.drain(p, registry, conn, _all_fakes(p, schema, builder, conn, S) | fakes)
            _mark_policies(p, before, _snapshot(conn, tables), report, only={pol["id"] for pol in pending})


def _all_fakes(p, schema, builder, conn, S):
    """跑完拆出的任务时，所有扩展点都用不带目标生成的假实现。"""
    out = {}
    for aid, act in p.activities().items():
        out.update({k: v for k, v in S.fakes_for(p, schema, builder, conn, act, None).items() if k not in out})
    return out


def _mark_policies(p, before, after, report, only=None):
    for k, t in after.get("task", {}).items():
        if k in before.get("task", {}):
            continue
        pol = t["params"].get("policy")
        if pol in report and (only is None or pol in only):
            report[pol].exercised = True
            report[pol].ok()


def _pk(s):
    return int(s) if s.isdigit() else s
