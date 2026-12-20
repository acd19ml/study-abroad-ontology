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
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
import tables as T  # noqa: E402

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
            if (k, key) in T.SKIP:
                continue
            if (k, key) in T.REPLACED:
                continue
            if a.get("type") in T.REF_TYPES:
                continue  # 引用写成关联（下文）；角色、文件引用不参与求值
            m = {"column": key}
            if a.get("values"):
                m["values"] = {v["key"]: v["name"] for v in a["values"]}
            members[a["name"]] = m
        for c, _, _, why in T.EXTRA_COLS.get(k, []):
            members[why.split("（")[0]] = {"column": c}
        if o.get("states"):
            members["状态"] = {"column": "status", "values": {v["key"]: v["name"] for v in o["states"]["values"]}}
        objects[o["name"]] = {"id": o["id"], "table": k, "members": members, "relations": {}}

    # 引用类型的成员：到一的关联，名称取成员名称
    for (k, key), (tgt, _) in T.REF_TARGET.items():
        if k in in_db and tgt in in_db:
            a = next(a for a in in_db[k]["attributes"] if a["key"] == key)
            objects[name_of[k]]["relations"][a["name"]] = {"object": name_of[tgt], "many": False, "column": key + "_id"}

    # 对象关系：两端都建表的，按对方对象名称各登记一个关联。基数写作“起点:终点”，n、m 为多
    def many(side):
        return side.strip() in ("n", "m")

    for r in (e for e in els.values() if e["id"].startswith("rel.")):
        a, b = key_of_id.get(r["from"]), key_of_id.get(r["to"])
        if not a or not b:
            continue
        left, _, right = r.get("cardinality", "1:n").partition(":")
        rel_a = objects[name_of[a]]["relations"]
        rel_b = objects[name_of[b]]["relations"]
        if (col := fk_column(b, a)):  # 外键在终点表
            rel_a.setdefault(name_of[b], {"object": name_of[b], "many": many(right), "column": col,
                                          **({} if many(right) else {"inverse": True})})
            rel_b.setdefault(name_of[a], {"object": name_of[a], "many": False, "column": col})
        elif (col := fk_column(a, b)):  # 外键在起点表
            rel_a.setdefault(name_of[b], {"object": name_of[b], "many": False, "column": col})
            rel_b.setdefault(name_of[a], {"object": name_of[a], "many": many(left), "column": col,
                                          **({} if many(left) else {"inverse": True})})

    facts = {}
    fact_tables = {spec["source"].split("（")[0]: (t, spec) for t, spec in T.FACT_TABLES.items()}
    for f in (e for e in els.values() if e["id"].startswith("fact.")):
        owner = els.get(f["of"], {})
        if owner.get("name") not in objects:
            continue
        # 留存的事实取值带编号；其余只有名称，编号即名称
        spec = {"id": f["id"], "values": {(v["key"] if isinstance(v, dict) else v): (v["name"] if isinstance(v, dict) else v)
                                          for v in f.get("values") or []}}
        if f["id"] in fact_tables:
            t, s = fact_tables[f["id"]]
            spec["retained"] = {"table": t, "column": [c for c, *_, in s["cols"] if c.endswith("_id")][0]}
        elif f.get("expr") is not None:
            spec["expr"] = f["expr"]
        else:
            spec["text"] = f.get("rule")
        facts[f"{owner['name']}.{f['name']}"] = spec

    activities = {}
    for a in (e for e in els.values() if e["id"].startswith("act.")):
        pre_text = str(a.get("pre", "")).strip()
        activities[a["id"]] = {
            "pre": a.get("pre_check"),
            "pre_text": None if pre_text in ("—", "", "None") else pre_text,
            "role": a.get("role"),
            "execution_level": a.get("execution_level"),
            "post": a.get("post"),
        }

    return {"version": version, "objects": objects, "facts": facts, "activities": activities}


def unresolved(p: dict) -> list[str]:
    """表达式中引用了建表对象、但在投影中解析不到的成员（本地检查用）。"""
    sys.path.insert(0, str(ROOT))
    from model import expr as X
    out = set()
    exprs = [a["pre"] for a in p["activities"].values() if a["pre"]] + [f["expr"] for f in p["facts"].values() if "expr" in f]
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
