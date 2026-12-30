"""投影中的语义服务索引（Q-245；projection.md 第 2 节）：把 BA-L1 的元素按元模型写成节点与边。

节点：编号 -> 类别、名称、别名、所属、各说明字段、取值（编号 -> 名称）、出处编号。记录属性与状态是所属对象的成员节点，
编号为“对象 ID/成员编号”，与界面标签同一套编号。术语节点的定义取自 GLOSSARY.md（唯一定义处）。
边：起点、关系类别、字段名、反向标签、终点。成员归一、反向关系、去重都在这里完成，运行时只查询。
不收发布范围：本次发布能否使用由运行时按是否注册了处理函数判断。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expr as X  # noqa: E402

METAMODEL = Path(__file__).resolve().parent / "metamodel.yaml"

# 编号前缀 -> 类别
KIND = {"ctx": "业务范围", "vs": "价值流", "flow": "业务流", "cap": "业务能力", "obj": "业务对象", "fact": "业务事实",
        "rel": "对象关系", "act": "业务活动", "evt": "事件", "rule": "规则", "pol": "策略", "scn": "决策场景",
        "plan": "方案", "term": "业务术语", "ext": "扩展点", "tool": "逻辑工具"}
# 编号前缀 -> 元模型的节点；规则按 use 分为四种
NODE = {"ctx": "context", "vs": "value_stream", "flow": "flow", "cap": "capability", "obj": "object", "fact": "fact",
        "act": "activity", "evt": "event", "pol": "policy", "scn": "scene", "plan": "plan", "term": "term",
        "ext": "extension", "tool": "logical_tool"}
RULE_NODE = {"constraint": "constraint_rule", "calculation": "calculation_rule", "recognize": "recognize_rule", "enable": "enable_rule"}
# 从终点看这条关系的说法：关系只写在起点，另一端由此展示
INVERSE = {"context_of": "所在的范围", "flows": "所属价值流", "activities": "所在的业务流", "main_object": "以它为主对象的业务流",
           "members": "所属对象", "identity": "用于标识", "capability": "包括的活动", "grants": "拥有它的系统角色", "permits": "调用它需要的权限点", "activity_interface": "它实现的活动",
           "offers": "可以操作的页面", "entered_with": "用它进入的页面",
           "confirmed_by": "由它确认", "acts_on": "作用于它的活动", "reads": "参考它的活动", "creates": "创建它的活动",
           "writes": "写入它的活动", "removes": "删除它的活动", "transitions": "引起转换的活动", "emits": "产生它的活动",
           "trigger": "由它触发", "then": "发起它的策略", "constrains": "对它的约束", "protects": "保护它的规则",
           "enforced_by": "由它执行检查", "calculates": "对它的计算规则", "of": "它的业务事实", "basis": "以它为依据",
           "rejudge_on": "由它引起重新判定", "serves": "用到的扩展点", "implements_rule": "落实它的扩展点", "maps_to": "对应的术语",
           "refers": "被条件引用", "plans": "所属场景", "about": "针对它的场景", "recognizes": "识别它的规则", "enables": "启用它的规则",
           "chosen_by": "由它选定", "handles": "办理时执行它的方案", "queries": "返回它的查询"}
OBJECT_RELATIONS = ("composition", "reference", "association")
# 关系列表中用键写明终点的
TARGET_KEY = {"emits": "event", "activities": "activity"}
EXPR_FIELDS = ("check", "expr", "pre_check", "when_check")
TEXT_FIELDS = ("condition", "definition", "pre", "when")  # 其中写“对象名.成员名”的也算条件引用
# 不进“说明字段”的键：结构另有表示
STRUCTURAL = {"id", "name", "status", "refs", "aliases", "attributes", "states", "plans", "values", "extension_points",
              "retired_keys", "_keys", "_type", "_file"}


def glossary(text: str) -> dict[str, str]:
    """GLOSSARY.md：“**术语**:” 下一段为定义（到空行为止）。"""
    return {m.group(1).strip(): m.group(2).strip()
            for m in re.finditer(r"^\*\*(.+?)\*\*[:：]\s*\n(.+?)(?:\n\s*\n|\Z)", text, flags=re.S | re.M)}


def _definition(text: str) -> tuple[str, list[str]]:
    """定义中单独一行的“出处：…”取出来，作为术语的出处（Q-334）。"""
    refs = re.search(r"^出处：(.+)$", text, flags=re.M)
    return re.sub(r"\n?^出处：.+$", "", text, flags=re.M).strip(), re.findall(r"[\w-]+", refs[1]) if refs else []


def _values(vs) -> dict[str, str]:
    """取值：带编号的写成 编号 -> 名称；只有名称的，编号即名称。"""
    out = {}
    for v in vs or []:
        if isinstance(v, dict):
            out[str(v.get("key", v.get("name")))] = v.get("name", v.get("key"))
        else:
            out[str(v)] = str(v)
    return out


def _node(e: dict, kind: str, owner: str | None = None, refs: list | None = None) -> dict:
    """refs：成员没有写自己的出处时，用所属元素的（元模型）。"""
    n = {"kind": kind, "name": e.get("name", ""), "aliases": [], "owner": owner,
         "fields": {k: v for k, v in e.items() if k not in STRUCTURAL and v not in (None, "", [], {})},
         "refs": list(e.get("refs") or refs or [])}
    if e.get("values"):
        n["values"] = _values(e["values"])
    return n


def _at(e: dict, path: str) -> list:
    """关系写在元素的哪个键（“post.writes”这类写作路径），取出终点列表。"""
    v = e
    for k in path.split("."):
        v = v.get(k) if isinstance(v, dict) else None
    return v if isinstance(v, list) else [] if v is None else [v]


def _executors() -> dict[str, str]:
    """执行方式的取值 -> 名称。"""
    enum = yaml.safe_load(METAMODEL.read_text(encoding="utf-8"))["nodes"]["activity"]["fields"]["executor"]["enum"]
    return {k: v["name"] for k, v in enum.items()}


def relations() -> list[dict]:
    return yaml.safe_load(METAMODEL.read_text(encoding="utf-8"))["relations"]


def build(els: dict[str, dict], glossary_text: str = "", maps: list[dict] | None = None, access: dict | None = None,
          pages: list[dict] | None = None) -> dict:
    """边按元模型的关系总表生成，类别取关系名称。maps：方案 → 逻辑工具；逻辑工具由业务活动一对一推出（Q-165），换算成方案 → 业务活动。
    access：系统的授权表（config/permissions.yaml），写成系统角色 → 权限点 → 接口，供查询哪些角色能做某件事（Q-298）。
    pages：前端的页面（model/pages.py），写成页面 → 业务活动、页面 → 权限点，供查询在哪里做某件事（Q-340）。"""
    defs = glossary(glossary_text)
    rels = relations()
    rel_name = {r["key"]: r["name"] for r in rels}
    nodes: dict[str, dict] = {}
    node_of: dict[str, str] = {}  # 编号 -> 元模型的节点
    todo: list[tuple[str, dict]] = []
    executors = _executors()
    for i, e in els.items():
        head = i.split(".")[0]
        kind = KIND.get(head, "其他")
        nodes[i] = _node(e, kind)
        node_of[i] = RULE_NODE.get(e.get("use") or "constraint", "") if head == "rule" else NODE.get(head, "")
        todo.append((i, e))
        if e.get("executor"):
            nodes[i]["fields"]["executor"] = executors[e["executor"]]
        if kind == "业务术语" and e.get("definition") == "GLOSSARY.md":
            nodes[i]["fields"]["definition"], where = _definition(defs.get(e["name"], ""))
            nodes[i]["refs"] += [r for r in where if r not in nodes[i]["refs"]]
        for a in e.get("attributes") or []:
            m = f"{i}/{a['key']}"
            nodes[m], node_of[m] = _node(a, "记录属性", owner=i, refs=e.get("refs")), "attribute"
            todo.append((m, a))
        st = e.get("states")
        if st:
            m = f"{i}/{st.get('key', 'status')}"
            nodes[m] = _node({"name": "状态", **{k: v for k, v in st.items() if k != "key"}}, "状态", owner=i, refs=e.get("refs"))
            node_of[m] = "state"
            todo.append((m, st))
        for p in e.get("plans") or []:
            nodes[p["id"]], node_of[p["id"]] = _node(p, "方案", owner=i, refs=e.get("refs")), "plan"
            todo.append((p["id"], p))
        for x in e.get("extension_points") or []:  # 扩展点：所属对象的成员节点，编号是自己的 ext.*
            if x.get("status", "active") == "active":
                nodes[x["id"]], node_of[x["id"]] = _node(x, "扩展点", owner=i, refs=e.get("refs")), "extension"
                todo.append((x["id"], x))
    # 别名：术语自己的别名；术语对应的元素以术语名和术语的别名为别名
    for i, e in els.items():
        if nodes[i]["kind"] != "业务术语":
            continue
        nodes[i]["aliases"] += list(e.get("aliases") or [])
        target = e.get("maps_to")
        if isinstance(target, str) and target in nodes:
            for a in [e["name"], *(e.get("aliases") or [])]:
                if a not in nodes[target]["aliases"]:
                    nodes[target]["aliases"].append(a)
    edges: list[list] = []
    seen: set[tuple] = set()
    dangling: list[list] = []

    def add(src, key, dst, field=None, inverse=None):
        e = (src, rel_name[key], field or key, inverse or INVERSE[key], dst)
        if dst in nodes and src in nodes and src != dst and e not in seen:
            seen.add(e)
            edges.append(list(e))

    members = _member_names(els, nodes)
    names = sorted({o for o, _ in members}, key=len, reverse=True)
    mention = re.compile("(" + "|".join(map(re.escape, names)) + r")\.([^\s，。；、=（）()<>]+)") if names else None

    def refer(src, e):
        """条件和口径引用的数据：取受限表达式中的引用，没有表达式的取文字中的“对象名.成员名”。"""
        found = [members.get(_split(ref)) for f in EXPR_FIELDS if e.get(f) is not None for ref, _ in X.refs(e[f])]
        if mention:
            text = " ".join(str(e[k]) for k in TEXT_FIELDS if isinstance(e.get(k), str))
            found += [members.get((m.group(1), m.group(2))) for m in mention.finditer(text)]
        for t in found:
            if t:
                add(src, "refers", t)

    contexts = {i.split(".")[1]: i for i in els if i.startswith("ctx.")}
    for i, e in todo:
        kind, owner = node_of[i], nodes[i]["owner"]
        for r in rels:
            at = r.get("at")
            if at is None or kind not in r["from"] or r["key"] in (*OBJECT_RELATIONS, "members", "handles"):
                continue
            for t in _at(e, at):
                if isinstance(t, dict):
                    t = t.get(TARGET_KEY.get(r["key"], "id"))
                if not isinstance(t, str):
                    continue
                dst = t if t in nodes else members.get(_split(t)) if "." in t else members.get((nodes[i]["name"], t))
                if dst is None and "/" in t:  # 对象编号/状态名称
                    dst = members.get((nodes.get(t.partition("/")[0], {}).get("name", ""), "状态"))
                if dst:
                    add(i, r["key"], dst)
                elif re.fullmatch(r"[a-z]+\.[a-z_]+\.[a-z0-9_]+", t) and [i, at, t] not in dangling:
                    dangling.append([i, at, t])  # 指向不在索引中的元素（已弃用或删除）
        if owner and kind in ("attribute", "state", "extension"):
            add(owner, "members", i)
        if kind == "state":
            for t in e.get("transitions") or []:
                add(t["by"], "transitions", i)
        if kind and kind != "attribute":
            refer(i, e)
        for t in _at(e, "post.emits") + _at(e, "transitions"):  # 产生事件的条件、状态转换的条件
            if isinstance(t, dict):
                refer(i, t)
        if nodes[i]["kind"] == "对象关系":  # 起点对象 -> 终点对象，字段为关系编号
            add(e["from"], e.get("kind") if e.get("kind") in OBJECT_RELATIONS else "association", e["to"], i, e["name"])
        if not owner and i.count(".") == 2 and (c := contexts.get(i.split(".")[1])):
            add(c, "context_of", i)
    for m in maps or []:
        for t in m["to"] if isinstance(m["to"], list) else [m["to"]]:
            add(m["from"], "handles", "act." + t.split(".", 1)[1])
    acts = {i.rpartition(".")[2]: i for i in els if i.startswith("act.")}
    for code, x in (access or {}).get("permissions", {}).items():
        nodes[f"permission:{code}"] = _node({"name": x["name"], "code": code}, "权限点")
        for op in x.get("interfaces") or []:
            nodes[f"interface:{op}"] = _node({"name": op}, "接口")
            add(f"permission:{code}", "permits", f"interface:{op}")
            if op in acts:
                add(acts[op], "activity_interface", f"interface:{op}")
    for key, x in (access or {}).get("roles", {}).items():
        nodes[f"system_role:{key}"] = _node({"name": x["name"], "code": key}, "系统角色")
        for code in x["permissions"]:
            add(f"system_role:{key}", "grants", f"permission:{code}")
    for x in pages or []:
        i = f"page:{x['address']}"
        nodes[i] = _node({"name": x["name"], "address": x["address"], "menu": x.get("menu")}, "页面")
        add(i, "entered_with", f"permission:{x['needs']}")
        for a in x["activities"]:
            add(i, "offers", a)
    return {"nodes": dict(sorted(nodes.items())), "edges": sorted(edges), "dangling": sorted(dangling)}


def _split(ref: str) -> tuple[str, str]:
    o, _, m = ref.partition(".")
    return o.strip(), m.strip()


def _member_names(els, nodes) -> dict[tuple[str, str], str]:
    """(对象名, 成员名) -> 节点编号：记录属性、状态、业务事实，及经关系到达的对象（表达式写“对象.关联对象”）。"""
    out: dict[tuple[str, str], str] = {}
    for i, n in nodes.items():
        if n["kind"] in ("记录属性", "状态") and n["owner"]:
            out[(nodes[n["owner"]]["name"], n["name"])] = i
    for i, e in els.items():
        if nodes[i]["kind"] == "业务事实" and e.get("of") in nodes:
            owner = nodes[e["of"]]
            out[(owner["name"], e["name"])] = i
        if nodes[i]["kind"] == "对象关系" and e.get("from") in nodes and e.get("to") in nodes:
            a, b = nodes[e["from"]]["name"], nodes[e["to"]]["name"]
            out.setdefault((a, b), e["to"])
            out.setdefault((b, a), e["from"])
            out.setdefault((a, e["name"]), e["to"])
    return out
