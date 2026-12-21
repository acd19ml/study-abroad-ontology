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

import psycopg

from model import expr as X
from server import rules
from server.projection import Projection

HTTP_ROLES = ("consultant", "operator")
COMMON = {"id", "created_at", "updated_at", "updated_by", "row_version", "model_version"}
PARAM = rules.PARAM


# ---------- 情景求解：给出满足 / 不满足某条件的情景 ----------

class Unsolvable(Exception):
    pass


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
        return 5 if ref in self.numeric else "样例"


def _merge(*parts):
    out = {}
    for part in parts:
        if part is None:
            return None
        for k, v in part.items():
            if k in out and out[k] != v:
                if isinstance(out[k], list) and isinstance(v, list) and out[k] and v:
                    out[k] = out[k] + v
                    continue
                return None
            out[k] = v
    return out


def _value(v, dom, local_prefix):
    if isinstance(v, dict) and "ref" in v:
        raise Unsolvable(f"比较对象是引用：{v['ref']}")
    return v


def _atom(c, want, dom: Domain, facts):
    ref, op = c[0], c[1]
    v = c[2] if len(c) == 3 else None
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
    if num:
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
        kids = c.get("all") if "all" in c else c.get("any")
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
            return got[:1]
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
        coll = c.get("exists") or c.get("every")
        body = c.get("where") if "exists" in c else c.get("then")
        need_item = want if "exists" in c else not want
        if not need_item:
            return [{coll: []}]
        items = solve(body, want if "exists" in c else False, dom, facts) if body is not None else [{}]
        prefix = coll.partition(".")[2] + "."
        out = []
        for it in items[:1]:
            inner = {k: v for k, v in it.items() if k.startswith(prefix)}
            outer = {k: v for k, v in it.items() if not k.startswith(prefix)}  # 量词内引用的外层成员
            out.append({coll: [inner], **outer})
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


class Builder:
    def __init__(self, conn, p: Projection, schema: Schema):
        self.conn, self.p, self.s = conn, p, schema
        self.n = _DUMMY  # 同一次运行内共用，占位值不重复（唯一约束）

    def _dummy(self, table, col):
        if (table, col) in self.s.checks:
            return self.s.checks[(table, col)][0]
        if (table, col) in self.s.fks:
            return self.insert(self.s.fks[(table, col)], {})
        typ = self.s.cols[table][col][0]
        n = next(self.n)
        return {"integer": n, "bigint": n, "numeric": n, "boolean": False, "date": "2027-01-01", "uuid": None,
                "jsonb": "{}", "ARRAY": [], "timestamp with time zone": "2027-01-01T00:00:00Z"}.get(typ, f"x{n}")

    def insert(self, table, values: dict):
        row = dict(values)
        for col, (typ, nullable, default) in self.s.cols[table].items():
            if col not in row and not nullable and default is None:
                row[col] = self._dummy(table, col)
        row = {k: (json.dumps(v) if self.s.cols[table][k][0] == "jsonb" and not isinstance(v, str) else v) for k, v in row.items()}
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
        return self.conn.execute(sql, [row[n] for n in names]).fetchone()[0]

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
        by_obj, colls, retained = {}, {}, {}
        facts = self.p.facts()
        for ref, v in given.items():
            if ref.startswith(PARAM):
                continue
            head, _, tail = ref.partition(".")
            if ref in facts and facts[ref].retained:
                retained[ref] = v
                continue
            o = self.p.object(head)
            if tail in o.relations and o.relations[tail].many:
                colls[ref] = v
            elif tail in o.relations:
                if v is not None:
                    raise Unsolvable(f"到一关联直接取值：{ref}")
            elif tail in o.members:
                by_obj.setdefault(head, {})[tail] = v
            else:
                raise Unsolvable(f"投影中没有 {ref}")
        tree = self._tree(target_obj, set(by_obj) | {r.partition(".")[0] for r in colls} | {r.partition(".")[0] for r in retained})
        pks = {}
        self._make(target_obj, by_obj, tree, pks, extra or {}, None)
        for ref, items in colls.items():
            head, _, rel_name = ref.partition(".")
            rel = self.p.object(head).relation(rel_name)
            for it in items:
                vals = {k.partition(".")[2]: v for k, v in it.items()}
                cols, lists = self._columns(rel.object, vals)
                cols[rel.column] = pks[head]
                pk = self.insert(self.p.object(rel.object).table, cols)
                self._lists(rel.object, lists, pk)
        for ref, v in retained.items():
            f = facts[ref]
            head = ref.partition(".")[0]
            if v is not None:
                self.insert(f.retained["table"], {f.retained["column"]: pks[head], "value": f.key_of(v)})
        return pks[target_obj]

    def _lists(self, obj, lists, pk):
        o = self.p.object(obj)
        for member, vals in lists.items():
            spec = o.members[member].list
            for v in vals or []:
                self.insert(spec["table"], {spec["fk"]: pk, spec["column"]: o.members[member].key_of(v)})

    def _tree(self, start, needed):
        """从目标沿到一关联的最短路径树：对象 -> (父对象, 关联)。"""
        parent, frontier = {start: None}, [start]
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
        if title in params:
            body[name] = params[title]
        elif name in schema.get("required", []):
            t = prop.get("type")
            body[name] = prop["enum"][0] if "enum" in prop else {"integer": 5, "number": 5, "boolean": False,
                                                                   "array": [], "object": {}}.get(t, "样例")
    return body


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
    found = edges(openapi)
    queued = queued_ops(openapi)
    with psycopg.connect(db_url, autocommit=True) as conn:
        schema = Schema(conn)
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
            if not set(a.roles) & set(HTTP_ROLES) or (short in queued and registry is not None):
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
                _activity(p, a, edge, conn, schema, tables, dom, call, report)
            except Unsolvable as ex:
                res.details.append(f"无法准备数据：{ex}")
            except psycopg.Error as ex:
                res.fail(f"准备数据或执行时数据库报错（执行器或实现问题，需查看）：{type(ex).__name__}: {str(ex).splitlines()[0]}")
        return {k: {"status": v.status if v.status != "pass" or v.exercised or k.startswith("act.") else "untestable",
                    "details": v.details} for k, v in report.items()}


def _activity(p, a, edge, conn, schema, tables, dom, call, report):
    res: Result = report[a.id]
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
        pk = builder.build(tobj, given) if params else None
        return given, pk

    def invoke_case(role, given, pk):
        url = path.replace("{" + params[0] + "}", str(pk)) if params else path
        before = _snapshot(conn, tables)
        r = call(role, method, url, _body(body_schema, given))
        return r, before, _snapshot(conn, tables)

    # 本活动的约束：正例和其他约束的用例都让它们不违反（否则正例会被约束拦下）
    own = [(c["id"], v) for c in p.constraints() if c["applies_to"] == a.id
           and (v := _after_transition(c["check"], p, a, tobj)) is not None]

    def keep(except_id=None):
        return [(v, False) for cid, v in own if cid != except_id]

    def conj(conds):
        return conds[0][0] if len(conds) == 1 and conds[0][1] else {"all": [c if w else {"not": c} for c, w in conds]}

    # 正例
    pos_conds = pre_true + keep()
    positives = [{}] if not pos_conds else solve(conj(pos_conds), True, dom, _facts_for_expr(p))
    for g in positives[:1]:
        given, pk = prepare(g, pos_conds)
        if given is None:
            res.fail("求得的正例经求值器核对不满足前置条件（求解器问题）")
            continue
        role = "consultant" if "consultant" in a.roles else a.roles[0]
        r, before, after = invoke_case(role, given, pk)
        if not 200 <= r.status_code < 300:
            res.fail(f"正例应放行，接口返回 {r.status_code}：{r.text[:200]}")
        else:
            _post_checks(p, a, tobj, pk, before, after, res, report, conn)
            res.ok()
            _mark_policies(p, before, after, report)
        for other in HTTP_ROLES:
            if other in a.roles:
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
        r, before, after = invoke_case("consultant", given, pk)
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
            r, before, after = invoke_case("consultant", given, pk)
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
            g = _merge({**positives[0], f"{a.object}.{rel.name}": [inner]}, outer)
            if g is None:
                continue
            given, pk = prepare(g, pre_true)
            if given is None:
                continue
            r, before, after = invoke_case("consultant", given, pk)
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
            if t.get("when") is None or rules.holds(p, t["when"], (obj.name, _pk(subject)), {}, conn) is True:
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

    def keep(except_id=None):
        return [(v, False) for cid, v in own if cid != except_id]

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
