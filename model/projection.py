"""从模型生成运行时投影（模块设计 projection.md）：规则库、存储映射、界面名称。

用法：
    python3 model/projection.py          # 重新生成 server/projection/data/projection.json
    python3 model/projection.py --check  # 只核对生成结果与仓库中的文件一致

存储映射与数据表明细用同一套映射规则：直接读 model/tables.py 的表设计决定，不另写一份。
版本号：最近的 model-v* 标签加模型源所在提交的短哈希（ADR 0003 第 4 节）；工作区有未提交的
模型改动时加 “+dirty”。--check 不比较版本号。不手改生成的文件。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
import tables as T  # noqa: E402
import pages  # noqa: E402
import semantic_index  # noqa: E402

CTX = ROOT / "model/contexts/apply"
OUT = ROOT / "server/projection/data/projection.json"


def model_version() -> str:
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    tag = git("describe", "--tags", "--abbrev=0", "--match", "model-v*") or "model-v0"
    commit = git("log", "-1", "--format=%h", "--", "model/contexts")
    dirty = "+dirty" if git("status", "--porcelain", "--", "model/contexts") else ""
    return f"{tag}+{commit}{dirty}"


def load_elements():
    out = {}
    for f in sorted(CTX.glob("*.yaml")):
        for v in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).values():
            if isinstance(v, list):
                for e in v:
                    if isinstance(e, dict) and "id" in e and e.get("status", "active") == "active":
                        out[e["id"]] = e
    return out


# 按子对象存的要求项在出处、待核对项、差异记录中用的标识
ITEM_GROUPS = {"application_round": "rounds", "requirement_material": "materials", "min_condition_item": "min_conditions"}


def build(version: str) -> dict:
    els = load_elements()
    objs_by_key = T.load()
    tables = T.build(objs_by_key)
    in_db = {k: o for k, o in objs_by_key.items() if k in T.TABLES}
    name_of = {k: o["name"] for k, o in in_db.items()}
    key_of_id = {o["id"]: k for k, o in in_db.items()}

    def fk_column(table, target_table):
        cols = [c for c, _, _, cons, _ in tables[table]["cols"] if cons.startswith(f"FK → {target_table}.id")]
        return cols[0] if len(cols) == 1 else None

    objects = {}
    for k, o in in_db.items():
        members = {}
        for a in o.get("attributes", []):
            key = a["key"]
            if (k, key) in T.SPLIT:
                child = T.SPLIT[(k, key)]
                spec = tables[child]
                value_col = [c for c, _, _, cons, _ in spec["cols"] if c != "id" and not cons.startswith("FK")][0]
                members[a["name"]] = {"list": {"table": child, "fk": fk_column(child, k), "column": value_col}}
                continue
            if a.get("type") in T.REF_TYPES:
                continue  # 文件、用户不参与求值
            m = {"column": key, **({"type": a["type"]} if a.get("type") in ("数值", "日期", "列表") else {})}  # 其余是文字
            if a.get("values"):
                m["values"] = {v["key"]: v["name"] for v in a["values"]}
            members[a["name"]] = m
        for c, _, _, why in T.EXTRA_COLS.get(k, []):
            members[why.split("（")[0]] = {"column": c}
        states = {}
        if o.get("states"):
            key_of = {v["name"]: v["key"] for v in o["states"]["values"]}
            members["状态"] = {"column": "status", "values": {v["key"]: v["name"] for v in o["states"]["values"]}}
            states = {"transitions": [
                {"from": key_of.get(t["from"]) if t.get("from") else None, "to": key_of[t["to"]], "by": t["by"],
                 "when": t.get("when_check")}
                for t in o["states"].get("transitions", []) if t.get("status", "active") == "active"]}
        objects[o["name"]] = {"id": o["id"], "table": k, "members": members, "relations": {}, "states": states,
                              "identity": [n for n in o.get("identity") or [] if n in members],  # 标识中的成员（不含所属对象）
                              "label": list(o.get("identity") or [])}  # 完整的标识（含关联和路径），用于给实例起名称

    # 关系的外键列：关系编号 -> (表, 列)
    fk_of = {why: (t, col) for t, fks in T.FKS.items() for col, _, _, _, why, _ in fks if why.startswith("rel.")}

    # 对象关系：两端都建表的，按对方对象名称各登记一个关联；活动要改变的引用另按关系名称登记（如“申请.目标批次”）。
    # 基数写作“起点:终点”，n、m 为多
    def many(side):
        return side.strip() in ("n", "m")

    written = {w for e in els.values() for w in (e.get("post") or {}).get("writes", [])}
    for r in (e for e in els.values() if e["id"].startswith("rel.")):
        a, b = key_of_id.get(r["from"]), key_of_id.get(r["to"])
        if not a or not b:
            continue
        left, _, right = r.get("cardinality", "1:n").partition(":")
        rel_a = objects[name_of[a]]["relations"]
        rel_b = objects[name_of[b]]["relations"]
        if (col := fk_column(b, a)):  # 外键在终点表
            if r.get("kind") == "composition":  # 一致性边界：成员记下所属对象，入口锁根对象
                objects[name_of[b]]["owner"] = {"object": name_of[a], "column": col}
            rel_a.setdefault(name_of[b], {"object": name_of[b], "many": many(right), "column": col,
                                          **({} if many(right) else {"inverse": True})})
            rel_b.setdefault(name_of[a], {"object": name_of[a], "many": False, "column": col})
        elif (col := fk_column(a, b)):  # 外键在起点表
            if f"{name_of[a]}.{r['name']}" in written:
                rel_a[r["name"]] = {"object": name_of[b], "many": False, "column": col}
            rel_a.setdefault(name_of[b], {"object": name_of[b], "many": False, "column": col})
            rel_b.setdefault(name_of[a], {"object": name_of[a], "many": many(left), "column": col,
                                          **({} if many(left) else {"inverse": True})})

    by_name = {o["name"]: (k, o) for k, o in in_db.items()}

    fk_refs = {f"{els[r]['from'] in els and els[els[r]['from']]['name']}.{els[r]['name']}": v for r, v in fk_of.items()
               if r in els and v[0] == els[r]["from"].rpartition(".")[2]}

    def column_of(ref):
        """后置结果中的“对象.成员” -> (表, 列)；不建表或不存储的返回 None。"""
        if ref in fk_refs:  # 改变引用关系的指向：写外键列
            return fk_refs[ref]
        obj, _, member = ref.partition(".")
        if obj not in by_name:
            return None
        k, o = by_name[obj]
        a = next((x for x in o.get("attributes", []) if x["name"] == member), None)
        if a is None:
            return None
        if (k, a["key"]) in T.SPLIT:
            spec = objects[obj]["members"][member]["list"]
            return spec["table"], spec["column"]
        if a.get("type") in T.REF_TYPES:
            return k, a["key"] + "_id"
        return k, a["key"]

    def member_keys(x):
        """{member: 对象.属性} 换成库中的要求项标识：列名（Q-254）；批次、材料按子对象存，整组一个标识。"""
        if isinstance(x, dict) and set(x) == {"member"}:
            head, _, tail = x["member"].partition(".")
            if tail in by_name and tail in objects.get(head, {}).get("relations", {}):  # 指名整组子对象
                table = by_name[tail][0]
                return ITEM_GROUPS.get(table, table)
            table, column = column_of(x["member"])
            return ITEM_GROUPS.get(table, column)
        if isinstance(x, dict):
            return {k: member_keys(v) for k, v in x.items()}
        return [member_keys(v) for v in x] if isinstance(x, list) else x

    facts = {}
    fact_tables = {spec["source"].split("（")[0]: (t, spec) for t, spec in T.FACT_TABLES.items()}
    for f in (e for e in els.values() if e["id"].startswith("fact.")):
        owner = els.get(f["of"], {})
        if owner.get("name") not in objects:
            continue
        # 留存的事实取值带编号；其余只有名称，编号即名称
        spec = {"id": f["id"], "values": {(v["key"] if isinstance(v, dict) else v): (v["name"] if isinstance(v, dict) else v)
                                          for v in f.get("values") or []}}
        if f["id"] in fact_tables:  # 留存的事实读事实表；口径也带上，供写事实表的活动现算
            t, s = fact_tables[f["id"]]
            spec["retained"] = {"table": t, "column": [c for c, *_, in s["cols"] if c.endswith("_id")][0]}
        if f.get("expr") is not None:
            spec["expr"] = member_keys(f["expr"])
        elif "retained" not in spec:
            spec["text"] = f.get("definition")
        facts[f"{owner['name']}.{f['name']}"] = spec

    facts_by_id = {f["id"]: ref for ref, f in facts.items()}

    def value_key(ref, name):
        obj, _, member = ref.partition(".")
        values = objects.get(obj, {}).get("members", {}).get(member, {}).get("values", {})
        return next((k for k, n in values.items() if n == name), name)

    # 后置属性中的“对象.关系名称” -> 关联表（Q-239）
    assoc_of = {}
    for t, spec in T.ASSOC.items():
        r = els.get(spec["source"])
        if r and r["from"] in els:
            assoc_of[f"{els[r['from']]['name']}.{r['name']}"] = t

    activities = {}
    for a in (e for e in els.values() if e["id"].startswith("act.")):
        pre_text = str(a.get("pre", "")).strip()
        post = a.get("post") or {}
        made = [els[x]["name"] for x in post.get("creates", []) if x in els and els[x].get("name") in objects]
        writes, fixed = {}, {}
        for ref in post.get("writes", []):
            if ref in facts_by_id:  # 要保存的业务事实：写事实表
                if r := facts[facts_by_id[ref]].get("retained"):
                    writes.setdefault(r["table"], set()).update({r["column"], "value", "basis", "computed_at", "model_version"})
                continue
            if ref in assoc_of:  # 多对多引用关系：写关联表的两端（Q-239）
                t = assoc_of[ref]
                writes.setdefault(t, set()).update(c for c, *_ in T.ASSOC[t]["cols"])
                continue
            tc = column_of(ref)
            if tc is None:
                continue
            o, _, m = ref.partition(".")
            lst = objects.get(o, {}).get("members", {}).get(m, {}).get("list")
            if lst and ref not in (post.get("fixed") or {}):  # 列表子表：写一条记录要写它的全部值列（如更正记录的时间、旧内容、新内容）
                writes.setdefault(lst["table"], set()).update(
                    c for c, _, _, cons, _ in tables[lst["table"]]["cols"] if c != "id" and not cons.startswith("FK"))
                continue
            if ref in (post.get("fixed") or {}):
                fixed.setdefault(tc[0], {})[tc[1]] = value_key(ref, post["fixed"][ref])
            else:
                writes.setdefault(tc[0], set()).add(tc[1])
        # 使对象状态转换的：写它的表（状态列由入口更新）
        for n, o in objects.items():
            if any(t["by"] == a["id"] for t in (o["states"] or {}).get("transitions", [])):
                writes.setdefault(o["table"], set())
        # 所属实例的外键与为身份加的列：只在插入时可写（输出对象和本活动写到的表；列表子表的外键）
        creates = {}
        for t in {objects[n]["table"] for n in made} | set(writes):
            cols = [col for col, *_ in T.FKS.get(t, [])]
            cols += [fk_column(child, owner) for (owner, _), child in T.SPLIT.items() if child == t]
            cols += [c for c, *_ in T.EXTRA_COLS.get(t, [])]  # 为身份加的列（如申请季），插入时给出
            if cols:
                creates[t] = sorted(set(cols))
        target = els[a["acts_on"]]["name"]
        changes = any(r.startswith(target + ".") for r in post.get("writes", [])) or any(
            t["by"] == a["id"] for t in (els[a["acts_on"]].get("states") or {}).get("transitions", []))
        # 主体：事件与约束所属的实例。改变作用对象的是它自己；只创建别的对象的是新建的那一个
        subject = made[0] if made and (not changes or target in made) else target
        activities[a["id"]] = {
            "pre": a.get("pre_check"),
            "pre_text": None if pre_text in ("—", "", "None") else pre_text,
            "target": target,  # 作用对象：执行时先选定它的一个实例
            "object": subject if subject in objects else None,
            "targeted": subject == target and target not in made,
            "executor": a["executor"],
            "execution_level": a.get("execution_level"),
            "writes": {t: sorted(c) for t, c in sorted(writes.items())},
            "creates": creates,
            "removes": sorted(key_of_id[x] for x in post.get("removes", []) if x in key_of_id),  # 可能删除的对象所在表（Q-239）
            "fixed": fixed,
            "emits": [e if isinstance(e, str) else e["event"] for e in post.get("emits", [])],
        }

    obj_name = {o["id"]: o["name"] for o in els.values() if o["id"].startswith("obj.")}
    constraints = [
        {"id": r["id"], "applies_to": obj_name.get(to, to), "result": r["result"], "check": member_keys(r["check"]),
         **({"scope": "item", "param": next(k for k, v in r["params"].items() if v.get("by") == "调用方输入"),
             **({"protects": obj_name[r["protects"]]} if r.get("protects") else {})}
            if r.get("granularity") == "逐项" else {})}
        for r in els.values()
        if r["id"].startswith("rule.") and r.get("use") == "constraint" and r.get("result") != "allow" and "check" in r
        for to in (r["applies_to"] if isinstance(r["applies_to"], list) else [r["applies_to"]])  # 作用于几个活动的，每个一条
    ]
    policies = [
        {"id": x["id"], "trigger": x.get("trigger") or [],
         "when": member_keys(x.get("when_check")), "then": x["then"], **({"schedule": x["schedule"]} if x.get("schedule") else {})}
        for x in els.values() if x["id"].startswith("pol.")
    ]

    # 界面名称与口径（/projection/labels，模块设计 projection.md 第 2 节）：元素 ID、成员编号（对象 ID/成员编号）为键
    def vals(vs):
        return {(v["key"] if isinstance(v, dict) else v): (v["name"] if isinstance(v, dict) else v) for v in vs or []}
    labels = {"elements": {}, "members": {}}
    for e in els.values():
        labels["elements"][e["id"]] = {k: v for k, v in {
            "name": e.get("name"), "description": e.get("description") or e.get("definition") or e.get("condition"),
            "values": vals(e.get("values")) if e["id"].startswith("fact.") else None}.items() if v}
        for a in e.get("attributes") or []:
            labels["members"][f"{e['id']}/{a['key']}"] = {k: v for k, v in {
                "name": a["name"], "meaning": a.get("meaning"), "when_empty": a.get("when_empty"),
                "values": vals(a.get("values"))}.items() if v}
        if e.get("states"):
            labels["members"][f"{e['id']}/status"] = {"name": "状态", "values": vals(e["states"]["values"])}

    # 扩展点签名（Q-236）：处理函数经入口调用，入口核对服务本活动；基于模型的测试按输出签名生成假实现
    def one(v):
        """一个字段的签名：type 为属性类型、对象或成员；枚举另给 values；结构给 fields（Q-238）。"""
        many = isinstance(v, list)
        t = v[0] if many else v
        if isinstance(t, dict) and set(t) == {"枚举"}:
            return {"type": "枚举", "values": t["枚举"], "many": many}
        if isinstance(t, dict):
            return {"type": "结构", "fields": {k: one(x) for k, x in t.items()}, "many": many}
        return {"type": t, "many": many}

    def sig(side):
        return {k: one(v) for k, v in (side or {}).items()}
    extensions = {x["id"]: {"name": x["name"], "serves": x.get("serves") or [], "input": sig(x.get("input")),
                            "output": sig(x.get("output"))}
                  for o in els.values() for x in o.get("extension_points") or [] if x.get("status", "active") == "active"}

    # 多对多引用关系的关联表：表 -> 起点对象、关系名称、各端的列和对象（Q-239）
    associations = {}
    for t, spec in T.ASSOC.items():
        r = els.get(spec["source"])
        if not r:
            continue
        ends = {}
        for col, *_rest in spec["cols"]:
            ref = re.search(r"FK → (\w+)\.id", _rest[2])
            if ref and ref.group(1) in name_of:
                ends[col] = name_of[ref.group(1)]
        associations[t] = {"from": els[r["from"]]["name"], "name": r["name"], "ends": ends}

    access = yaml.safe_load((ROOT / "config/permissions.yaml").read_text(encoding="utf-8"))
    return {"version": version, "labels": labels, "objects": objects, "facts": facts, "activities": activities,
            "extensions": extensions, "associations": associations,
            "constraints": sorted(constraints, key=lambda c: c["id"]), "policies": sorted(policies, key=lambda p: p["id"]),
            # 事件携带的数据的名称：入口只写登记过的，策略的条件写“事件.名称”
            "events": {e["id"]: [x.get("name") or x["attribute"].partition(".")[2] for x in e.get("payload") or []]
                       for e in els.values() if e["id"].startswith("evt.")},
            # 入口检查的跨表一致性中按条件必填的列（数据表明细）：{表, 列, 必填的条件}
            "entry_checks": [{"table": c.partition(".")[0], "column": c.partition(".")[2], "required_when": when}
                             for c, _, when in T.ENTRY_CHECKS],
            "tools": query_tools(els),
            # 语义服务索引（Q-245）：节点与边，术语定义取自 GLOSSARY.md
            "semantic": semantic_index.build(els, (ROOT / "GLOSSARY.md").read_text(encoding="utf-8"), load_maps(), access, web_pages(els, access))}


def web_pages(els: dict, access: dict) -> list[dict]:
    """前端的页面；与授权表、业务活动对不上时停下，不生成。"""
    operations = {op for x in access["permissions"].values() for op in x.get("interfaces") or []}
    excused = yaml.safe_load((ROOT / "config/technical.yaml").read_text(encoding="utf-8")).get("without_page") or {}
    found, wrong = pages.collect(ROOT / "web/src", {i for i in els if i.startswith("act.") and i.rpartition(".")[2] in operations},
                                 set(access["permissions"]), excused)
    if wrong:
        raise SystemExit("页面清单对不上（web/src/pages/pages.json）：\n" + "\n".join(wrong))
    return found


def query_tools(els: dict) -> list[dict]:
    """查询类逻辑工具（Q-284）：用途、所需信息、返回内容，都用业务名称。"""
    values = {}
    for o in (e for e in els.values() if e["id"].startswith("obj.")):
        for m in [*(o.get("attributes") or []), *([{"name": "状态", **o["states"]}] if o.get("states") else [])]:
            if m.get("values"):
                values[f"{o['name']}.{m['name']}"] = [v["name"] if isinstance(v, dict) else v for v in m["values"]]
    out = []
    for t in (e for e in els.values() if e["id"].startswith("tool.") and e.get("kind") == "query"):
        needs = [{"name": n.get("name") or n["attribute"].partition(".")[2], "meaning": n.get("meaning"),
                  "values": n.get("values") or values.get(n.get("attribute"))} for n in t.get("needs") or []]
        out.append({"id": t["id"], "name": t["name"], "purpose": t["purpose"], "objects": [els[o]["name"] for o in t["queries"]],
                    "needs": [{k: v for k, v in n.items() if v} for n in needs], "returns": t["returns"]})
    return out


def load_maps() -> list[dict]:
    out = []
    for f in sorted(CTX.glob("*.yaml")):
        out += (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("maps") or []
    return out


def expr_refs(e):
    sys.path.insert(0, str(ROOT))
    from model import expr as X
    return X.refs(e)


def unresolved(p: dict) -> list[str]:
    """表达式中引用了建表对象、但在投影中解析不到的成员（本地检查用）。"""
    sys.path.insert(0, str(ROOT))
    from model import expr as X
    out = set()
    exprs = [a["pre"] for a in p["activities"].values() if a["pre"]] + [f["expr"] for f in p["facts"].values() if "expr" in f]
    exprs += [t["when"] for o in p["objects"].values() for t in (o["states"] or {}).get("transitions", []) if t["when"]]
    exprs += [x["when"] for x in p["policies"] if x["when"]] + [c["check"] for c in p["constraints"]]
    for e in exprs:
        for ref, _ in X.refs(e):
            head, _, tail = ref.partition(".")
            o = p["objects"].get(head)
            if o and tail not in o["members"] and tail not in o["relations"] and ref not in p["facts"]:
                out.add(ref)
    return sorted(out)


def main():
    if "--check" in sys.argv:
        cur = json.loads(OUT.read_text(encoding="utf-8"))
        new = build(cur["version"])
        if new != cur:
            sys.exit("投影与模型不一致：运行 python3 model/projection.py 重新生成")
        print("投影与模型一致")
        return
    p = build(model_version())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(p, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    miss = unresolved(p)
    print(f"已生成 {OUT.relative_to(ROOT)}（{p['version']}）；解析不到的引用 {len(miss)}：{'，'.join(miss)}")


if __name__ == "__main__":
    main()
