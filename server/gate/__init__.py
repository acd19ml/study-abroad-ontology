"""合入门禁的 AA、IA 采集与分档（白皮书 7.3、第 8 章；工单 04）。B 类：不含业务内容。

采集：从 OpenAPI（接口）、处理函数注册表（处理函数）、数据库结构（表、列）确定性采集节点，
按命名约定（实现设计 5.2）推出实现边：业务活动 → 接口（operationId = 活动 ID 的名称部分）、处理函数；
业务对象 → 表；成员 → 列。采集结果不由开发者提交，上次的结果存在本地 var/gate/。
分档：拦截、提示（remind）、自动（照实记录节点变化）。提示只报相对上次新出现的项。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import psycopg

from server.projection import Projection

ROOT = Path(__file__).resolve().parents[2]
COMMON = {"id", "created_at", "updated_at", "updated_by", "row_version", "model_version", "status"}
# 模型之外的平台表（实现设计 1.3、1.2）：不要求在 BA-L1 中有含义
PLATFORM_TABLES = {"schema_migrations", "app_user", "user_session", "stored_file", "task", "control_draft", "run",
                   "run_feedback", "run_access", "site_snapshot", "conversation", "conversation_message", "idempotency_key", "event"}
HTTP_ROLES = {"consultant", "operator"}


@dataclass(frozen=True)
class Finding:
    tier: str  # block / remind / auto
    text: str


def _db(db_url):
    with psycopg.connect(db_url) as c:
        rows = c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'").fetchall()
    out = {}
    for t, col in rows:
        out.setdefault(t, []).append(col)
    return {t: sorted(cols) for t, cols in out.items()}


def collect(p: Projection, openapi: dict, handler_ids: list[str], db_url: str) -> dict:
    interfaces = {}
    for path, ops in openapi.get("paths", {}).items():
        for method, op in ops.items():
            if "operationId" in op:
                interfaces[op["operationId"]] = f"{method.upper()} {path}"
    tables = _db(db_url)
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
    for oname, o in sorted(p.objects().items()):
        if o.table in tables:
            edges[oname] = [f"table:{o.table}"]
        for mname, m in o.members.items():
            t, col = (m.list["table"], m.list["column"]) if m.list else (o.table, m.column)
            if col in tables.get(t, []):
                edges[f"{oname}.{mname}"] = [f"column:{t}.{col}"]
    return {"interfaces": interfaces, "handlers": sorted(handler_ids), "tables": tables, "edges": edges}


def _nodes(c):
    if c is None:
        return set()
    return ({f"interface:{k}" for k in c["interfaces"]} | {f"handler:{h}" for h in c["handlers"]}
            | {f"table:{t}" for t in c["tables"]} | {f"column:{t}.{col}" for t, cols in c["tables"].items() for col in cols})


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
            needs = "interface" if set(p.activity(aid).roles) & HTTP_ROLES else "handler"
            if any(x.startswith(needs) for x in was) and not any(x.startswith(needs) for x in now):
                out.append(Finding("block", f"业务活动 {aid} 失去{'接口' if needs == 'interface' else '处理函数'}实现"))
        # 提示：新接口没有实现边；新表、新列在 BA-L1 中找不到含义
        names = {aid.rpartition(".")[2] for aid in p.activities()}
        for op in sorted(set(cur["interfaces"]) - set(base["interfaces"])):
            if op not in names:
                out.append(Finding("remind", f"新接口 {op}（{cur['interfaces'][op]}）没有实现边"))
        meaningful, model_tables = _meaningful_columns(p)
        for t in sorted(set(cur["tables"]) - set(base["tables"])):
            if t not in model_tables and t not in PLATFORM_TABLES:
                out.append(Finding("remind", f"新表 {t} 在 BA-L1 中找不到含义"))
        for t, cols in sorted(cur["tables"].items()):
            if t not in model_tables:
                continue
            for col in sorted(set(cols) - set(base["tables"].get(t, []))):
                if col not in COMMON and (t, col) not in meaningful:
                    out.append(Finding("remind", f"新增列 {t}.{col} 在 BA-L1 中找不到含义"))
    # 自动：节点变化照实记录
    now, was = _nodes(cur), _nodes(base)
    out += [Finding("auto", f"+ {n}") for n in sorted(now - was)] + [Finding("auto", f"- {n}") for n in sorted(was - now)]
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
