"""合入门禁的 AA、IA 采集与分档（白皮书 7.3、第 8 章；工单 04）。B 类：不含业务内容。

采集：从 OpenAPI（接口）、处理函数注册表（处理函数）、数据库结构（表、列）确定性采集节点，
按命名约定（实现设计 5.2）推出实现边：业务活动 → 接口（operationId = 活动 ID 的名称部分）、处理函数；
查询类逻辑工具 → 接口；业务对象 → 表；成员 → 列；关联 → 外键列；留存的业务事实 → 表。采集结果不由开发者提交，上次的结果存在本地 var/gate/。
分档：拦截、自动（照实记录节点变化）。没有业务元素对应的接口、表、列要在 config/technical.yaml 中写明原因（unexplained）。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import psycopg

from server.projection import Projection

ROOT = Path(__file__).resolve().parents[2]
COMMON = {"id", "created_at", "updated_at", "updated_by", "row_version", "model_version", "status"}


@dataclass(frozen=True)
class Finding:
    tier: str  # block / auto
    text: str


def _db(db_url):
    with psycopg.connect(db_url) as c:
        rows = c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'").fetchall()
        keys = c.execute("""SELECT k.conrelid::regclass::text, a.attname, k.confrelid::regclass::text FROM pg_constraint k
                            CROSS JOIN unnest(k.conkey) n JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = n
                            WHERE k.contype = 'f' AND k.connamespace = 'public'::regnamespace""").fetchall()
    out = {}
    for t, col in rows:
        out.setdefault(t, []).append(col)
    return {t: sorted(cols) for t, cols in out.items()}, sorted({f"{t}.{col} -> {other}" for t, col, other in keys})


def collect(p: Projection, openapi: dict, handler_ids: list[str], db_url: str) -> dict:
    interfaces, takes = {}, {}
    for path, ops in openapi.get("paths", {}).items():
        for method, op in ops.items():
            if "operationId" in op:
                interfaces[op["operationId"]] = f"{method.upper()} {path}"
                takes[op["operationId"]] = sorted(x["name"] for x in op.get("parameters", []) if x["in"] in ("path", "query"))
    tables, keys = _db(db_url)
    edges = {}
    for aid in sorted(p.activities()):
        e = []
        name = aid.rpartition(".")[2]
        if name in interfaces:
            e.append(f"interface:{name}")
        if aid in handler_ids:
            e.append(f"handler:{aid}")
        if e:
            edges[aid] = e
    for t in p.tools():
        if (name := t["id"].rpartition(".")[2]) in interfaces:
            edges[t["id"]] = [f"interface:{name}"]
    for f in p.facts().values():
        if f.retained and f.retained["table"] in tables:
            edges[f.ref] = [f"table:{f.retained['table']}"]
    for oname, o in sorted(p.objects().items()):
        if o.table in tables:
            edges[oname] = [f"table:{o.table}"]
        for r in o.relations.values():
            other = p.object(r.object).table
            key = f"{other}.{r.column} -> {o.table}" if r.many or r.inverse else f"{o.table}.{r.column} -> {other}"
            if key in keys:
                edges[f"{oname}.{r.name}"] = [f"key:{key}"]
        for mname, m in o.members.items():
            t, col = (m.list["table"], m.list["column"]) if m.list else (o.table, m.column)
            if col in tables.get(t, []):
                edges[f"{oname}.{mname}"] = [f"column:{t}.{col}"]
    return {"interfaces": interfaces, "parameters": takes, "keys": keys, "handlers": sorted(handler_ids), "tables": tables, "edges": edges}


def _nodes(c):
    if c is None:
        return set()
    return ({f"interface:{k}" for k in c["interfaces"]} | {f"handler:{h}" for h in c["handlers"]}
            | {f"key:{k}" for k in c.get("keys", [])} | {f"table:{t}" for t in c["tables"]} | {f"column:{t}.{col}" for t, cols in c["tables"].items() for col in cols})


def _meaningful_columns(p: Projection):
    """在 BA-L1 中有含义的 (表, 列)：成员、关联外键、列表子表、留存事实表。"""
    out, tables = set(), set()
    for o in p.objects().values():
        tables.add(o.table)
        for m in o.members.values():
            if m.list:
                tables.add(m.list["table"])
                out |= {(m.list["table"], m.list["fk"]), (m.list["table"], m.list["column"])}
            elif m.column:
                out.add((o.table, m.column))
        for r in o.relations.values():
            other = p.object(r.object).table
            out.add((other if r.many or r.inverse else o.table, r.column))
    for f in p.facts().values():
        if f.retained:
            tables.add(f.retained["table"])
    return out, tables


def classify(cur: dict, base: dict | None, p: Projection) -> list[Finding]:
    out = []
    # 拦截：实现边指向不存在的元素
    for h in cur["handlers"]:
        if h not in p.activities():
            out.append(Finding("block", f"实现边指向不存在的元素：处理函数注册了 {h}，投影中没有这个业务活动"))
    if base is not None:
        # 拦截：业务活动失去实现（页面执行的失去接口，后台执行的失去处理函数）
        for aid, was in base["edges"].items():
            if aid not in p.activities():
                continue
            now = cur["edges"].get(aid, [])
            needs = "interface" if any(x.startswith("interface") for x in was) else "handler"
            if any(x.startswith(needs) for x in was) and not any(x.startswith(needs) for x in now):
                out.append(Finding("block", f"业务活动 {aid} 失去{'接口' if needs == 'interface' else '处理函数'}实现"))
    # 自动：节点变化照实记录
    now, was = _nodes(cur), _nodes(base)
    out += [Finding("auto", f"+ {n}") for n in sorted(now - was)] + [Finding("auto", f"- {n}") for n in sorted(was - now)]
    return out


def executors(p: Projection, grants, released) -> list[str]:
    """已上线活动的执行方式与授权表一致：人工的有角色能执行；AI、系统执行的列在允许系统执行的活动中。"""
    out = []
    for aid in sorted(released):
        if p.activity(aid).executor == "human":
            if not any(grants.allows((r,), grants.activity(aid)) for r in grants.roles):
                out.append(f"人工活动 {aid} 没有角色能执行")
        elif aid not in grants.system:
            out.append(f"{aid} 由 AI 或系统执行，没有列在允许系统执行的活动中")
    return out


def unexplained(cur: dict, listed: dict, p: Projection) -> list[str]:
    """没有业务元素对应的接口、表、列，逐个要在 config/technical.yaml 中写明原因；模型中的关联、查询要有对应的实现。

    已经有业务元素对应的、代码中已没有的，要从登记中删掉。"""
    names = {i.rpartition(".")[2] for i in [*p.activities(), *(t["id"] for t in p.tools())]}
    meaningful, tables = _meaningful_columns(p)
    kinds = {"interfaces": ("接口", {i for i in cur["interfaces"] if i not in names}),
             "tables": ("表", set(cur["tables"]) - tables),
             "columns": ("列", {f"{t}.{c}" for t in tables & set(cur["tables"]) for c in cur["tables"][t] if c not in COMMON and (t, c) not in meaningful})}
    out = []
    for key, (kind, found) in kinds.items():
        said = listed.get(key) or {}
        out += [f"{kind} {x} 没有对应的业务元素，没有写原因" for x in sorted(found - said.keys())]
        out += [f"{kind} {x} 已有对应的业务元素，或代码中已没有，从登记中删掉" for x in sorted(said.keys() - found)]
        out += [f"{kind} {x} 没有写原因" for x in sorted(found & said.keys()) if not said[x]]
    out += [f"查询 {t['name']} 没有对应的接口 {t['id'].rpartition('.')[2]}" for t in p.tools() if t["id"] not in cur["edges"]]
    out += [f"关联 {o.name}.{r.name} 没有对应的外键（列 {r.column}）" for o in p.objects().values() for r in o.relations.values()
            if o.table in cur["tables"] and f"{o.name}.{r.name}" not in cur["edges"]]
    return out


def queries(cur: dict, views: dict, p: Projection) -> list[str]:
    """模型中的查询（所需信息、返回内容）与代码中登记的一致；每项所需信息对应接口的一个参数，或由查询自己处理。views：名称 -> 登记的查询。"""
    out = [f"查询 {t['name']} 没有登记" for t in p.tools() if t["name"] not in views]
    for v in views.values():
        need, takes = {n["name"] for n in v.tool["needs"]}, set(cur["parameters"].get(v.operation, []))
        for what, model, code in (("所需信息", need, set(v.schema["properties"])), ("返回内容", {r["name"] for r in v.tool["returns"]}, set(v.returns)),
                                  ("所需信息的去处", need, {*v.maps, *v.own})):
            if model != code:
                out.append(f"查询 {v.name} 的{what}与模型不一致：{'、'.join(sorted(model ^ code))}")
        out += [f"查询 {v.name} 的“{n}”既对应接口参数又由查询处理" for n in sorted({*v.maps} & {*v.own})]
        out += [f"查询 {v.name} 的“{n}”对应的参数 {x} 不在接口 {v.operation} 中" for n, x in v.maps.items() if x not in takes]
    return out


def untestable(results: dict, listed: dict, p: Projection, released: set[str], root: Path = ROOT) -> list[str]:
    """基于模型的测试测不到的元素，逐个要在 config/untestable.yaml 中交代，返回要拦下的说明。

    tests：由这些测试覆盖，测试须存在；later：本发布没有，写原因——对应的业务活动一旦有了处理函数就不再成立。
    已能测到或模型中已没有的，交代要删掉。"""
    out = []
    found = {k for k, v in results.items() if v["status"] == "untestable"}
    acts = p.activities()
    leads_to = {x["id"]: x["then"] for x in p.policies()} 
    for c in p.constraints():  # 作用于几个活动的：其中有一个已有处理函数就算
        if leads_to.get(c["id"]) not in released:
            leads_to[c["id"]] = c.get("applies_to")
    for k in sorted(found - listed.keys()):
        out.append(f"{k}：无法测试，没有交代由哪项测试覆盖")
    for k in sorted(listed.keys() - found):
        out.append(f"{k}：已能测到或已不在模型中，从交代中删掉")
    for k in sorted(found & listed.keys()):
        tests, later = listed[k].get("tests"), listed[k].get("later")
        if tests:
            out += [f"{k}：覆盖它的测试不存在：{t}" for t in tests if not _has_test(root, t)]
        elif later:
            act = k if k in acts else leads_to.get(k)
            if act in released:
                out.append(f"{k}：{act} 已有处理函数，不能再写“本发布没有”")
        else:
            out.append(f"{k}：没有写覆盖它的测试（tests）或本发布没有的原因（later）")
    return out


def _has_test(root: Path, node: str) -> bool:
    file, _, name = node.partition("::")
    f = root / file
    return f.is_file() and f"def {name}(" in f.read_text(encoding="utf-8")


def unwritten(results: dict, listed: dict, root: Path = ROOT) -> list[str]:
    """后置结果中声明写入、而基于模型的测试没有写到的，逐个要在 config/unwritten.yaml 中交代，返回要拦下的说明。

    每个业务活动下是几条：writes 列出成员；tests 是覆盖它们的测试，须存在；later 写还没做的原因和排期。"""
    out = []
    found = {k: set(v["unwritten"]) for k, v in results.items() if v.get("unwritten")}
    for k in sorted(found.keys() | listed.keys()):
        said: set[str] = set()
        for x in listed.get(k) or []:
            said |= set(x["writes"])
            if not x.get("tests") and not x.get("later"):
                out.append(f"{k}：{'、'.join(x['writes'])} 没有写覆盖它的测试（tests）或还没做的原因（later）")
            out += [f"{k}：覆盖它的测试不存在：{t}" for t in x.get("tests") or [] if not _has_test(root, t)]
        have = found.get(k, set())
        out += [f"{k}：声明写入“{n}”，测试没有写到，也没有交代" for n in sorted(have - said)]
        out += [f"{k}：“{n}”已能测到或模型不再声明，从交代中删掉" for n in sorted(said - have)]
    return out
