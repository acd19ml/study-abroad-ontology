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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expr as X  # noqa: E402

# 编号前缀 -> 元模型类别
KIND = {"ctx": "限界上下文", "vs": "价值流", "flow": "业务流", "cap": "业务能力", "obj": "业务对象", "fact": "业务事实",
        "rel": "对象关系", "act": "业务活动", "evt": "事件", "rule": "规则", "pol": "策略", "scn": "决策场景",
        "plan": "方案", "role": "角色", "term": "业务术语", "ext": "扩展点"}
REL_KIND = {"composition": "组合", "reference": "引用", "association": "关联"}
# 字段 -> 关系类别（展开时按类别取边）
FIELD_KIND = {"applies_to": "约束", "trigger": "触发", "then": "触发", "emits": "触发", "rejudge_on": "触发", "via_tool": "触发",
              "of": "所属", "flow": "所属", "capability": "所属", "value_stream": "所属", "main_object": "所属", "acts_on": "所属",
              "inputs": "输入输出", "outputs": "输入输出", "by": "状态转换", "maps_to": "术语",
              "role": "角色", "confirmed_by": "角色", "chosen_by": "角色", "recorded_by": "角色", "initiated_by": "角色",
              "plans": "包含", "activities": "包含", "flows": "包含", "start": "状态", "end": "状态"}
# 被指向端看到的反向标签（白皮书 5.3，C35：关系只写一端，另一端由此展示）
INVERSE = {"capability": "所属能力", "inputs": "输入", "outputs": "输出", "main_object": "主对象", "trigger": "触发条件",
           "then": "执行", "rejudge_on": "据此重新判定", "applies_to": "约束", "recorded_by": "录入角色", "acts_on": "作用对象",
           "chosen_by": "选定角色", "initiated_by": "发起角色", "maps_to": "对应术语", "of": "所属对象", "by": "引起状态转换",
           "emits": "产生", "role": "执行角色", "confirmed_by": "确认角色", "activities": "包含", "flows": "包含",
           "value_stream": "所属价值流", "flow": "所属业务流", "plans": "包含", "via_tool": "选定后执行",
           "serves": "使用的扩展点", "条件": "被条件引用", "pre_check": "被前置条件引用", "check": "被规则引用", "expr": "被口径引用", "when_check": "被条件引用"}
EXPR_FIELDS = ("check", "expr", "pre_check", "when_check")
TEXT_FIELDS = ("description", "meaning", "condition", "result", "boundary", "rule", "pre", "when", "note", "scope", "effect")
# 不进“说明字段”的键：结构另有表示
STRUCTURAL = {"id", "name", "status", "refs", "aliases", "attributes", "states", "plans", "values", "extension_points",
              "retired_keys", "_keys", "_type", "_file"}


def glossary(text: str) -> dict[str, str]:
    """GLOSSARY.md：“**术语**:” 下一段为定义（到空行为止）。"""
    return {m.group(1).strip(): m.group(2).strip()
            for m in re.finditer(r"^\*\*(.+?)\*\*[:：]\s*\n(.+?)(?:\n\s*\n|\Z)", text, flags=re.S | re.M)}


def _values(vs) -> dict[str, str]:
    """取值：带编号的写成 编号 -> 名称；只有名称的，编号即名称。"""
    out = {}
    for v in vs or []:
        if isinstance(v, dict):
            out[str(v.get("key", v.get("name")))] = v.get("name", v.get("key"))
        else:
            out[str(v)] = str(v)
    return out


def _node(e: dict, kind: str, owner: str | None = None) -> dict:
    n = {"kind": kind, "name": e.get("name", ""), "aliases": [], "owner": owner,
         "fields": {k: v for k, v in e.items() if k not in STRUCTURAL and v not in (None, "", [], {})},
         "refs": list(e.get("refs") or [])}
    if e.get("values"):
        n["values"] = _values(e["values"])
    return n


def build(els: dict[str, dict], glossary_text: str = "", maps: list[dict] | None = None) -> dict:
    """maps：BA-L2 → BA-L3 映射边（方案 → 逻辑工具）；逻辑工具由业务活动一对一推出（Q-165），换算成方案 → 业务活动。"""
    defs = glossary(glossary_text)
    nodes: dict[str, dict] = {}
    for i, e in els.items():
        kind = KIND.get(i.split(".")[0], "其他")
        nodes[i] = _node(e, kind)
        if kind == "业务术语" and e.get("definition") == "GLOSSARY.md":
            nodes[i]["fields"]["definition"] = defs.get(e["name"], "")
        for a in e.get("attributes") or []:
            nodes[f"{i}/{a['key']}"] = _node(a, "记录属性", owner=i)
        st = e.get("states")
        if st:
            s = _node({"name": "状态", **{k: v for k, v in st.items() if k != "key"}}, "状态", owner=i)
            nodes[f"{i}/{st.get('key', 'status')}"] = s
        for p in e.get("plans") or []:
            nodes[p["id"]] = _node(p, "方案", owner=i)
        for x in e.get("extension_points") or []:  # 扩展点：所属对象的成员节点，编号是自己的 ext.*
            if x.get("status", "active") == "active":
                nodes[x["id"]] = _node(x, "扩展点", owner=i)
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

    def add(src, kind, field, inverse, dst):
        e = [src, kind, field, inverse, dst]
        if dst in nodes and src in nodes and e not in edges:
            edges.append(e)

    dangling: list[list] = []
    ids = set(nodes)
    members = _member_names(els, nodes)

    def walk(src, v, field):
        if isinstance(v, str):
            if v in ids:
                if v != src:
                    add(src, FIELD_KIND.get(field, "引用"), field, INVERSE.get(field, "被引用"), v)
            elif re.fullmatch(r"[a-z]+\.[a-z_]+\.[a-z0-9_]+", v) and [src, field, v] not in dangling:
                dangling.append([src, field, v])  # 指向不在索引中的元素（已弃用或删除）
        elif isinstance(v, list):
            for x in v:
                walk(src, x, field)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(src, x, k)

    names = sorted({o for o, _ in members}, key=len, reverse=True)
    mention = re.compile("(" + "|".join(map(re.escape, names)) + r")\.([^\s，。；、=（）()<>]+)") if names else None
    for i, e in els.items():
        kind = nodes[i]["kind"]
        if kind == "对象关系":  # 关系：起点对象 -> 终点对象，字段为关系编号
            add(e["from"], REL_KIND.get(e.get("kind"), "关联"), i, e["name"], e["to"])
            continue
        for k, v in e.items():
            if k not in ("id", "refs", "attributes", "plans", "states", "extension_points") and k not in EXPR_FIELDS:
                walk(i, v, k)
        for p in e.get("plans") or []:
            add(i, "包含", "plans", INVERSE["plans"], p["id"])
        for x in e.get("extension_points") or []:
            if x["id"] in nodes:
                for k, v in x.items():
                    if k not in ("id", "refs"):
                        walk(x["id"], v, k)
        for t in (e.get("states") or {}).get("transitions") or []:  # 状态转换：引起转换的活动 -> 状态
            st = f"{i}/{e['states'].get('key', 'status')}"
            if t.get("by") in ids:
                add(t["by"], "状态转换", "by", INVERSE["by"], st)
            for ref, _ in X.refs(t.get("when_check")) if t.get("when_check") else []:
                if members.get(_split(ref)):
                    add(st, "条件引用", "when_check", INVERSE["when_check"], members[_split(ref)])
        for f in EXPR_FIELDS:  # 受限表达式中引用的成员与事实
            if e.get(f) is not None:
                for ref, _ in X.refs(e[f]):
                    target = members.get(_split(ref))
                    if target and target != i:
                        add(i, "条件引用", f, INVERSE[f], target)
        if mention:  # 条件、口径文字中的“对象名.成员名”
            text = " ".join(str(e[k]) for k in TEXT_FIELDS if isinstance(e.get(k), str))
            for m in mention.finditer(text):
                target = members.get((m.group(1), m.group(2)))
                if target and target != i and not any(x[0] == i and x[1] == "条件引用" and x[4] == target for x in edges):
                    add(i, "条件引用", "条件", INVERSE["条件"], target)
    for m in maps or []:
        if m.get("kind") == "plan_tool":
            for t in m["to"] if isinstance(m["to"], list) else [m["to"]]:
                add(m["from"], FIELD_KIND["via_tool"], "via_tool", INVERSE["via_tool"], "act." + t.split(".", 1)[1])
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
            if owner["kind"] == "业务对象":
                out[(owner["name"], e["name"])] = i
            else:  # 关系上的事实：挂到关系两端
                for end in ("from", "to"):
                    o = els[e["of"]].get(end)
                    if o in nodes:
                        out.setdefault((nodes[o]["name"], e["name"]), i)
        if nodes[i]["kind"] == "对象关系" and e.get("from") in nodes and e.get("to") in nodes:
            a, b = nodes[e["from"]]["name"], nodes[e["to"]]["name"]
            out.setdefault((a, b), i)
            out.setdefault((b, a), i)
    return out
