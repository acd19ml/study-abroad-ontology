#!/usr/bin/env python3
"""mining-method 开发技能的确定性工具包。只用标准库。

子命令：
  metamodel-diff  比较两版元模型快照，给每处变更分类
  impact          元模型差异 × skill 契约 = 受影响的 skill
  run-diff        比较两次运行的 db（按业务键）
  check-evidence  校验 source_evidence 是否指向代码库中真实存在的内容
  score           按金标评分：召回率、精确率（只算已判定条目）、字段准确率、候选覆盖率
  stability       比较同一配置多次运行的 db，找出时有时无的条目
  ledger          台账对账：每个候选是否都有终态，终态是否与 db 一致
  crosscheck      比较多个独立来源的业务键：共识、分歧、捕获-再捕获估计覆盖率
  sample          从产出中按类随机抽样，供人抽查
  contract-diff   新旧契约对比：拓扑变化分类、产出重叠、环、影响闭包
  compare         主线与提案各 N 次运行，按多数原则逐条对比收益与退化
  stale           评测基点变化后，按影响闭包交集找出失效的报告和需要重测的 skill
  artifact-diff   无版本记录的两个 db 产物对比：表结构、条目对齐、类与字段映射、关系，逐条分级

所有子命令输出 JSON 到标准输出；--md 另写一份 Markdown 摘要。
术语见 mining-vocabulary 技能。
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

NODE_TABLE = "metagraph_node"
REL_TABLE = "metagraph_relation"
NODE_COMPARE_FIELDS = [
    "name", "category", "aliases", "tags", "description", "metadata_content",
    "business_object_code", "source_evidence", "status",
]
JSON_FIELDS = {"aliases", "tags", "metadata_content", "source_evidence"}


# ---------- 通用 ----------

def load_json(path: str | Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def emit(result: dict, md_path: str | None, md_text: str | None) -> None:
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if md_path and md_text is not None:
        Path(md_path).write_text(md_text, encoding="utf-8")


def norm_json(value):
    """把 JSON 文本字段规范化，便于比较；解析失败则原样返回。"""
    if value is None or not isinstance(value, str):
        return value
    try:
        return json.dumps(json.loads(value), ensure_ascii=False, sort_keys=True)
    except ValueError:
        return value


def node_key(row) -> str:
    return f"{row['class_code']}:{row['code']}"


def connect(db: str) -> sqlite3.Connection:
    if not Path(db).exists():
        sys.exit(f"db 不存在：{db}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def load_graph(db: str, renter: int | None = None, app: str | None = None):
    """返回 (nodes, relations)。nodes: 业务键 -> 字段字典；relations: (源键, 目标键) -> 字段字典。
    只取 delete_flag = 'N' 的行。同一业务键出现多次时记入 duplicates。"""
    con = connect(db)
    where, params = ["delete_flag = 'N'"], []
    if renter is not None:
        where.append("renter_id = ?")
        params.append(renter)
    if app is not None:
        where.append("application_code = ?")
        params.append(app)
    rows = con.execute(f"SELECT * FROM {NODE_TABLE} WHERE {' AND '.join(where)}", params).fetchall()
    nodes, id_to_key, duplicates = {}, {}, []
    for r in rows:
        k = node_key(r)
        if k in nodes:
            duplicates.append(k)
        d = dict(r)
        nodes[k] = d
        id_to_key[r["metagraph_id"]] = k
    rel_where = ["r.delete_flag = 'N'"]
    rel_params = []
    if renter is not None:
        rel_where.append("r.renter_id = ?")
        rel_params.append(renter)
    rels, dangling = {}, []
    for r in con.execute(f"SELECT * FROM {REL_TABLE} r WHERE {' AND '.join(rel_where)}", rel_params):
        s, t = id_to_key.get(r["source_metagraph_id"]), id_to_key.get(r["target_metagraph_id"])
        if s is None or t is None:
            dangling.append(r["metagraph_rel_id"])
            continue
        rels[(s, t)] = dict(r)
    con.close()
    return nodes, rels, {"duplicate_keys": duplicates, "dangling_relations": dangling}


# ---------- metamodel-diff ----------

def _tables(schema) -> dict:
    if isinstance(schema, dict):
        schema = schema.get("tables", [])
    return {t["name"]: t for t in schema}


def _classes(classes) -> dict:
    if classes is None:
        return {}
    if isinstance(classes, dict):
        classes = classes.get("classes", [])
    return {c["class_code"]: c for c in classes}


def _col_required(col) -> bool:
    return bool(col.get("notnull")) and col.get("default") is None and not col.get("pk")


def diff_metamodel(old_dir: Path, new_dir: Path) -> dict:
    changes = []

    def add(category, kind, target, before=None, after=None, detail=""):
        changes.append({
            "id": f"C{len(changes) + 1:03d}", "category": category, "kind": kind,
            "target": target, "before": before, "after": after, "detail": detail,
        })

    old_t = _tables(load_json(old_dir / "schema.json"))
    new_t = _tables(load_json(new_dir / "schema.json"))

    for name in sorted(old_t.keys() - new_t.keys()):
        add("breaking", "table_removed", {"table": name})
    for name in sorted(new_t.keys() - old_t.keys()):
        add("additive-optional", "table_added", {"table": name}, detail="新表，无 skill 写入时不影响现有产出")

    for name in sorted(old_t.keys() & new_t.keys()):
        ot, nt = old_t[name], new_t[name]
        oc = {c["name"]: c for c in ot.get("columns", [])}
        nc = {c["name"]: c for c in nt.get("columns", [])}
        for col in sorted(oc.keys() - nc.keys()):
            add("breaking", "column_removed", {"table": name, "column": col}, before=oc[col])
        for col in sorted(nc.keys() - oc.keys()):
            c = nc[col]
            cat = "additive-required" if _col_required(c) else "additive-optional"
            add(cat, "column_added", {"table": name, "column": col}, after=c)
        for col in sorted(oc.keys() & nc.keys()):
            a, b = oc[col], nc[col]
            tgt = {"table": name, "column": col}
            if (a.get("type") or "").upper() != (b.get("type") or "").upper():
                add("breaking", "column_type_changed", tgt, a.get("type"), b.get("type"))
            if bool(a.get("notnull")) != bool(b.get("notnull")) or a.get("default") != b.get("default"):
                if _col_required(b) and not _col_required(a):
                    add("constraint", "column_now_required", tgt, a, b, "旧写入不填此列将被拒")
                elif bool(a.get("notnull")) != bool(b.get("notnull")):
                    add("constraint", "column_nullability_changed", tgt, a.get("notnull"), b.get("notnull"))
                else:
                    add("additive-optional", "column_default_changed", tgt, a.get("default"), b.get("default"))

        oi = {i["name"]: i for i in ot.get("indexes", [])}
        ni = {i["name"]: i for i in nt.get("indexes", [])}
        for idx in sorted(oi.keys() | ni.keys()):
            a, b = oi.get(idx), ni.get(idx)
            if a == b:
                continue
            unique = (a or {}).get("unique") or (b or {}).get("unique")
            kind = "index_added" if a is None else "index_removed" if b is None else "index_changed"
            cat = "constraint" if unique else "internal"
            add(cat, kind, {"table": name, "index": idx}, a, b,
                "唯一键变化会改变去重和冲突行为" if unique else "")
        for kind_key in ("unique_constraints", "foreign_keys"):
            a = sorted(json.dumps(x, sort_keys=True) for x in ot.get(kind_key, []))
            b = sorted(json.dumps(x, sort_keys=True) for x in nt.get(kind_key, []))
            if a != b:
                add("constraint", f"{kind_key}_changed", {"table": name}, a, b)

    oc_path, nc_path = old_dir / "classes.json", new_dir / "classes.json"
    old_c = _classes(load_json(oc_path)) if oc_path.exists() else {}
    new_c = _classes(load_json(nc_path)) if nc_path.exists() else {}
    for code in sorted(old_c.keys() - new_c.keys()):
        add("breaking", "class_removed", {"class": code})
    for code in sorted(new_c.keys() - old_c.keys()):
        add("uncovered", "class_added", {"class": code}, after=new_c[code], detail="新类，需决定由哪个 skill 产出")
    for code in sorted(old_c.keys() & new_c.keys()):
        a, b = old_c[code], new_c[code]
        if (a.get("definition") or "") != (b.get("definition") or ""):
            add("semantic", "class_definition_changed", {"class": code}, a.get("definition"), b.get("definition"))
        oa = {x["code"]: x for x in a.get("attributes", [])}
        na = {x["code"]: x for x in b.get("attributes", [])}
        for at in sorted(oa.keys() - na.keys()):
            add("breaking", "attribute_removed", {"class": code, "attribute": at})
        for at in sorted(na.keys() - oa.keys()):
            cat = "additive-required" if na[at].get("required") else "additive-optional"
            add(cat, "attribute_added", {"class": code, "attribute": at}, after=na[at])
        for at in sorted(oa.keys() & na.keys()):
            x, y = oa[at], na[at]
            tgt = {"class": code, "attribute": at}
            if bool(x.get("required")) != bool(y.get("required")):
                add("constraint", "attribute_required_changed", tgt, x.get("required"), y.get("required"))
            if (x.get("type") or "") != (y.get("type") or ""):
                add("breaking", "attribute_type_changed", tgt, x.get("type"), y.get("type"))
            if (x.get("definition") or "") != (y.get("definition") or ""):
                add("semantic", "attribute_definition_changed", tgt, x.get("definition"), y.get("definition"))
        orel = {r["to"]: r for r in a.get("relations", [])}
        nrel = {r["to"]: r for r in b.get("relations", [])}
        for to in sorted(orel.keys() - nrel.keys()):
            add("breaking", "relation_removed", {"class": code, "relation_to": to})
        for to in sorted(nrel.keys() - orel.keys()):
            add("uncovered", "relation_added", {"class": code, "relation_to": to}, after=nrel[to])
        for to in sorted(orel.keys() & nrel.keys()):
            if (orel[to].get("definition") or "") != (nrel[to].get("definition") or ""):
                add("semantic", "relation_definition_changed", {"class": code, "relation_to": to},
                    orel[to].get("definition"), nrel[to].get("definition"))

    return {
        "from": str(old_dir), "to": str(new_dir),
        "has_classes": bool(old_c or new_c),
        "summary": dict(Counter(c["category"] for c in changes)),
        "changes": changes,
    }


def md_metamodel_diff(d: dict) -> str:
    lines = [f"# 元模型差异：{d['from']} → {d['to']}", ""]
    if not d["has_classes"]:
        lines += ["> 快照中没有 classes.json，只比较了表结构；`semantic` 和 `uncovered` 类变更无法检出。", ""]
    lines += ["| 类别 | 数量 |", "|---|---|"]
    lines += [f"| `{k}` | {v} |" for k, v in sorted(d["summary"].items())]
    lines += ["", "| 编号 | 类别 | 变更 | 对象 | 说明 |", "|---|---|---|---|---|"]
    for c in d["changes"]:
        tgt = ".".join(str(v) for v in c["target"].values())
        lines.append(f"| {c['id']} | `{c['category']}` | {c['kind']} | `{tgt}` | {c['detail']} |")
    return "\n".join(lines) + "\n"


# ---------- impact ----------

def load_contracts(paths: list[str]) -> list[dict]:
    out = []
    for p in paths:
        c = load_json(p)
        c["_path"] = p
        out.append(c)
    return out


def impact(diff: dict, contracts: list[dict], skills_without_contract: list[str]) -> dict:
    """规则：
    - 角色为 gate 的契约（db-init）受一切非 internal 的结构变更影响，internal 也列出但标为低风险。
    - 表级 required/constraint/表删除：影响所有写该表的 skill（写入会被拒或行为改变）。
    - 列删除、列类型变化、列默认值：只影响 node_fields 中列出该列的 skill。
    - additive-optional 的新列：影响写该表的 skill，标为 optional（不改也合法）。
    - 类、属性、关系：影响 produces.classes 中含该类的 skill；新类或新关系无人产出则记 uncovered。
    - 无契约的 skill：对每个非 internal 变更都列为 unknown。
    """
    items = []
    producers = defaultdict(list)
    for c in contracts:
        for cls in c.get("produces", {}).get("classes", []):
            producers[cls].append(c["skill"])

    for ch in diff["changes"]:
        tgt, cat, kind = ch["target"], ch["category"], ch["kind"]
        affected = []  # (skill, level, reason)
        for c in contracts:
            name = c["skill"]
            if c.get("role") == "gate" and "table" in tgt:
                affected.append((name, "low" if cat == "internal" else "must", "写入关口负责结构实施与校验"))
                continue
            if "table" in tgt and tgt["table"] in c.get("writes_tables", []):
                col = tgt.get("column")
                fields = c.get("produces", {}).get("node_fields", [])
                if kind in ("column_removed", "column_type_changed", "column_default_changed"):
                    if col in fields:
                        affected.append((name, "must", f"契约写入列 {col}"))
                elif cat in ("additive-required", "constraint", "breaking"):
                    affected.append((name, "must", f"写入表 {tgt['table']}，新约束对全部写入生效"))
                elif cat == "additive-optional" and kind == "column_added":
                    affected.append((name, "optional", f"可选择填写新列 {col}"))
            if "class" in tgt:
                cls = tgt["class"]
                if cls in c.get("produces", {}).get("classes", []):
                    level = "optional" if cat == "additive-optional" else "must"
                    affected.append((name, level, f"产出类 {cls}"))
                elif kind == "relation_added" and tgt.get("relation_to") in c.get("produces", {}).get("classes", []):
                    affected.append((name, "optional", f"关系另一端 {tgt['relation_to']} 由其产出"))
        if cat != "internal":
            for name in skills_without_contract:
                affected.append((name, "unknown", "无契约，影响未知"))
        uncovered = False
        if kind == "class_added" and not producers.get(tgt["class"]):
            uncovered = True
        if kind == "relation_added" and not (producers.get(tgt["class"]) or producers.get(tgt.get("relation_to"))):
            uncovered = True
        items.append({
            "change": ch["id"], "category": cat, "kind": kind, "target": tgt,
            "needs_human": cat in ("semantic", "uncovered") or uncovered,
            "uncovered": uncovered,
            "affected": [{"skill": s, "level": l, "reason": r} for s, l, r in affected],
        })

    per_skill = defaultdict(lambda: {"must": [], "optional": [], "low": [], "unknown": []})
    for it in items:
        for a in it["affected"]:
            per_skill[a["skill"]][a["level"]].append(it["change"])
    return {
        "diff_from": diff["from"], "diff_to": diff["to"],
        "contracts": [c["_path"] for c in contracts],
        "skills_without_contract": skills_without_contract,
        "needs_human": [it["change"] for it in items if it["needs_human"]],
        "per_skill": {k: v for k, v in sorted(per_skill.items())},
        "items": items,
    }


def md_impact(r: dict) -> str:
    lines = [f"# 影响报告：{r['diff_from']} → {r['diff_to']}", ""]
    if r["skills_without_contract"]:
        lines += [f"> 无契约的 skill：{', '.join(r['skills_without_contract'])}。它们被列为 unknown，按最高风险处理。", ""]
    lines += ["## 需要人判断", ""]
    nh = [it for it in r["items"] if it["needs_human"]]
    if nh:
        for it in nh:
            tgt = ".".join(str(v) for v in it["target"].values())
            flag = "（无人产出）" if it["uncovered"] else ""
            lines.append(f"- {it['change']} `{it['category']}` {it['kind']} `{tgt}`{flag}")
    else:
        lines.append("无。")
    lines += ["", "## 按 skill", "", "| skill | 必须改 | 可选 | 低风险 | 未知 |", "|---|---|---|---|---|"]
    for s, v in r["per_skill"].items():
        lines.append(f"| {s} | {', '.join(v['must']) or '-'} | {', '.join(v['optional']) or '-'} | "
                     f"{', '.join(v['low']) or '-'} | {', '.join(v['unknown']) or '-'} |")
    unaffected = [it["change"] for it in r["items"] if not it["affected"]]
    if unaffected:
        lines += ["", f"无 skill 受影响的变更：{', '.join(unaffected)}"]
    return "\n".join(lines) + "\n"


# ---------- run-diff ----------

def run_diff(old_db: str, new_db: str, renter=None, app=None) -> dict:
    on, orl, oq = load_graph(old_db, renter, app)
    nn, nrl, nq = load_graph(new_db, renter, app)
    changed = []
    for k in sorted(on.keys() & nn.keys()):
        diffs = {}
        for f in NODE_COMPARE_FIELDS:
            a, b = on[k].get(f), nn[k].get(f)
            if f in JSON_FIELDS:
                a, b = norm_json(a), norm_json(b)
            if a != b:
                diffs[f] = {"before": a, "after": b}
        if diffs:
            changed.append({"key": k, "fields": diffs})
    by_class = defaultdict(lambda: {"added": 0, "removed": 0, "changed": 0})
    for k in nn.keys() - on.keys():
        by_class[k.split(":", 1)[0]]["added"] += 1
    for k in on.keys() - nn.keys():
        by_class[k.split(":", 1)[0]]["removed"] += 1
    for c in changed:
        by_class[c["key"].split(":", 1)[0]]["changed"] += 1
    return {
        "old": old_db, "new": new_db,
        "nodes": {
            "old_count": len(on), "new_count": len(nn),
            "added": sorted(nn.keys() - on.keys()),
            "removed": sorted(on.keys() - nn.keys()),
            "changed": changed,
        },
        "relations": {
            "old_count": len(orl), "new_count": len(nrl),
            "added": [list(k) for k in sorted(nrl.keys() - orl.keys())],
            "removed": [list(k) for k in sorted(orl.keys() - nrl.keys())],
        },
        "by_class": dict(sorted(by_class.items())),
        "integrity": {"old": oq, "new": nq},
    }


def md_run_diff(d: dict) -> str:
    n, r = d["nodes"], d["relations"]
    lines = [f"# 运行差异：{d['old']} → {d['new']}", "",
             f"节点 {n['old_count']} → {n['new_count']}：新增 {len(n['added'])}，消失 {len(n['removed'])}，变化 {len(n['changed'])}",
             f"关系 {r['old_count']} → {r['new_count']}：新增 {len(r['added'])}，消失 {len(r['removed'])}", "",
             "| 类 | 新增 | 消失 | 变化 |", "|---|---|---|---|"]
    lines += [f"| {c} | {v['added']} | {v['removed']} | {v['changed']} |" for c, v in d["by_class"].items()]
    for title, keys in (("新增节点", n["added"]), ("消失节点", n["removed"])):
        if keys:
            lines += ["", f"## {title}", ""] + [f"- `{k}`" for k in keys]
    if n["changed"]:
        lines += ["", "## 字段变化", ""]
        for c in n["changed"]:
            lines.append(f"- `{c['key']}`：{', '.join(c['fields'])}")
    for side in ("old", "new"):
        q = d["integrity"][side]
        if q["duplicate_keys"] or q["dangling_relations"]:
            lines += ["", f"> {side} 库完整性问题：重复业务键 {len(q['duplicate_keys'])}，悬空关系 {len(q['dangling_relations'])}"]
    return "\n".join(lines) + "\n"


# ---------- check-evidence ----------

def _ws(s: str) -> str:
    return " ".join(s.split())


def check_one_evidence(ev, repo: Path, file_cache: dict) -> str | None:
    """返回 None 表示通过，否则返回问题描述。"""
    if not isinstance(ev, dict):
        return "证据项不是对象"
    path, start, end = ev.get("path"), ev.get("start_line"), ev.get("end_line")
    if not path or not isinstance(start, int) or not isinstance(end, int):
        return "缺少 path/start_line/end_line"
    full = (repo / path).resolve()
    if repo.resolve() not in full.parents and full != repo.resolve():
        return f"路径越出代码库：{path}"
    if not full.is_file():
        return f"文件不存在：{path}"
    if full not in file_cache:
        file_cache[full] = full.read_text(encoding="utf-8", errors="replace").splitlines()
    lines = file_cache[full]
    if start < 1 or end < start or end > len(lines):
        return f"行号越界：{start}-{end}（文件共 {len(lines)} 行）"
    snippet = ev.get("snippet")
    if snippet:
        if _ws(snippet) not in _ws("\n".join(lines[start - 1:end])):
            return "片段与所指行内容不符"
    return None


def check_evidence(db: str, repo: str, renter=None, app=None) -> dict:
    nodes, _, _ = load_graph(db, renter, app)
    repo_p, cache = Path(repo), {}
    result = {"ok": [], "missing": [], "unparseable": [], "broken": []}
    for k, row in sorted(nodes.items()):
        raw = row.get("source_evidence")
        if raw in (None, ""):
            result["missing"].append(k)
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            result["unparseable"].append(k)
            continue
        items = ev if isinstance(ev, list) else [ev]
        if not items:
            result["missing"].append(k)
            continue
        problems = [p for p in (check_one_evidence(e, repo_p, cache) for e in items) if p]
        if problems:
            result["broken"].append({"key": k, "problems": problems})
        else:
            result["ok"].append(k)
    total = len(nodes)
    return {
        "db": db, "repo": repo, "total": total,
        "counts": {k: len(v) for k, v in result.items()},
        "missing": result["missing"], "unparseable": result["unparseable"], "broken": result["broken"],
    }


def md_check_evidence(d: dict) -> str:
    c = d["counts"]
    lines = [f"# 证据校验：{d['db']}", "",
             f"共 {d['total']} 个节点：通过 {c['ok']}，缺失 {c['missing']}，无法解析 {c['unparseable']}，断裂 {c['broken']}"]
    if d["broken"]:
        lines += ["", "## 证据断裂", ""]
        lines += [f"- `{b['key']}`：{'；'.join(b['problems'])}" for b in d["broken"]]
    for title, keys in (("缺失证据", d["missing"]), ("无法解析", d["unparseable"])):
        if keys:
            lines += ["", f"## {title}", ""] + [f"- `{k}`" for k in keys]
    return "\n".join(lines) + "\n"


# ---------- score ----------

def _gold_key(item) -> str:
    return f"{item['class_code']}:{item['code']}"


def _rel_key(item) -> tuple[str, str]:
    s, t = item["source"], item["target"]
    return (f"{s[0]}:{s[1]}", f"{t[0]}:{t[1]}")


def _field_value(row: dict, field: str):
    if field.startswith("metadata_content."):
        try:
            meta = json.loads(row.get("metadata_content") or "{}")
        except ValueError:
            return None
        return meta.get(field.split(".", 1)[1])
    v = row.get(field)
    if field in JSON_FIELDS and isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _ratio(a: int, b: int):
    return round(a / b, 4) if b else None


def score(db: str, gold_path: str, candidates_path: str | None = None, renter=None, app=None) -> dict:
    nodes, rels, integ = load_graph(db, renter, app)
    gold = load_json(gold_path)
    gpos = {_gold_key(x): x for x in gold.get("nodes", {}).get("positive", [])}
    gneg = {_gold_key(x): x for x in gold.get("nodes", {}).get("negative", [])}
    overlap = sorted(gpos.keys() & gneg.keys())
    if overlap:
        sys.exit(f"金标自相矛盾，同时是正例和反例：{overlap}")

    classes = sorted({k.split(":", 1)[0] for k in list(gpos) + list(gneg) + list(nodes)})
    per_class, missed, false_pos, unjudged, mismatches = {}, [], [], [], []
    for cls in classes:
        cp = {k for k in gpos if k.startswith(cls + ":")}
        cn = {k for k in gneg if k.startswith(cls + ":")}
        out = {k for k in nodes if k.startswith(cls + ":")}
        tp, fp = cp & out, cn & out
        un = out - cp - cn
        f_total = f_ok = 0
        for k in sorted(tp):
            for field, expected in gpos[k].get("fields", {}).items():
                f_total += 1
                actual = _field_value(nodes[k], field)
                if actual == expected:
                    f_ok += 1
                else:
                    mismatches.append({"key": k, "field": field, "expected": expected, "actual": actual})
        per_class[cls] = {
            "gold_positive": len(cp), "gold_negative": len(cn), "output": len(out),
            "true_positive": len(tp), "false_positive": len(fp), "unjudged": len(un),
            "recall": _ratio(len(tp), len(cp)),
            "precision_judged": _ratio(len(tp), len(tp) + len(fp)),
            "field_accuracy": _ratio(f_ok, f_total),
        }
        missed += sorted(cp - out)
        false_pos += sorted(fp)
        unjudged += sorted(un)

    rpos = {_rel_key(x) for x in gold.get("relations", {}).get("positive", [])}
    rneg = {_rel_key(x) for x in gold.get("relations", {}).get("negative", [])}
    rout = set(rels)
    r_tp, r_fp = rpos & rout, rneg & rout
    relations = {
        "gold_positive": len(rpos), "gold_negative": len(rneg), "output": len(rout),
        "recall": _ratio(len(r_tp), len(rpos)),
        "precision_judged": _ratio(len(r_tp), len(r_tp) + len(r_fp)),
        "missed": [list(k) for k in sorted(rpos - rout)],
        "false_positive": [list(k) for k in sorted(r_fp)],
        "unjudged": [list(k) for k in sorted(rout - rpos - rneg)],
    }

    tp_all = sum(v["true_positive"] for v in per_class.values())
    fp_all = sum(v["false_positive"] for v in per_class.values())
    f_total = sum(len(gpos[k].get("fields", {})) for k in gpos if k in nodes)
    overall = {
        "recall": _ratio(tp_all, len(gpos)),
        "precision_judged": _ratio(tp_all, tp_all + fp_all),
        "field_accuracy": _ratio(f_total - len(mismatches), f_total),
        "unjudged": len(unjudged),
    }

    result = {
        "db": db, "gold": gold_path, "overall": overall, "per_class": per_class, "relations": relations,
        "missed": missed, "false_positive": false_pos, "unjudged": unjudged, "field_mismatches": mismatches,
        "integrity": integ,
    }
    if candidates_path:
        cands = load_json(candidates_path)
        ckeys = {_gold_key(x) for x in cands}
        result["candidate_coverage"] = {
            "candidates": len(ckeys), "found": len(ckeys & nodes.keys()),
            "coverage": _ratio(len(ckeys & nodes.keys()), len(ckeys)),
            "not_found": sorted(ckeys - nodes.keys()),
        }
    return result


def check_bar(result: dict, bar: dict) -> list[str]:
    """bar 形如 {"recall": 0.9, "precision_judged": 0.95, "field_accuracy": 0.9, "coverage": 0.8,
    "per_class": {"X": {"recall": 0.8}}}。返回未达标项。"""
    fails = []

    def cmp(scope, metrics, wanted):
        for m, threshold in wanted.items():
            v = metrics.get(m)
            if v is None:
                fails.append(f"{scope}.{m} 无法计算（分母为 0），及格线 {threshold}")
            elif v < threshold:
                fails.append(f"{scope}.{m} = {v} < {threshold}")

    top = {k: v for k, v in bar.items() if k not in ("per_class", "coverage")}
    cmp("overall", result["overall"], top)
    if "coverage" in bar:
        cov = result.get("candidate_coverage")
        if not cov:
            fails.append("要求候选覆盖率，但未提供 --candidates")
        else:
            cmp("candidates", {"coverage": cov["coverage"]}, {"coverage": bar["coverage"]})
    for cls, wanted in bar.get("per_class", {}).items():
        cmp(cls, result["per_class"].get(cls, {}), wanted)
    return fails


def md_score(d: dict) -> str:
    o = d["overall"]
    lines = [f"# 评分：{d['db']}", "", f"金标：{d['gold']}", "",
             f"总体：召回率 {o['recall']}，精确率（已判定）{o['precision_judged']}，"
             f"字段准确率 {o['field_accuracy']}，未判定 {o['unjudged']}", "",
             "| 类 | 金标正例 | 金标反例 | 产出 | 命中 | 误收 | 未判定 | 召回率 | 精确率 | 字段准确率 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for c, v in d["per_class"].items():
        lines.append(f"| {c} | {v['gold_positive']} | {v['gold_negative']} | {v['output']} | {v['true_positive']} | "
                     f"{v['false_positive']} | {v['unjudged']} | {v['recall']} | {v['precision_judged']} | {v['field_accuracy']} |")
    r = d["relations"]
    lines += ["", f"关系：召回率 {r['recall']}，精确率（已判定）{r['precision_judged']}，未判定 {len(r['unjudged'])}"]
    if "candidate_coverage" in d:
        cc = d["candidate_coverage"]
        lines += [f"候选覆盖率：{cc['found']}/{cc['candidates']} = {cc['coverage']}"]
    if "bar_failures" in d:
        lines += ["", "## 及格线", ""]
        lines += [f"- 未达标：{x}" for x in d["bar_failures"]] or ["- 全部达标"]
    for title, keys in (("漏挖（金标正例未产出）", d["missed"]), ("误收（命中金标反例）", d["false_positive"]),
                        ("未判定（待人审）", d["unjudged"])):
        if keys:
            lines += ["", f"## {title}", ""] + [f"- `{k}`" for k in keys]
    if d["field_mismatches"]:
        lines += ["", "## 字段不符", ""]
        lines += [f"- `{m['key']}`.{m['field']}：期望 {m['expected']!r}，实际 {m['actual']!r}" for m in d["field_mismatches"]]
    return "\n".join(lines) + "\n"


# ---------- stability ----------

def stability(dbs: list[str], renter=None, app=None) -> dict:
    n = len(dbs)
    node_seen, rel_seen = Counter(), Counter()
    field_values = defaultdict(lambda: defaultdict(set))
    for db in dbs:
        nodes, rels, _ = load_graph(db, renter, app)
        node_seen.update(nodes.keys())
        rel_seen.update(rels.keys())
        for k, row in nodes.items():
            for f in ("name", "category", "business_object_code", "description"):
                field_values[k][f].add(row.get(f))
    unstable_nodes = sorted(({"key": k, "seen": c, "of": n} for k, c in node_seen.items() if c < n),
                            key=lambda x: (x["seen"], x["key"]))
    unstable_rels = sorted(({"key": list(k), "seen": c, "of": n} for k, c in rel_seen.items() if c < n),
                           key=lambda x: (x["seen"], x["key"]))
    drifting = [{"key": k, "fields": sorted(f for f, vals in fv.items() if len(vals) > 1)}
                for k, fv in sorted(field_values.items()) if any(len(v) > 1 for f, v in fv.items() if f != "description")]
    return {
        "runs": dbs,
        "nodes": {"total_distinct": len(node_seen), "stable": len(node_seen) - len(unstable_nodes),
                  "stability": _ratio(len(node_seen) - len(unstable_nodes), len(node_seen)),
                  "unstable": unstable_nodes},
        "relations": {"total_distinct": len(rel_seen), "stable": len(rel_seen) - len(unstable_rels),
                      "stability": _ratio(len(rel_seen) - len(unstable_rels), len(rel_seen)),
                      "unstable": unstable_rels},
        "field_drift": drifting,
    }


def md_stability(d: dict) -> str:
    n, r = d["nodes"], d["relations"]
    lines = [f"# 稳定性：{len(d['runs'])} 次运行", "",
             f"节点：{n['stable']}/{n['total_distinct']} 稳定（{n['stability']}）",
             f"关系：{r['stable']}/{r['total_distinct']} 稳定（{r['stability']}）"]
    if n["unstable"]:
        lines += ["", "## 时有时无的节点", ""] + [f"- `{x['key']}`：{x['seen']}/{x['of']}" for x in n["unstable"]]
    if d["field_drift"]:
        lines += ["", "## 字段漂移（同一节点各次取值不同，不含 description）", ""]
        lines += [f"- `{x['key']}`：{', '.join(x['fields'])}" for x in d["field_drift"]]
    return "\n".join(lines) + "\n"


# ---------- ledger ----------

TERMINAL_OK = {"stored", "rejected"}
TERMINAL = TERMINAL_OK | {"failed"}


def load_records(path: str) -> list:
    """读 JSON 数组或 JSONL。"""
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def ledger(ledger_path: str, db: str | None = None, classes: list[str] | None = None,
           renter=None, app=None) -> dict:
    """台账每条：{"candidate": 候选号, "state": stored|rejected|failed|<其他=未终结>,
    "key": "CLASS:code"（stored 时必填）, "reason": "..."}。同一候选出现多次时取最后一条（重试覆盖）。"""
    latest, seen = {}, Counter()
    for rec in load_records(ledger_path):
        cid = rec.get("candidate")
        if cid is None:
            sys.exit(f"台账条目缺少 candidate：{rec}")
        seen[cid] += 1
        latest[cid] = rec
    states = Counter(r.get("state") for r in latest.values())
    open_ = sorted(str(c) for c, r in latest.items() if r.get("state") not in TERMINAL)
    failed = [{"candidate": c, "reason": r.get("reason")} for c, r in sorted(latest.items(), key=lambda x: str(x[0]))
              if r.get("state") == "failed"]
    stored_no_key = sorted(str(c) for c, r in latest.items() if r.get("state") == "stored" and not r.get("key"))
    stored_keys = Counter(r["key"] for r in latest.values() if r.get("state") == "stored" and r.get("key"))
    result = {
        "ledger": ledger_path, "candidates": len(latest), "states": dict(states),
        "flow_completeness": _ratio(sum(states[s] for s in TERMINAL_OK), len(latest)),
        "open": open_, "failed": failed, "stored_without_key": stored_no_key,
        "retried": sorted(str(c) for c, n in seen.items() if n > 1),
        "stored_key_collisions": sorted(k for k, n in stored_keys.items() if n > 1),
    }
    if db:
        nodes, _, _ = load_graph(db, renter, app)
        keys = set(nodes)
        if classes:
            keys = {k for k in keys if k.split(":", 1)[0] in classes}
        result["db"] = db
        result["stored_missing_in_db"] = sorted(set(stored_keys) - set(nodes))
        result["db_untracked"] = sorted(keys - set(stored_keys))
    return result


def ledger_ok(d: dict) -> bool:
    return not (d["open"] or d["failed"] or d["stored_without_key"]
                or d.get("stored_missing_in_db") or d.get("db_untracked"))


def md_ledger(d: dict) -> str:
    lines = [f"# 台账对账：{d['ledger']}", "",
             f"候选 {d['candidates']}，流转完整率 {d['flow_completeness']}，状态分布 {d['states']}", ""]
    for title, items in (("未终结", d["open"]), ("失败", [f"{x['candidate']}：{x['reason']}" for x in d["failed"]]),
                         ("已入库但缺业务键", d["stored_without_key"]),
                         ("台账说已入库、db 中没有", d.get("stored_missing_in_db", [])),
                         ("db 中有、台账没有记录", d.get("db_untracked", [])),
                         ("多个候选入库为同一业务键（可能合并，也可能重复）", d["stored_key_collisions"])):
        if items:
            lines += [f"## {title}", ""] + [f"- `{x}`" for x in items] + [""]
    lines.append("对账通过。" if ledger_ok(d) else "对账未通过。")
    return "\n".join(lines) + "\n"


# ---------- crosscheck ----------

def _keys_from_records(records) -> set[str]:
    out = set()
    for r in records:
        if isinstance(r, str):
            out.add(r)
        else:
            out.add(f"{r['class_code']}:{r['code']}")
    return out


def chapman(n1: int, n2: int, m: int):
    """捕获-再捕获的 Chapman 估计，m=0 时仍有定义。"""
    return round((n1 + 1) * (n2 + 1) / (m + 1) - 1, 1)


def crosscheck(sources: dict[str, set[str]], judged: set[str] | None = None) -> dict:
    names = sorted(sources)
    all_keys = set().union(*sources.values()) if sources else set()
    agreed = sorted(k for k in all_keys if all(k in sources[n] for n in names))
    disagreements = []
    for k in sorted(all_keys):
        inn = [n for n in names if k in sources[n]]
        if len(inn) < len(names) and not (judged and k in judged):
            disagreements.append({"key": k, "in": inn, "missing_from": [n for n in names if n not in inn]})
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            n1, n2 = len(sources[a]), len(sources[b])
            m = len(sources[a] & sources[b])
            est = chapman(n1, n2, m)
            union = len(sources[a] | sources[b])
            pairs.append({"a": a, "b": b, "n_a": n1, "n_b": n2, "overlap": m, "union": union,
                          "estimated_total": est, "estimated_coverage": round(min(union / est, 1.0), 4) if est else None})
    return {
        "sources": {n: len(sources[n]) for n in names}, "union": len(all_keys),
        "agreed": len(agreed), "disagreements": disagreements, "pairs": pairs,
        "note": "估计覆盖率只在两个来源原理独立时有意义",
    }


def md_crosscheck(d: dict) -> str:
    lines = ["# 多来源交叉", "",
             "来源：" + "，".join(f"{n} {c}" for n, c in d["sources"].items()),
             f"合并 {d['union']}，全部来源一致 {d['agreed']}，待裁决分歧 {len(d['disagreements'])}", "",
             "| 来源 A | 来源 B | A | B | 重合 | 合并 | 估计总数 | 估计覆盖率 |", "|---|---|---|---|---|---|---|---|"]
    for p in d["pairs"]:
        lines.append(f"| {p['a']} | {p['b']} | {p['n_a']} | {p['n_b']} | {p['overlap']} | {p['union']} | "
                     f"{p['estimated_total']} | {p['estimated_coverage']} |")
    lines += ["", f"> {d['note']}"]
    if d["disagreements"]:
        lines += ["", "## 分歧", ""]
        lines += [f"- `{x['key']}`：有 {', '.join(x['in'])}；缺 {', '.join(x['missing_from'])}" for x in d["disagreements"]]
    return "\n".join(lines) + "\n"


# ---------- sample ----------

def sample(db: str, per_class: int, seed: int, classes: list[str] | None = None,
           exclude: set[str] | None = None, renter=None, app=None) -> dict:
    import random
    nodes, _, _ = load_graph(db, renter, app)
    by_class = defaultdict(list)
    for k in sorted(nodes):
        cls = k.split(":", 1)[0]
        if classes and cls not in classes:
            continue
        if exclude and k in exclude:
            continue
        by_class[cls].append(k)
    rng = random.Random(seed)
    picked = {}
    for cls, keys in sorted(by_class.items()):
        chosen = rng.sample(keys, min(per_class, len(keys)))
        picked[cls] = [{"key": k, "name": nodes[k].get("name"), "description": nodes[k].get("description"),
                        "source_evidence": nodes[k].get("source_evidence")} for k in sorted(chosen)]
    return {"db": db, "seed": seed, "per_class": per_class,
            "population": {c: len(v) for c, v in by_class.items()}, "sample": picked}


def md_sample(d: dict) -> str:
    lines = [f"# 抽查样本：{d['db']}（种子 {d['seed']}）", ""]
    for cls, items in d["sample"].items():
        lines += [f"## {cls}（从 {d['population'][cls]} 条中抽 {len(items)} 条）", ""]
        lines += [f"- `{x['key']}` {x['name']}" for x in items] + [""]
    return "\n".join(lines)


def gold_keys(gold_path: str) -> set[str]:
    g = load_json(gold_path)
    nodes = g.get("nodes", {})
    return {_gold_key(x) for x in nodes.get("positive", []) + nodes.get("negative", [])}


# ---------- contract-diff ----------

def load_contract_dir(root: str) -> dict[str, dict]:
    out = {}
    for p in sorted(Path(root).rglob("contract.json")):
        c = load_json(p)
        name = c.get("skill")
        if not name:
            sys.exit(f"契约缺少 skill 字段：{p}")
        if name in out:
            sys.exit(f"skill 名重复：{name}（{out[name]['_path']} 与 {p}）")
        c["_path"] = str(p)
        out[name] = c
    return out


def _produces(c) -> dict:
    return c.get("produces", {}) or {}


def build_graph(contracts: dict[str, dict]) -> dict[str, set[str]]:
    """返回 上游 -> 下游集合。consumes 中可写 skill 名，或 "class:<类>"（读该类的全部产出者）。
    gate 角色（db-init）是所有写入的关口：它的下游是全部写表的 skill。"""
    producers = defaultdict(set)
    for name, c in contracts.items():
        for cls in _produces(c).get("classes", []):
            producers[cls].add(name)
    down = defaultdict(set)
    for name, c in contracts.items():
        for dep in c.get("consumes", []):
            if dep.startswith("class:"):
                for p in producers.get(dep[6:], ()):
                    if p != name:
                        down[p].add(name)
            elif dep in contracts and dep != name:
                down[dep].add(name)
        if c.get("role") == "gate":
            for other, oc in contracts.items():
                if other != name and oc.get("writes_tables"):
                    down[name].add(other)
    return down


def find_cycle(contracts, down) -> list[str] | None:
    color, stack = {}, []

    def visit(n):
        color[n] = 1
        stack.append(n)
        for m in sorted(down.get(n, ())):
            if color.get(m) == 1:
                return stack[stack.index(m):] + [m]
            if color.get(m) is None:
                r = visit(m)
                if r:
                    return r
        color[n] = 2
        stack.pop()
        return None

    for n in sorted(contracts):
        if color.get(n) is None:
            r = visit(n)
            if r:
                return r
    return None


def topo_order(names: set[str], down) -> list[str]:
    indeg = {n: 0 for n in names}
    for n in names:
        for m in down.get(n, ()):
            if m in names:
                indeg[m] += 1
    ready = sorted(n for n, d in indeg.items() if d == 0)
    out = []
    while ready:
        n = ready.pop(0)
        out.append(n)
        for m in sorted(down.get(n, ())):
            if m in names:
                indeg[m] -= 1
                if indeg[m] == 0:
                    ready.append(m)
                    ready.sort()
    return out


def contract_diff(old: dict[str, dict], new: dict[str, dict], changed_impl: list[str] | None = None) -> dict:
    changes = []

    def add(category, kind, skills, detail, **extra):
        changes.append({"id": f"K{len(changes) + 1:03d}", "category": category, "kind": kind,
                        "skills": list(skills), "detail": detail, **extra})

    for s in sorted(new.keys() - old.keys()):
        add("new-skill", "skill_added", [s], "新 skill，需要评测计划")
    for s in sorted(old.keys() - new.keys()):
        add("breaking", "skill_removed", [s], "读取它的下游都要适配")

    for s in sorted(old.keys() & new.keys()):
        a, b = old[s], new[s]
        pa, pb = _produces(a), _produces(b)
        for cls in sorted(set(pb.get("classes", [])) - set(pa.get("classes", []))):
            add("new-output", "class_added", [s], f"开始产出 {cls}", target=cls)
        for cls in sorted(set(pa.get("classes", [])) - set(pb.get("classes", []))):
            add("breaking", "class_removed", [s], f"不再产出 {cls}", target=cls)
        for f in sorted(set(pb.get("node_fields", [])) - set(pa.get("node_fields", []))):
            add("additive", "field_added", [s], f"开始填写 {f}", target=f)
        for f in sorted(set(pa.get("node_fields", [])) - set(pb.get("node_fields", []))):
            add("breaking", "field_removed", [s], f"不再填写 {f}", target=f)
        ma, mb = pa.get("metadata_keys", {}) or {}, pb.get("metadata_keys", {}) or {}
        for cls in sorted(set(ma) | set(mb)):
            ka, kb = set(ma.get(cls, [])), set(mb.get(cls, []))
            for k in sorted(kb - ka):
                add("additive", "metadata_key_added", [s], f"{cls} 开始写入 {k}", target=f"{cls}.{k}")
            for k in sorted(ka - kb):
                add("breaking", "metadata_key_removed", [s], f"{cls} 不再写入 {k}", target=f"{cls}.{k}")
        ra = {(r["from"], r["to"]) for r in pa.get("relations", [])}
        rb = {(r["from"], r["to"]) for r in pb.get("relations", [])}
        for r in sorted(rb - ra):
            add("new-output", "relation_added", [s], f"开始产出关系 {r[0]}→{r[1]}", target=list(r))
        for r in sorted(ra - rb):
            add("breaking", "relation_removed", [s], f"不再产出关系 {r[0]}→{r[1]}", target=list(r))
        ca, cb = set(a.get("consumes", [])), set(b.get("consumes", []))
        if ca != cb:
            add("topology", "consumes_changed", [s], "读取的上游变了", added=sorted(cb - ca), removed=sorted(ca - cb))
        if a.get("role") != b.get("role"):
            add("topology", "role_changed", [s], f"角色 {a.get('role')} → {b.get('role')}")
        if set(a.get("writes_tables", [])) != set(b.get("writes_tables", [])):
            add("topology", "writes_tables_changed", [s], "写入的表变了")

    def producers_of(cs):
        m = defaultdict(set)
        for n, c in cs.items():
            for cls in _produces(c).get("classes", []):
                m[cls].add(n)
        return m

    po, pn = producers_of(old), producers_of(new)
    overlaps = []
    for cls, ps in sorted(pn.items()):
        if len(ps) > 1 and ps != po.get(cls, set()):
            overlaps.append({"class": cls, "producers": sorted(ps), "before": sorted(po.get(cls, set()))})
            add("overlap", "output_overlap", sorted(ps), f"{cls} 有多个产出者，业务键可能冲突", target=cls)

    down_new, down_old = build_graph(new), build_graph(old)
    cycle = find_cycle(new, down_new)

    # 影响闭包：契约或实现有变化的 skill，加上它们的全部下游。被删除的 skill 用旧图找下游。
    seeds = {s for c in changes for s in c["skills"]}
    unknown_impl = []
    for s in changed_impl or []:
        if s in new:
            seeds.add(s)
        else:
            unknown_impl.append(s)
    closure, frontier = set(), list(seeds)
    while frontier:
        n = frontier.pop()
        if n in closure:
            continue
        closure.add(n)
        frontier.extend(down_new.get(n, ()))
        if n not in new:
            frontier.extend(down_old.get(n, ()))
    closure_new = {n for n in closure if n in new}

    return {
        "summary": dict(Counter(c["category"] for c in changes)),
        "changes": changes,
        "overlaps": overlaps,
        "cycle": cycle,
        "needs_human": [c["id"] for c in changes if c["category"] in ("overlap", "breaking", "new-skill")],
        "seeds": sorted(seeds),
        "closure": [] if cycle else topo_order(closure_new, down_new),
        "removed": sorted(closure - closure_new),
        "unknown_changed": unknown_impl,
    }


def md_contract_diff(d: dict) -> str:
    lines = ["# 契约差异与影响闭包", ""]
    if d["cycle"]:
        lines += [f"> **依赖有环**：{' → '.join(d['cycle'])}。必须先消除环，才能计算闭包。", ""]
    lines += ["| 编号 | 类别 | 变化 | skill | 说明 |", "|---|---|---|---|---|"]
    lines += [f"| {c['id']} | `{c['category']}` | {c['kind']} | {', '.join(c['skills'])} | {c['detail']} |"
              for c in d["changes"]]
    if not d["changes"]:
        lines.append("| - | - | 契约无变化 | - | - |")
    lines += ["", f"变更起点：{', '.join(d['seeds']) or '无'}",
              f"影响闭包（按依赖顺序）：{' → '.join(d['closure']) or '无'}"]
    if d["removed"]:
        lines.append(f"被删除的 skill：{', '.join(d['removed'])}")
    if d["unknown_changed"]:
        lines.append(f"> --changed 中有新契约里不存在的 skill：{', '.join(d['unknown_changed'])}")
    if d["overlaps"]:
        lines += ["", "## 产出重叠（需要人决定合并、分工还是替换）", ""]
        lines += [f"- {o['class']}：{', '.join(o['producers'])}（原为 {', '.join(o['before']) or '无'}）"
                  for o in d["overlaps"]]
    return "\n".join(lines) + "\n"


# ---------- compare ----------

def _majority_graph(dbs: list[str], renter=None, app=None):
    """统计每个条目在多少次运行中出现，并收集各次的节点行。"""
    n_cnt, r_cnt, rows = Counter(), Counter(), defaultdict(list)
    for db in dbs:
        nodes, rels, _ = load_graph(db, renter, app)
        n_cnt.update(nodes.keys())
        r_cnt.update(rels.keys())
        for k, row in nodes.items():
            rows[k].append(row)
    return n_cnt, r_cnt, rows


def _status(present: bool, k, pos, neg) -> str:
    if k in pos:
        return "ok" if present else "missed"
    if k in neg:
        return "false_positive" if present else "ok"
    return "unjudged" if present else "absent"


def _fields_ok(k, rows, gpos) -> bool | None:
    """正例的字段在多数运行中都正确则为 True；没有字段要求时为 None。"""
    spec = gpos.get(k, {}).get("fields")
    if not spec or not rows:
        return None
    good = sum(1 for r in rows if all(_field_value(r, f) == v for f, v in spec.items()))
    return good * 2 > len(rows)


def compare(a_dbs: list[str], b_dbs: list[str], gold_path: str, classes=None, renter=None, app=None) -> dict:
    gold = load_json(gold_path)
    gpos = {_gold_key(x): x for x in gold.get("nodes", {}).get("positive", [])}
    gneg = {_gold_key(x) for x in gold.get("nodes", {}).get("negative", [])}
    rpos = {_rel_key(x) for x in gold.get("relations", {}).get("positive", [])}
    rneg = {_rel_key(x) for x in gold.get("relations", {}).get("negative", [])}
    an, ar, arows = _majority_graph(a_dbs, renter, app)
    bn, br, brows = _majority_graph(b_dbs, renter, app)
    na, nb = len(a_dbs), len(b_dbs)

    def keep(k):
        return not classes or k.split(":", 1)[0] in classes

    bad = {"missed", "false_positive"}
    gains, losses, new_unj, dropped_unj, unstable = [], [], [], [], []
    per_class = defaultdict(lambda: {"gains": 0, "losses": 0, "new_unjudged": 0})
    for k in sorted(k for k in set(an) | set(bn) | set(gpos) | gneg if keep(k)):
        pa, pb = an[k] * 2 > na, bn[k] * 2 > nb
        if 0 < an[k] < na or 0 < bn[k] < nb:
            unstable.append({"key": k, "a_seen": f"{an[k]}/{na}", "b_seen": f"{bn[k]}/{nb}"})
        sa, sb = _status(pa, k, gpos, gneg), _status(pb, k, gpos, gneg)
        if sa == sb == "ok" and k in gpos:
            fa, fb = _fields_ok(k, arows[k], gpos), _fields_ok(k, brows[k], gpos)
            sa = "field_wrong" if fa is False else sa
            sb = "field_wrong" if fb is False else sb
        cls = k.split(":", 1)[0]
        item = {"key": k, "a": sa, "b": sb, "a_seen": f"{an[k]}/{na}", "b_seen": f"{bn[k]}/{nb}"}
        wrong = bad | {"field_wrong"}
        if sa in wrong and sb == "ok":
            gains.append(item)
            per_class[cls]["gains"] += 1
        elif sa == "ok" and sb in wrong:
            losses.append(item)
            per_class[cls]["losses"] += 1
        elif sb == "unjudged" and sa != "unjudged":
            new_unj.append(item)
            per_class[cls]["new_unjudged"] += 1
        elif sa == "unjudged" and sb != "unjudged":
            dropped_unj.append(item)

    rel = {"gains": [], "losses": [], "new_unjudged": []}
    for k in sorted(set(ar) | set(br) | rpos | rneg):
        if classes and not (keep(k[0]) or keep(k[1])):
            continue
        sa = _status(ar[k] * 2 > na, k, rpos, rneg)
        sb = _status(br[k] * 2 > nb, k, rpos, rneg)
        if sa in bad and sb == "ok":
            rel["gains"].append(list(k))
        elif sa == "ok" and sb in bad:
            rel["losses"].append(list(k))
        elif sb == "unjudged" and sa != "unjudged":
            rel["new_unjudged"].append(list(k))

    return {
        "a": a_dbs, "b": b_dbs, "gold": gold_path, "rule": "出现次数超过一半的运行才算产出",
        "per_class": dict(sorted(per_class.items())),
        "nodes": {"gains": gains, "losses": losses, "new_unjudged": new_unj,
                  "dropped_unjudged": dropped_unj, "unstable": unstable},
        "relations": rel,
    }


def md_compare(d: dict) -> str:
    n, r = d["nodes"], d["relations"]
    lines = ["# 主线与提案逐条对比", "",
             f"主线 {len(d['a'])} 次运行，提案 {len(d['b'])} 次运行；{d['rule']}。", "",
             f"节点：收益 {len(n['gains'])}，退化 {len(n['losses'])}，新增未判定 {len(n['new_unjudged'])}，"
             f"不稳定 {len(n['unstable'])}",
             f"关系：收益 {len(r['gains'])}，退化 {len(r['losses'])}，新增未判定 {len(r['new_unjudged'])}", "",
             "| 类 | 收益 | 退化 | 新增未判定 |", "|---|---|---|---|"]
    lines += [f"| {c} | {v['gains']} | {v['losses']} | {v['new_unjudged']} |" for c, v in d["per_class"].items()]
    for title, items in (("退化", n["losses"]), ("收益", n["gains"]), ("新增未判定（待裁决）", n["new_unjudged"])):
        if items:
            lines += ["", f"## {title}", ""]
            lines += [f"- `{x['key']}`：{x['a']} → {x['b']}（主线 {x['a_seen']}，提案 {x['b_seen']}）" for x in items]
    if r["losses"]:
        lines += ["", "## 关系退化", ""] + [f"- `{a}` → `{b}`" for a, b in r["losses"]]
    return "\n".join(lines) + "\n"


# ---------- stale ----------

def downstream_closure(seeds: set[str], contracts: dict[str, dict]) -> set[str]:
    down = build_graph(contracts)
    out, frontier = set(), list(seeds)
    while frontier:
        n = frontier.pop()
        if n in out:
            continue
        out.add(n)
        frontier.extend(down.get(n, ()))
    return out


def stale(reports: list[dict], target: dict, changed: set[str], contracts: dict[str, dict]) -> dict:
    """reports：各报告的评测基点（见 FORMATS.md），带 _path。
    target：目标基点，只用到 metamodel_version 和 fixtures。
    changed：本次基点变化中发生改动的 skill（来自 contract-diff 的起点、impact 的必须改与未知）。
    报告失效的条件：它覆盖的 skill 与变化的影响闭包有交集，或它用到的样本提交变了。"""
    closure = downstream_closure(changed, contracts) if changed else set()
    unknown = sorted(changed - set(contracts))
    results = []
    for r in reports:
        covered = set(r.get("closure", []))
        reasons, rerun = [], sorted(covered & closure)
        if rerun:
            reasons.append("覆盖的 skill 落在变化的影响闭包中")
        tf = target.get("fixtures", {})
        moved = sorted(f for f, c in r.get("fixtures", {}).items() if f in tf and tf[f] != c)
        if moved:
            reasons.append(f"样本提交变了：{', '.join(moved)}")
            rerun = sorted(covered)
        mv_old, mv_new = r.get("metamodel_version"), target.get("metamodel_version")
        if mv_new and mv_old != mv_new and not rerun:
            reasons.append(f"元模型版本 {mv_old} → {mv_new}，但覆盖的 skill 不在影响闭包中，结论保留")
        results.append({"report": r.get("_path"), "stale": bool(rerun), "rerun": rerun, "reasons": reasons})
    return {
        "changed": sorted(changed), "closure": sorted(closure), "unknown_skills": unknown,
        "stale": [x for x in results if x["stale"]], "valid": [x for x in results if not x["stale"]],
    }


def md_stale(d: dict) -> str:
    lines = ["# 失效范围", "", f"变化的 skill：{', '.join(d['changed']) or '无'}",
             f"影响闭包：{', '.join(d['closure']) or '无'}", ""]
    if d["unknown_skills"]:
        lines += [f"> 契约中不存在的 skill：{', '.join(d['unknown_skills'])}。无法计算它们的下游，按全部失效处理更稳妥。", ""]
    lines += [f"## 失效（{len(d['stale'])}）", ""]
    lines += [f"- `{x['report']}`：重测 {', '.join(x['rerun'])}；{'；'.join(x['reasons'])}" for x in d["stale"]] or ["无"]
    lines += ["", f"## 仍然有效（{len(d['valid'])}）", ""]
    lines += [f"- `{x['report']}`" + (f"：{'；'.join(x['reasons'])}" if x["reasons"] else "") for x in d["valid"]] or ["无"]
    return "\n".join(lines) + "\n"


# ---------- artifact-diff ----------
# 无版本记录的产物对比：两个 db 的挖掘版本都不可考，只能从产物本身对齐。
# 计算顺序：表结构 → 键重叠探查 → 条目对齐（键 → code → 内容）→ 类 → 字段（列与 metadata 键）→ 关系。
# 后一步依赖前一步的对齐结果，置信度随之传递。

ARTIFACT_DEFAULTS = {"min_agreement": 0.9, "min_pairs": 5, "min_distinct": 3,
                     "class_share": 0.8, "fill_drop": 0.3, "samples": 5, "max_pairs": 5000}
NON_FIELD_COLUMNS = {"metagraph_id", "created_by", "creation_date", "last_updated_by", "last_update_date",
                     "delete_flag", "class_code", "code", "metadata_content"}
REL_TYPE_COLUMNS = ("relation_type", "rel_type", "relation_code", "type")
SCOPE_COLUMNS = ("renter_id", "application_code")
EMPTY_VALUES = {"", "[]", "{}", "null"}
META_PREFIX = "metadata_content."


def _nv(v):
    """规范化取值：空值统一为 None，JSON 文本排序键后比较。"""
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False, sort_keys=True)
    elif isinstance(v, str):
        v = norm_json(v.strip())
    else:
        v = str(v)
    return None if v in EMPTY_VALUES else v


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _db_schema(con) -> dict:
    out = {}
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                               "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        out[name] = {c[1]: {"type": (c[2] or "").upper(), "notnull": bool(c[3]), "pk": bool(c[5])}
                     for c in con.execute(f"PRAGMA table_info({_qi(name)})")}
    return out


def _table_fill(con, table: str, cols: dict) -> dict:
    """每列非空占比；有 delete_flag 时只算未删除的行。"""
    where = " WHERE delete_flag = 'N'" if "delete_flag" in cols else ""
    names = list(cols)
    parts = ["COUNT(*)"] + [
        f"SUM(CASE WHEN {_qi(c)} IS NULL OR TRIM(CAST({_qi(c)} AS TEXT)) IN ('', '[]', '{{}}', 'null') "
        f"THEN 0 ELSE 1 END)" for c in names]
    row = con.execute(f"SELECT {', '.join(parts)} FROM {_qi(table)}{where}").fetchone()
    total = row[0]
    return {"rows": total, "fill": {c: (round((row[i + 1] or 0) / total, 4) if total else None)
                                    for i, c in enumerate(names)}}


def _evidence_sig(raw):
    try:
        ev = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return set(), set()
    items = ev if isinstance(ev, list) else [ev] if isinstance(ev, dict) else []
    paths, snippets = set(), set()
    for e in items:
        if isinstance(e, dict):
            if e.get("path"):
                paths.add(str(e["path"]))
            if e.get("snippet"):
                snippets.add(_ws(str(e["snippet"])))
    return paths, snippets


def _aliases(raw) -> set[str]:
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return set()
    return {str(x).strip() for x in v if str(x).strip()} if isinstance(v, list) else set()


def _load_artifact(db: str, node_table: str, rel_table: str, filters: list[tuple[str, str]]) -> dict:
    con = connect(db)
    schema = _db_schema(con)
    side = {"db": db, "schema": schema, "tables": {t: _table_fill(con, t, c) for t, c in schema.items()},
            "blocked": None, "scope_values": {}, "nodes": {}, "fields": {}, "rels": {}, "rel_type_column": None,
            "integrity": {"duplicate_keys": [], "empty_keys": 0, "dangling_relations": 0}}
    cols = schema.get(node_table)
    if cols is None or not {"class_code", "code"} <= cols.keys():
        side["blocked"] = f"缺少节点表 {node_table} 或其 class_code / code 列"
        con.close()
        return side
    live = "delete_flag = 'N'" if "delete_flag" in cols else "1 = 1"
    for c in SCOPE_COLUMNS:
        if c in cols:
            side["scope_values"][c] = {str(v): n for v, n in con.execute(
                f"SELECT {_qi(c)}, COUNT(*) FROM {_qi(node_table)} WHERE {live} GROUP BY 1 ORDER BY 2 DESC LIMIT 10")}
    where, params = [live], []
    for c, v in filters:
        if c not in cols:
            side["blocked"] = f"筛选列 {c} 不在节点表中"
            con.close()
            return side
        where.append(f"{_qi(c)} = ?")
        params.append(v)
    field_cols = [c for c in cols if c not in NON_FIELD_COLUMNS]
    id_to_key = {}
    for r in con.execute(f"SELECT * FROM {_qi(node_table)} WHERE {' AND '.join(where)}", params):
        r = dict(r)
        if not r.get("class_code") or not r.get("code"):
            side["integrity"]["empty_keys"] += 1
            continue
        k = node_key(r)
        if k in side["nodes"]:
            side["integrity"]["duplicate_keys"].append(k)
        side["nodes"][k] = r
        if "metagraph_id" in r:
            id_to_key[r["metagraph_id"]] = k
        f = {c: _nv(r.get(c)) for c in field_cols}
        try:
            meta = json.loads(r.get("metadata_content") or "{}")
        except (TypeError, ValueError):
            meta = {}
        if isinstance(meta, dict):
            for mk, mv in meta.items():
                f[META_PREFIX + str(mk)] = _nv(mv)
        side["fields"][k] = f
    rcols = schema.get(rel_table, {})
    if id_to_key and {"source_metagraph_id", "target_metagraph_id"} <= rcols.keys():
        side["rel_type_column"] = next((c for c in REL_TYPE_COLUMNS if c in rcols), None)
        rwhere = ["delete_flag = 'N'"] if "delete_flag" in rcols else ["1 = 1"]
        rparams = []
        for c, v in filters:
            if c in rcols:
                rwhere.append(f"{_qi(c)} = ?")
                rparams.append(v)
        for r in con.execute(f"SELECT * FROM {_qi(rel_table)} WHERE {' AND '.join(rwhere)}", rparams):
            s, t = id_to_key.get(r["source_metagraph_id"]), id_to_key.get(r["target_metagraph_id"])
            if s is None or t is None:
                side["integrity"]["dangling_relations"] += 1
                continue
            typ = r[side["rel_type_column"]] if side["rel_type_column"] else None
            side["rels"][(s, t, None if typ is None else str(typ))] = dict(r)
    con.close()
    return side


def _align_nodes(a: dict, b: dict) -> dict:
    """三级对齐：业务键全等 → code 相同、类不同 → 内容相似。只收一对一的匹配，其余记为有歧义。"""
    pairs, ambiguous = {}, []
    for k in sorted(a["nodes"].keys() & b["nodes"].keys()):
        pairs[k] = (k, "key")
    rest_b = set(b["nodes"]) - set(pairs)
    by_code = defaultdict(list)
    for kb in sorted(rest_b):
        by_code[kb.split(":", 1)[1]].append(kb)
    for ka in sorted(set(a["nodes"]) - set(pairs)):
        cands = [kb for kb in by_code.get(ka.split(":", 1)[1], []) if kb in rest_b]
        if len(cands) == 1:
            pairs[ka] = (cands[0], "code")
            rest_b.discard(cands[0])
        elif cands:
            ambiguous.append({"a": ka, "b": cands, "tier": "code"})

    def sig(row):
        paths, snippets = _evidence_sig(row.get("source_evidence"))
        name = _nv(row.get("name"))
        return {"name": name, "paths": paths, "snippets": snippets,
                "aliases": _aliases(row.get("aliases")) | ({name} if name else set())}

    sb = {kb: sig(b["nodes"][kb]) for kb in rest_b}
    idx = defaultdict(set)
    for kb, s in sb.items():
        for token in [("n", s["name"])] + [("p", p) for p in s["paths"]] + [("a", x) for x in s["aliases"]]:
            if token[1]:
                idx[token].add(kb)
    chosen = {}
    for ka in sorted(set(a["nodes"]) - set(pairs)):
        if any(x["a"] == ka for x in ambiguous):
            continue
        s = sig(a["nodes"][ka])
        cands = set()
        for token in [("n", s["name"])] + [("p", p) for p in s["paths"]] + [("a", x) for x in s["aliases"]]:
            cands |= idx.get(token, set())
        scored = []
        for kb in cands:
            t = sb[kb]
            score = (2 if s["name"] and s["name"] == t["name"] else 0) + (2 if s["paths"] & t["paths"] else 0) \
                + (1 if s["snippets"] & t["snippets"] else 0) + (1 if s["aliases"] & t["aliases"] else 0)
            if score >= 2:
                scored.append((score, kb))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if not scored:
            continue
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            ambiguous.append({"a": ka, "b": [kb for sc, kb in scored if sc == scored[0][0]], "tier": "content"})
            continue
        chosen[ka] = (scored[0][1], scored[0][0])
    used = Counter(kb for kb, _ in chosen.values())
    for ka, (kb, score) in sorted(chosen.items()):
        if used[kb] > 1:
            ambiguous.append({"a": ka, "b": [kb], "tier": "content", "reason": "多个旧条目指向同一新条目"})
        else:
            pairs[ka] = (kb, "content")
    return {"pairs": pairs, "ambiguous": ambiguous}


def _fill(side: dict, field: str, keys=None) -> float | None:
    keys = list(side["fields"]) if keys is None else keys
    if not keys:
        return None
    return round(sum(1 for k in keys if side["fields"][k].get(field) is not None) / len(keys), 4)


def _map_classes(a, b, pairs, opts) -> dict:
    ca = Counter(k.split(":", 1)[0] for k in a["nodes"])
    cb = Counter(k.split(":", 1)[0] for k in b["nodes"])
    flows = defaultdict(Counter)
    for ka, (kb, _) in pairs.items():
        flows[ka.split(":", 1)[0]][kb.split(":", 1)[0]] += 1
    rows, targets = [], set()
    for c in sorted(ca):
        matched = sum(flows[c].values())
        top = flows[c].most_common(1)
        row = {"class": c, "count_a": ca[c], "count_b": cb.get(c, 0), "flows": dict(flows[c]), "matched": matched}
        if c in cb:
            row["status"] = "kept"
            row["to"] = c
        elif not matched:
            row["status"] = "removed"
        elif top and top[0][1] / ca[c] >= opts["class_share"]:
            row.update(status="renamed", to=top[0][0], share=round(top[0][1] / ca[c], 4), count_b=cb[top[0][0]])
        else:
            row["status"] = "split"
        if row.get("to"):
            targets.add(row["to"])
        rows.append(row)
    for c in sorted(cb.keys() - ca.keys()):
        if c not in targets:
            rows.append({"class": c, "count_a": 0, "count_b": cb[c], "status": "added"})
    return {"rows": rows, "map": {r["class"]: r.get("to") for r in rows if r.get("count_a")}}


def _pairs_for_fields(pairs: dict, opts) -> list[tuple[str, str]]:
    plist = sorted((ka, kb) for ka, (kb, _) in pairs.items())
    if len(plist) > opts["max_pairs"]:
        plist = sorted(random.Random(0).sample(plist, opts["max_pairs"]))
    return plist


def _agreement(a, b, plist, f, g, contain=False):
    vals = [(a["fields"][ka].get(f), b["fields"][kb].get(g)) for ka, kb in plist]
    if contain:
        vals = [(x, y) for x, y in vals if x is not None and y is not None and len(y) >= 2]
        hit = sum(1 for x, y in vals if y != x and y in x)
    else:
        vals = [(x, y) for x, y in vals if x is not None]
        hit = sum(1 for x, y in vals if x == y)
    distinct = len({x for x, _ in vals})
    return {"pairs": len(vals), "agreement": round(hit / len(vals), 4) if vals else None, "distinct": distinct}


def _passes(ev, opts, need_distinct=True):
    return (ev["pairs"] >= opts["min_pairs"] and ev["agreement"] is not None
            and ev["agreement"] >= opts["min_agreement"]
            and (not need_distinct or ev["distinct"] >= opts["min_distinct"]))


def _loc(field: str) -> str:
    return "metadata" if field.startswith(META_PREFIX) else "column"


def _map_fields(a, b, plist, opts) -> dict:
    def universe(side, table_cols):
        u = {c for c in table_cols if c not in NON_FIELD_COLUMNS}
        for f in side["fields"].values():
            u |= {k for k in f if k.startswith(META_PREFIX)}
        return u

    ua = universe(a, a["schema"].get(a["_node_table"], {}))
    ub = universe(b, b["schema"].get(b["_node_table"], {}))
    only_a, only_b = sorted(ua - ub), sorted(ub - ua)
    rows, used_b, unresolved_a, ambiguous = [], set(), [], []
    for f in only_a:
        fa = _fill(a, f)
        if not fa:
            rows.append({"field": f, "status": "removed-empty", "fill_a": fa, "fill_b": None})
            continue
        cands = []
        for g in only_b:
            ev = _agreement(a, b, plist, f, g)
            if _passes(ev, opts):
                cands.append((ev["agreement"], g, ev))
        cands.sort(key=lambda x: (-x[0], x[1]))
        if len(cands) > 1 and cands[0][0] == cands[1][0]:
            ambiguous.append({"field": f, "candidates": [g for ag, g, _ in cands if ag == cands[0][0]],
                              "fill_a": fa})
            continue
        if cands:
            _, g, ev = cands[0]
            used_b.add(g)
            rows.append({"field": f, "status": "renamed" if _loc(f) == _loc(g) else "moved", "to": g,
                         "fill_a": fa, "fill_b": _fill(b, g), "evidence": ev})
        else:
            unresolved_a.append(f)
    free_b = [g for g in only_b if g not in used_b]
    split_used = set()
    for f in list(unresolved_a):
        parts = [(g, ev) for g in free_b if g not in split_used
                 for ev in [_agreement(a, b, plist, f, g, contain=True)] if _passes(ev, opts, need_distinct=False)]
        if len(parts) >= 2:
            split_used |= {g for g, _ in parts}
            unresolved_a.remove(f)
            rows.append({"field": f, "status": "split", "to": [g for g, _ in parts], "fill_a": _fill(a, f),
                         "evidence": {g: ev for g, ev in parts}})
    free_b = [g for g in free_b if g not in split_used]
    for g in list(free_b):
        parts = []
        for f in unresolved_a:
            ev = _agreement(b, a, [(kb, ka) for ka, kb in plist], g, f, contain=True)
            if _passes(ev, opts, need_distinct=False):
                parts.append((f, ev))
        if len(parts) >= 2:
            free_b.remove(g)
            for f, _ in parts:
                unresolved_a.remove(f)
            rows.append({"field": g, "status": "merged", "from": [f for f, _ in parts], "fill_b": _fill(b, g),
                         "evidence": {f: ev for f, ev in parts}})
    for f in unresolved_a:
        rows.append({"field": f, "status": "removed", "fill_a": _fill(a, f), "fill_b": None})
    for g in free_b:
        rows.append({"field": g, "status": "added", "fill_a": None, "fill_b": _fill(b, g)})
    for f in sorted(ua & ub):
        rows.append({"field": f, "status": "kept", "fill_a": _fill(a, f), "fill_b": _fill(b, f)})
    rows.sort(key=lambda r: (r["status"] == "kept", r["field"]))
    return {"rows": rows, "ambiguous": ambiguous, "pairs_used": len(plist)}


def _value_changes(a, b, plist, field_rows, opts) -> list[dict]:
    # 证据随代码版本变化（行号、路径）是常态，不算值变化
    kept = [r["field"] for r in field_rows if r["status"] == "kept" and r["field"] != "source_evidence"]
    stats = defaultdict(lambda: {"compared": 0, "changed": 0, "samples": []})
    for ka, kb in plist:
        fa, fb = a["fields"][ka], b["fields"][kb]
        cls = ka.split(":", 1)[0]
        for f in kept:
            x, y = fa.get(f), fb.get(f)
            if x is None and y is None:
                continue
            s = stats[(cls, f)]
            s["compared"] += 1
            if x != y:
                s["changed"] += 1
                if len(s["samples"]) < opts["samples"]:
                    s["samples"].append({"a": ka, "b": kb, "before": x, "after": y})
    out = [{"class": c, "field": f, **s, "rate": round(s["changed"] / s["compared"], 4)}
           for (c, f), s in stats.items() if s["changed"]]
    return sorted(out, key=lambda r: (-r["changed"], r["class"], r["field"]))


def _metadata_by_class(a, b, class_map) -> list[dict]:
    out = []
    for ca, cb in sorted((c, t) for c, t in class_map.items() if t):
        ka = [k for k in a["fields"] if k.split(":", 1)[0] == ca]
        kb = [k for k in b["fields"] if k.split(":", 1)[0] == cb]
        keys_a = {f for k in ka for f in a["fields"][k] if f.startswith(META_PREFIX)}
        keys_b = {f for k in kb for f in b["fields"][k] if f.startswith(META_PREFIX)}
        diff = [{"key": f[len(META_PREFIX):], "fill_a": _fill(a, f, ka) if f in keys_a else None,
                 "fill_b": _fill(b, f, kb) if f in keys_b else None} for f in sorted(keys_a ^ keys_b)]
        if diff:
            out.append({"class_a": ca, "class_b": cb, "keys": diff})
    return out


def _item_fates(a, b, pairs, ambiguous, opts) -> list[dict]:
    n = opts["samples"]
    amb = {x["a"] for x in ambiguous}
    per = defaultdict(lambda: {"kept": [], "moved": defaultdict(list), "suspect": [], "ambiguous": [],
                               "removed": [], "added": []})
    for ka in sorted(a["nodes"]):
        cls = ka.split(":", 1)[0]
        if ka in pairs:
            kb, tier = pairs[ka]
            if tier == "content":
                per[cls]["suspect"].append(f"{ka} → {kb}")
            elif kb.split(":", 1)[0] != cls:
                per[cls]["moved"][kb.split(":", 1)[0]].append(f"{ka} → {kb}")
            else:
                per[cls]["kept"].append(ka)
        elif ka in amb:
            per[cls]["ambiguous"].append(ka)
        else:
            per[cls]["removed"].append(ka)
    hit_b = {kb for kb, _ in pairs.values()}
    for kb in sorted(set(b["nodes"]) - hit_b):
        per[kb.split(":", 1)[0]]["added"].append(kb)
    out = []
    for cls in sorted(per):
        p = per[cls]
        out.append({"class": cls, "kept": len(p["kept"]),
                    "moved": {t: len(v) for t, v in sorted(p["moved"].items())},
                    "suspect": len(p["suspect"]), "ambiguous": len(p["ambiguous"]),
                    "removed": len(p["removed"]), "added": len(p["added"]),
                    "samples": {"moved": [x for v in p["moved"].values() for x in v][:n], "suspect": p["suspect"][:n],
                                "ambiguous": p["ambiguous"][:n], "removed": p["removed"][:n], "added": p["added"][:n]}})
    return out


def _relations(a, b, pairs, opts) -> dict:
    to_b = {ka: kb for ka, (kb, _) in pairs.items()}
    b_by_ends = defaultdict(set)
    for (s, t, typ) in b["rels"]:
        b_by_ends[(s, t)].add(typ)
    hit_b, patterns, type_flows = set(), defaultdict(Counter), defaultdict(Counter)
    samples = defaultdict(list)
    for (s, t, typ) in sorted(a["rels"], key=str):
        pat = (s.split(":", 1)[0], t.split(":", 1)[0], typ)
        sb, tb = to_b.get(s), to_b.get(t)
        if sb is None or tb is None:
            fate = "endpoint_gone"
        elif (sb, tb, typ) in b["rels"]:
            fate = "kept"
            hit_b.add((sb, tb, typ))
        elif b_by_ends.get((sb, tb)):
            fate = "type_changed"
            for tb_typ in b_by_ends[(sb, tb)]:
                type_flows[typ][tb_typ] += 1
                hit_b.add((sb, tb, tb_typ))
        else:
            fate = "missing"
        patterns[pat][fate] += 1
        if fate != "kept" and len(samples[(pat, fate)]) < opts["samples"]:
            samples[(pat, fate)].append([s, t])
    added = Counter()
    for (s, t, typ) in b["rels"]:
        if (s, t, typ) not in hit_b:
            added[(s.split(":", 1)[0], t.split(":", 1)[0], typ)] += 1
    rows = []
    for pat, c in sorted(patterns.items(), key=lambda x: str(x[0])):
        rows.append({"from": pat[0], "to": pat[1], "type": pat[2], "count_a": sum(c.values()), **{
            k: c.get(k, 0) for k in ("kept", "type_changed", "missing", "endpoint_gone")},
            "samples": {f: samples[(pat, f)] for f in ("type_changed", "missing", "endpoint_gone")
                        if samples[(pat, f)]}})
    types_a = {k[2] for k in a["rels"]}
    types_b = {k[2] for k in b["rels"]}
    type_map = []
    for ta in sorted(types_a - types_b, key=str):
        top = type_flows[ta].most_common(1)
        total = sum(patterns[p]["kept"] + patterns[p]["type_changed"] + patterns[p]["missing"]
                    for p in patterns if p[2] == ta)
        if top and total and top[0][1] / total >= opts["class_share"]:
            type_map.append({"type_a": ta, "type_b": top[0][0], "share": round(top[0][1] / total, 4)})
    return {"type_column": [a["rel_type_column"], b["rel_type_column"]], "count_a": len(a["rels"]),
            "count_b": len(b["rels"]), "patterns": rows, "type_renamed": type_map,
            "types_only_a": sorted((t for t in types_a - types_b), key=str),
            "types_only_b": sorted((t for t in types_b - types_a), key=str),
            "added": [{"from": p[0], "to": p[1], "type": p[2], "count": n} for p, n in sorted(added.items(), key=str)]}


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def _findings(r: dict, opts) -> list[dict]:
    """把差异逐条落到影响级（breaking / adapt / info）和性质桶（结构映射、条目去向、值变化、完整性、无法归因）。"""
    out = []

    def add(level, bucket, layer, subject, detail, action, classes=(), fields=(), tables=()):
        out.append({"level": level, "bucket": bucket, "layer": layer, "subject": subject, "detail": detail,
                    "action": action, "touches": {"classes": sorted(set(classes)), "fields": sorted(set(fields)),
                                                  "tables": sorted(set(tables))}})

    s = r["schema"]
    for t in s["tables_only_a"]:
        rows = r["_rows_a"].get(t, 0)
        add("breaking" if rows else "info", "structure", "table", t, f"新库没有这张表（旧库 {rows} 行）",
            "新库没有替代，需另找来源", tables=[t])
    for t in s["tables_only_b"]:
        add("info", "structure", "table", t, "新库新增的表", "无需处理", tables=[t])
    for t, d in s["common"].items():
        if t == r["node_table"]:
            for c in d["type_changed"]:
                add("adapt", "structure", "column", f"{t}.{c['column']}", f"类型 {c['a']} → {c['b']}",
                    f"改按 {c['b']} 类型解析", tables=[t], fields=[c["column"]])
            continue
        for c in d["only_a"]:
            add("breaking" if c["fill_a"] else "info", "structure", "column", f"{t}.{c['column']}",
                f"新库没有这一列（旧库填充率 {_pct(c['fill_a'])}）",
                "新库没有替代" if c["fill_a"] else "旧库本来全空，去掉即可", tables=[t])
        for c in d["only_b"]:
            add("info", "structure", "column", f"{t}.{c['column']}", "新增的列", "无需处理", tables=[t])
        for c in d["type_changed"]:
            add("adapt", "structure", "column", f"{t}.{c['column']}", f"类型 {c['a']} → {c['b']}",
                f"改按 {c['b']} 类型解析", tables=[t])
    for c in r["classes"]["rows"]:
        st = c["status"]
        if st == "renamed":
            add("adapt", "structure", "class", c["class"], f"类码改为 {c['to']}（{_pct(c['share'])} 的条目对得上）",
                f"改用 class_code = '{c['to']}'", classes=[c["class"]])
        elif st == "split":
            add("adapt", "structure", "class", c["class"], f"类码在新库消失，条目分散到 {c['flows']}",
                "按条目去向表逐个对应", classes=[c["class"]])
        elif st == "removed":
            add("breaking", "structure", "class", c["class"], f"类码在新库消失，{c['count_a']} 个条目都没有对应",
                "新库没有替代", classes=[c["class"]])
        elif st == "added":
            add("info", "structure", "class", c["class"], f"新库新增的类（{c['count_b']} 个条目）", "无需处理",
                classes=[c["class"]])
    for f in r["fields"]["rows"]:
        st, name = f["status"], f["field"]
        if st in ("renamed", "moved"):
            ev = f["evidence"]
            add("adapt", "structure", "field", name,
                f"{'改名' if st == 'renamed' else '搬家'}为 {f['to']}（{ev['pairs']} 对条目中一致率 {_pct(ev['agreement'])}）",
                f"改读 {f['to']}", fields=[name])
        elif st == "split":
            add("adapt", "structure", "field", name, f"疑似拆分为 {', '.join(f['to'])}",
                f"改读 {'、'.join(f['to'])}（疑似，先看样例）", fields=[name])
        elif st == "merged":
            add("adapt", "structure", "field", name, f"疑似由 {', '.join(f['from'])} 合并而来",
                f"改读 {name}（疑似，先看样例）", fields=f["from"] + [name])
        elif st == "removed":
            add("breaking", "structure", "field", name, f"新库找不到对应字段（旧库填充率 {_pct(f['fill_a'])}）",
                "新库没有替代", fields=[name])
        elif st == "removed-empty":
            add("info", "structure", "field", name, "新库没有这个字段，但旧库里它本来就全空",
                "旧库本来全空，去掉即可", fields=[name])
        elif st == "added":
            add("info", "structure", "field", name, f"新增字段（填充率 {_pct(f['fill_b'])}）", "无需处理",
                fields=[name])
        elif st == "kept" and f["fill_a"] is not None and f["fill_b"] is not None \
                and f["fill_a"] - f["fill_b"] >= opts["fill_drop"]:
            add("adapt", "structure", "field", name, f"字段还在，但填充率 {_pct(f['fill_a'])} → {_pct(f['fill_b'])}",
                "仍可读，但空值变多了", fields=[name])
    for x in r["fields"]["ambiguous"]:
        add("adapt", "unattributed", "field", x["field"], f"可能改名为 {', '.join(x['candidates'])} 中的一个，无法区分",
            "需人工看样例确定", fields=[x["field"]])
    renamed_to = {c["class"]: c["to"] for c in r["classes"]["rows"] if c["status"] == "renamed"}
    for it in r["items"]:
        cls = it["class"]
        for to, n in it["moved"].items():
            if renamed_to.get(cls) == to:
                continue  # 已在类改名中说明
            add("adapt", "items", "item", cls, f"{n} 个条目搬到类 {to}（code 不变）",
                f"到类 {to} 下按 code 查", classes=[cls, to])
        if it["removed"]:
            add("breaking", "items", "item", cls, f"{it['removed']} 个条目在新库找不到对应",
                "这些条目新库没有，见样例", classes=[cls])
        if it["suspect"]:
            add("info", "items", "item", cls, f"{it['suspect']} 个条目的键变了，按内容推断出对应关系（疑似）",
                "对应关系是推断的，见样例", classes=[cls])
        if it["ambiguous"]:
            add("adapt", "unattributed", "item", cls, f"{it['ambiguous']} 个条目有多个可能的对应，无法确定",
                "需人工看样例确定", classes=[cls])
        if it["added"]:
            add("info", "items", "item", cls, f"新库新增 {it['added']} 个条目", "无需处理", classes=[cls])
    for v in r["values"]:
        add("info", "values", "value", f"{v['class']}.{v['field']}",
            f"{v['changed']}/{v['compared']} 个条目的取值变了（{_pct(v['rate'])}）", "见样例，判断口径是否变了",
            classes=[v["class"]], fields=[v["field"]])
    rel = r["relations"]
    renamed_types = {x["type_a"]: x["type_b"] for x in rel["type_renamed"]}
    for ta, tb in renamed_types.items():
        add("adapt", "structure", "relation", f"关系类型 {ta}", f"改为 {tb}", f"改用关系类型 {tb}")
    for p in rel["patterns"]:
        subj = f"{p['from']} → {p['to']}" + (f"（{p['type']}）" if p["type"] else "")
        if p["kept"] == 0 and p["type_changed"] == 0 and p["missing"]:
            add("breaking", "structure", "relation", subj, f"这种关系在新库一条都没有（旧库 {p['count_a']} 条）",
                "新库没有替代", classes=[p["from"], p["to"]])
        elif p["missing"]:
            add("info", "items", "relation", subj, f"{p['missing']}/{p['count_a']} 条关系在新库找不到",
                "部分找不到，见样例", classes=[p["from"], p["to"]])
        if p["type_changed"] and p["type"] not in renamed_types:
            add("adapt", "structure", "relation", subj, f"{p['type_changed']} 条关系的类型变了", "类型变了，见样例",
                classes=[p["from"], p["to"]])
        if p["endpoint_gone"]:
            add("info", "items", "relation", subj, f"{p['endpoint_gone']} 条关系的端点条目已不在新库",
                "随端点条目一起处理", classes=[p["from"], p["to"]])
    for p in rel["added"]:
        add("info", "structure", "relation", f"{p['from']} → {p['to']}" + (f"（{p['type']}）" if p["type"] else ""),
            f"新库新增 {p['count']} 条", "无需处理", classes=[p["from"], p["to"]])
    for side in ("a", "b"):
        q = r["integrity"][side]
        label = "旧库" if side == "a" else "新库"
        if q["duplicate_keys"]:
            add("info", "integrity", "integrity", label, f"重复业务键 {len(q['duplicate_keys'])} 个",
                "读取时注意去重")
        if q["dangling_relations"]:
            add("info", "integrity", "integrity", label, f"悬空关系 {q['dangling_relations']} 条",
                "读取关系时跳过端点不存在的")
        if q["empty_keys"]:
            add("info", "integrity", "integrity", label, f"{q['empty_keys']} 行缺 class_code 或 code", "无需处理")
    return out


def _apply_uses(findings: list[dict], uses: dict) -> None:
    """有依赖清单时，没碰到清单中任何类、字段、表的差异降为 info，即与你无关。"""
    want = {k: set(uses.get(k) or []) for k in ("classes", "fields", "tables")}
    for f in findings:
        hit = any(set(f["touches"][k]) & want[k] for k in want)
        f["uses_hit"] = hit
        if not hit and f["level"] != "info":
            f["original_level"] = f["level"]
            f["level"] = "info"


def artifact_diff(db_a: str, db_b: str, node_table=NODE_TABLE, rel_table=REL_TABLE,
                  filters_a=(), filters_b=(), uses: dict | None = None, **overrides) -> dict:
    opts = {**ARTIFACT_DEFAULTS, **{k: v for k, v in overrides.items() if v is not None}}
    a = _load_artifact(db_a, node_table, rel_table, list(filters_a))
    b = _load_artifact(db_b, node_table, rel_table, list(filters_b))
    a["_node_table"] = b["_node_table"] = node_table
    common = {}
    for t in sorted(a["schema"].keys() & b["schema"].keys()):
        ca, cb = a["schema"][t], b["schema"][t]
        fa, fb = a["tables"][t]["fill"], b["tables"][t]["fill"]
        common[t] = {"rows": [a["tables"][t]["rows"], b["tables"][t]["rows"]],
                     "only_a": [{"column": c, "fill_a": fa[c]} for c in ca if c not in cb],
                     "only_b": [{"column": c, "fill_b": fb[c]} for c in cb if c not in ca],
                     "type_changed": [{"column": c, "a": ca[c]["type"], "b": cb[c]["type"]}
                                      for c in ca if c in cb and ca[c]["type"] != cb[c]["type"]],
                     "fill": {c: [fa[c], fb[c]] for c in ca if c in cb}}
    r = {"a": db_a, "b": db_b, "node_table": node_table, "rel_table": rel_table, "options": opts,
         "uses_given": uses is not None,
         "scope": {"a": {"filters": dict(filters_a), "values": a["scope_values"]},
                   "b": {"filters": dict(filters_b), "values": b["scope_values"]}},
         "schema": {"tables_only_a": sorted(a["schema"].keys() - b["schema"].keys()),
                    "tables_only_b": sorted(b["schema"].keys() - a["schema"].keys()), "common": common},
         "_rows_a": {t: v["rows"] for t, v in a["tables"].items()}}
    blocked = [f"{lab}：{s['blocked']}" for lab, s in (("旧库", a), ("新库", b)) if s["blocked"]]
    if blocked:
        r.update(blocked=blocked, probe=None, classes={"rows": [], "map": {}}, fields={"rows": [], "ambiguous": []},
                 metadata_by_class=[], items=[], values=[],
                 relations={"patterns": [], "added": [], "type_renamed": []},
                 integrity={"a": a["integrity"], "b": b["integrity"]})
    else:
        ka, kb = set(a["nodes"]), set(b["nodes"])
        codes_b = {k.split(":", 1)[1] for k in kb}
        same = len(ka & kb)
        code_only = sum(1 for k in ka - kb if k.split(":", 1)[1] in codes_b)
        al = _align_nodes(a, b)
        tiers = Counter(t for _, t in al["pairs"].values())
        r["probe"] = {"count_a": len(ka), "count_b": len(kb), "same_key": same, "same_code_other_class": code_only,
                      "neither": len(ka) - same - code_only,
                      "same_key_ratio": round(same / len(ka), 4) if ka else None,
                      "aligned_by": {t: tiers.get(t, 0) for t in ("key", "code", "content")},
                      "unaligned_a": len(ka) - len(al["pairs"]), "ambiguous": len(al["ambiguous"])}
        r["probe"]["path"] = [t for t in ("key", "code", "content") if tiers.get(t)]
        r["probe"]["low_confidence"] = bool(ka) and same / len(ka) < 0.5
        plist = _pairs_for_fields(al["pairs"], opts)
        r["classes"] = _map_classes(a, b, al["pairs"], opts)
        r["fields"] = _map_fields(a, b, plist, opts)
        r["metadata_by_class"] = _metadata_by_class(a, b, r["classes"]["map"])
        r["items"] = _item_fates(a, b, al["pairs"], al["ambiguous"], opts)
        r["values"] = _value_changes(a, b, plist, r["fields"]["rows"], opts)
        r["relations"] = _relations(a, b, al["pairs"], opts)
        r["integrity"] = {s: {**x["integrity"], "duplicate_keys": sorted(set(x["integrity"]["duplicate_keys"]))}
                          for s, x in (("a", a), ("b", b))}
        r["alignment"] = {"pairs": {ka: list(v) for ka, v in sorted(al["pairs"].items())},
                          "ambiguous": al["ambiguous"]}
    r["findings"] = _findings(r, opts)
    if uses is not None:
        _apply_uses(r["findings"], uses)
    order = {"breaking": 0, "adapt": 1, "info": 2}
    r["findings"].sort(key=lambda f: (order[f["level"]], f["bucket"], f["layer"], f["subject"]))
    r["summary"] = {lv: dict(Counter(f["bucket"] for f in r["findings"] if f["level"] == lv))
                    for lv in ("breaking", "adapt", "info")}
    del r["_rows_a"]
    return r


ARTIFACT_BOUNDARY = [
    "本报告只描述两个库的差异，不判断哪个对：没有版本记录，也没有标准答案可对照。",
    "“新库没有”只表示新库里找不到，可能是产品代码删了，也可能是这次没挖到，本报告分不出来。",
    "两个库挖掘时用的元模型和 skill 版本不可考，本报告不推测版本。",
]
LEVEL_NAMES = {"breaking": "新库没有对应", "adapt": "新库有对应，读法要变", "info": "不影响读取"}
BUCKET_NAMES = {"structure": "结构映射", "items": "条目去向", "values": "值变化", "integrity": "完整性",
                "unattributed": "无法归因"}
FIELD_STATUS = {"kept": "不变", "renamed": "改名", "moved": "搬家", "split": "疑似拆分", "merged": "疑似合并",
                "removed": "新库没有", "removed-empty": "新库没有（旧库本来全空）", "added": "新增"}
CLASS_STATUS = {"kept": "不变", "renamed": "改名", "split": "分散到多个类", "removed": "新库没有", "added": "新增"}


def md_artifact_diff(d: dict) -> str:
    L = [f"# 产物差异：{d['a']} → {d['b']}", "", "## 边界", ""] + [f"- {x}" for x in ARTIFACT_BOUNDARY]
    if d["uses_given"]:
        L.append("- 已按依赖清单筛选：没碰到清单的差异归入“不影响读取”。")
    else:
        L.append("- 本报告不知道你的消费逻辑读了什么：每条都写成“如果你读了它，新库里怎么读”。没读的可以跳过。")
    if d.get("blocked"):
        L += ["", "> **无法对齐条目**：" + "；".join(d["blocked"]) + "。以下只有表结构差异。"]
    p = d.get("probe")
    if p:
        L += ["", "## 对齐情况", "",
              f"旧库 {p['count_a']} 个条目，新库 {p['count_b']} 个。业务键完全相同 {p['same_key']} 个"
              f"（{_pct(p['same_key_ratio'])}），code 相同但类不同 {p['same_code_other_class']} 个，都不同 {p['neither']} 个。",
              f"实际对齐：按业务键 {p['aligned_by']['key']}，按 code {p['aligned_by']['code']}，"
              f"按内容推断 {p['aligned_by']['content']}（疑似）；旧库仍有 {p['unaligned_a']} 个没有对应，{p['ambiguous']} 个有歧义。"]
        if p["low_confidence"]:
            L.append("> 业务键相同的不到一半，下面的映射大量依赖推断，可信度低。先核对两边的取数范围是否一致。")
        for side, lab in (("a", "旧库"), ("b", "新库")):
            vals = d["scope"][side]["values"]
            if vals:
                L.append(f"- {lab}取数范围：" + "；".join(f"{c} = {', '.join(v)}" for c, v in vals.items()))
    L += ["", "## 差异总表", "", "| 影响 | " + " | ".join(BUCKET_NAMES.values()) + " |",
          "|---|" + "---|" * len(BUCKET_NAMES)]
    for lv, name in LEVEL_NAMES.items():
        L.append(f"| {name} | " + " | ".join(str(d["summary"][lv].get(b, 0)) for b in BUCKET_NAMES) + " |")
    for lv, name in LEVEL_NAMES.items():
        fs = [f for f in d["findings"] if f["level"] == lv]
        if not fs:
            continue
        L += ["", f"## {name}", "", "| 性质 | 旧库中的对象 | 差异 | 如果你读了它 |", "|---|---|---|---|"]
        L += [f"| {BUCKET_NAMES[f['bucket']]} | `{f['subject']}` | {f['detail']} | {f['action']} |" for f in fs]
    if d["classes"]["rows"]:
        L += ["", "## 映射表：类", "", "| 旧类 | 新类 | 状态 | 旧条目数 | 新条目数 |", "|---|---|---|---|---|"]
        for c in d["classes"]["rows"]:
            L.append(f"| {c['class'] if c['count_a'] else '—'} | {c.get('to') or (c['class'] if c['status'] == 'added' else '—')}"
                     f" | {CLASS_STATUS[c['status']]} | {c['count_a']} | {c['count_b']} |")
    if d["fields"]["rows"]:
        L += ["", "## 映射表：字段（列和 metadata 键）", "",
              "| 旧字段 | 新字段 | 状态 | 旧填充率 | 新填充率 | 依据 |", "|---|---|---|---|---|---|"]
        for f in d["fields"]["rows"]:
            if f["status"] == "kept" and f["fill_a"] == f["fill_b"]:
                continue
            old = "、".join(f["from"]) if f["status"] == "merged" else ("—" if f["status"] == "added" else f["field"])
            new = f["field"] if f["status"] in ("kept", "added", "merged") else \
                ("、".join(f["to"]) if isinstance(f.get("to"), list) else f.get("to") or "—")
            ev = f.get("evidence")
            basis = f"{ev['pairs']} 对，一致率 {_pct(ev['agreement'])}" if ev and "pairs" in ev else ("见样例" if ev else "")
            L.append(f"| `{old}` | `{new}` | {FIELD_STATUS[f['status']]} | {_pct(f.get('fill_a'))} | {_pct(f.get('fill_b'))} | {basis} |")
        L.append("")
        L.append("填充率没变、名字也没变的字段不列出。")
    if d["metadata_by_class"]:
        L += ["", "### 各类的 metadata 键差异", "", "| 旧类 → 新类 | 键 | 旧填充率 | 新填充率 |", "|---|---|---|---|"]
        for m in d["metadata_by_class"]:
            for k in m["keys"]:
                L.append(f"| {m['class_a']} → {m['class_b']} | `{k['key']}` | {_pct(k['fill_a'])} | {_pct(k['fill_b'])} |")
    rel = d["relations"]
    if rel.get("patterns") or rel.get("added"):
        L += ["", "## 映射表：关系", "",
              "| 旧关系 | 旧条数 | 仍在 | 类型变了 | 找不到 | 端点没了 |", "|---|---|---|---|---|---|"]
        for p in rel["patterns"]:
            name = f"{p['from']} → {p['to']}" + (f"（{p['type']}）" if p["type"] else "")
            L.append(f"| {name} | {p['count_a']} | {p['kept']} | {p['type_changed']} | {p['missing']} | {p['endpoint_gone']} |")
        for p in rel["added"]:
            L.append(f"| 新增：{p['from']} → {p['to']}" + (f"（{p['type']}）" if p["type"] else "") +
                     f" | 0 | — | — | — | — |（新库 {p['count']} 条）")
    if d["items"]:
        L += ["", "## 条目去向", "", "| 旧类 | 仍在 | 搬到别的类 | 疑似对应 | 有歧义 | 新库没有 | 新库新增 |",
              "|---|---|---|---|---|---|---|"]
        for it in d["items"]:
            moved = "，".join(f"{t} {n}" for t, n in it["moved"].items()) or "0"
            L.append(f"| {it['class']} | {it['kept']} | {moved} | {it['suspect']} | {it['ambiguous']} | {it['removed']} | {it['added']} |")
        L += ["", "### 样例", ""]
        names = {"moved": "搬到别的类", "suspect": "疑似对应", "ambiguous": "有歧义", "removed": "新库没有", "added": "新库新增"}
        for it in d["items"]:
            for k, lab in names.items():
                if it["samples"][k]:
                    L.append(f"- {it['class']} · {lab}：" + "；".join(f"`{x}`" for x in it["samples"][k]))
    if d["values"]:
        L += ["", "## 值变化", "", "| 类 | 字段 | 变了 / 比较 | 样例（旧 → 新） |", "|---|---|---|---|"]
        for v in d["values"]:
            s = v["samples"][0]
            L.append(f"| {v['class']} | `{v['field']}` | {v['changed']}/{v['compared']} | `{s['a']}`：{s['before']} → {s['after']} |")
    return "\n".join(L) + "\n"


# ---------- CLI ----------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mining.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, scoped=True):
        sp.add_argument("--md", help="另写一份 Markdown 摘要到此路径")
        if scoped:
            sp.add_argument("--renter", type=int, help="只看此 renter_id")
            sp.add_argument("--app", help="只看此 application_code")

    sp = sub.add_parser("metamodel-diff", help="比较两版元模型快照")
    sp.add_argument("old_dir")
    sp.add_argument("new_dir")
    common(sp, scoped=False)

    sp = sub.add_parser("impact", help="元模型差异 × 契约 = 受影响的 skill")
    sp.add_argument("diff_json", help="metamodel-diff 的输出")
    sp.add_argument("--contract", action="append", default=[], help="contract.json 路径，可重复")
    sp.add_argument("--no-contract", action="append", default=[], help="没有契约的 skill 名，可重复")
    common(sp, scoped=False)

    sp = sub.add_parser("run-diff", help="比较两次运行的 db")
    sp.add_argument("old_db")
    sp.add_argument("new_db")
    common(sp)

    sp = sub.add_parser("check-evidence", help="校验 source_evidence；有断裂或无法解析时退出码为 1")
    sp.add_argument("db")
    sp.add_argument("--repo", required=True, help="代码库根目录")
    sp.add_argument("--allow-missing", action="store_true", help="缺失证据不算失败")
    common(sp)

    sp = sub.add_parser("score", help="按金标评分；给了 --bar 且未达标时退出码为 1")
    sp.add_argument("db")
    sp.add_argument("--gold", required=True)
    sp.add_argument("--candidates", help="候选枚举输出：[{class_code, code}, ...]")
    sp.add_argument("--bar", help="及格线 JSON 文本或文件路径")
    common(sp)

    sp = sub.add_parser("stability", help="比较同一配置多次运行的 db")
    sp.add_argument("dbs", nargs="+")
    common(sp)

    sp = sub.add_parser("ledger", help="台账对账；未通过时退出码为 1")
    sp.add_argument("ledger_path", help="台账，JSON 数组或 JSONL")
    sp.add_argument("--db", help="同时核对 db：已入库的都在、db 中的都有台账记录")
    sp.add_argument("--class", dest="classes", action="append", help="只核对这些类的 db 节点，可重复")
    common(sp)

    sp = sub.add_parser("crosscheck", help="比较多个独立来源的业务键")
    sp.add_argument("--source", action="append", default=[], metavar="名称=路径",
                    help="来源文件：业务键列表，可重复")
    sp.add_argument("--db", action="append", default=[], metavar="名称=路径", help="把运行产出的 db 当作一个来源")
    sp.add_argument("--class", dest="classes", action="append", help="只比较这些类，可重复")
    sp.add_argument("--gold", help="已在金标中的业务键不再列为分歧")
    common(sp)

    sp = sub.add_parser("sample", help="按类随机抽样，供人抽查")
    sp.add_argument("db")
    sp.add_argument("--per-class", type=int, default=10)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--class", dest="classes", action="append")
    sp.add_argument("--gold", help="跳过已在金标中的条目")
    common(sp)

    sp = sub.add_parser("contract-diff", help="新旧契约对比与影响闭包；有环或产出重叠时退出码为 1")
    sp.add_argument("--old", required=True, help="主线中包含各 contract.json 的目录")
    sp.add_argument("--new", required=True, help="提案中包含各 contract.json 的目录")
    sp.add_argument("--changed", action="append", default=[], help="契约未变、但实现有改动的 skill，可重复")
    common(sp, scoped=False)

    sp = sub.add_parser("compare", help="主线与提案逐条对比；给了 --fail-on-loss 且有退化时退出码为 1")
    sp.add_argument("--a", nargs="+", required=True, help="主线各次运行的 db")
    sp.add_argument("--b", nargs="+", required=True, help="提案各次运行的 db")
    sp.add_argument("--gold", required=True)
    sp.add_argument("--class", dest="classes", action="append", help="只比较这些类，可重复")
    sp.add_argument("--fail-on-loss", action="store_true")
    common(sp)

    sp = sub.add_parser("stale", help="评测基点变化后，找出失效的报告；有失效时退出码为 1")
    sp.add_argument("--report", action="append", default=[], help="报告的 base.json，可重复")
    sp.add_argument("--contracts", required=True, help="目标基点下包含各 contract.json 的目录")
    sp.add_argument("--changed", action="append", default=[], help="发生改动的 skill，可重复")
    sp.add_argument("--from-contract-diff", help="contract-diff 的输出：取其变更起点作为改动的 skill")
    sp.add_argument("--from-impact", help="impact 的输出：取必须改和未知的 skill 作为改动的 skill")
    sp.add_argument("--target", help="目标基点 JSON（文本或文件），用于比较元模型版本和样本提交")
    common(sp, scoped=False)

    sp = sub.add_parser("artifact-diff", help="无版本记录的两个 db 产物对比；纯描述，退出码恒为 0")
    sp.add_argument("db_a", help="旧库")
    sp.add_argument("db_b", help="新库")
    sp.add_argument("--node-table", default=NODE_TABLE)
    sp.add_argument("--rel-table", default=REL_TABLE)
    sp.add_argument("--filter-a", action="append", default=[], metavar="列=值", help="旧库的取数范围，可重复")
    sp.add_argument("--filter-b", action="append", default=[], metavar="列=值", help="新库的取数范围，可重复")
    sp.add_argument("--uses", help="依赖清单 JSON：{classes, fields, tables}；没碰到清单的差异降为 info")
    for k, v in ARTIFACT_DEFAULTS.items():
        sp.add_argument("--" + k.replace("_", "-"), type=type(v), help=f"默认 {v}")
    common(sp, scoped=False)

    a = p.parse_args(argv)
    if a.cmd == "artifact-diff":
        def pairs(items):
            out = []
            for it in items:
                if "=" not in it:
                    sys.exit(f"筛选格式应为 列=值：{it}")
                out.append(tuple(it.split("=", 1)))
            return out
        d = artifact_diff(a.db_a, a.db_b, a.node_table, a.rel_table, pairs(a.filter_a), pairs(a.filter_b),
                          load_json(a.uses) if a.uses else None,
                          **{k: getattr(a, k) for k in ARTIFACT_DEFAULTS})
        emit(d, a.md, md_artifact_diff(d))
        return 0
    if a.cmd == "stale":
        changed = set(a.changed)
        if a.from_contract_diff:
            changed |= set(load_json(a.from_contract_diff)["seeds"])
        if a.from_impact:
            for s, v in load_json(a.from_impact)["per_skill"].items():
                if v["must"] or v["unknown"]:
                    changed.add(s)
        reports = []
        for rp in a.report:
            r = load_json(rp)
            r["_path"] = rp
            reports.append(r)
        target = {}
        if a.target:
            target = load_json(a.target) if Path(a.target).is_file() else json.loads(a.target)
        d = stale(reports, target, changed, load_contract_dir(a.contracts))
        emit(d, a.md, md_stale(d))
        return 1 if d["stale"] else 0
    if a.cmd == "contract-diff":
        d = contract_diff(load_contract_dir(a.old), load_contract_dir(a.new), a.changed)
        emit(d, a.md, md_contract_diff(d))
        return 1 if d["cycle"] or d["overlaps"] else 0
    if a.cmd == "compare":
        d = compare(a.a, a.b, a.gold, a.classes, a.renter, a.app)
        emit(d, a.md, md_compare(d))
        lost = d["nodes"]["losses"] or d["relations"]["losses"]
        return 1 if a.fail_on_loss and lost else 0
    if a.cmd == "ledger":
        d = ledger(a.ledger_path, a.db, a.classes, a.renter, a.app)
        emit(d, a.md, md_ledger(d))
        return 0 if ledger_ok(d) else 1
    if a.cmd == "crosscheck":
        srcs = {}
        for spec in a.source + a.db:
            if "=" not in spec:
                sys.exit(f"来源格式应为 名称=路径：{spec}")
            name, path = spec.split("=", 1)
            if name in srcs:
                sys.exit(f"来源名重复：{name}")
            keys = set(load_graph(path, a.renter, a.app)[0]) if spec in a.db else _keys_from_records(load_records(path))
            if a.classes:
                keys = {k for k in keys if k.split(":", 1)[0] in a.classes}
            srcs[name] = keys
        if len(srcs) < 2:
            sys.exit("至少需要两个来源")
        d = crosscheck(srcs, gold_keys(a.gold) if a.gold else None)
        emit(d, a.md, md_crosscheck(d))
        return 0
    if a.cmd == "sample":
        d = sample(a.db, a.per_class, a.seed, a.classes, gold_keys(a.gold) if a.gold else None, a.renter, a.app)
        emit(d, a.md, md_sample(d))
        return 0
    if a.cmd == "metamodel-diff":
        d = diff_metamodel(Path(a.old_dir), Path(a.new_dir))
        emit(d, a.md, md_metamodel_diff(d))
        return 0
    if a.cmd == "impact":
        d = impact(load_json(a.diff_json), load_contracts(a.contract), a.no_contract)
        emit(d, a.md, md_impact(d))
        return 0
    if a.cmd == "run-diff":
        d = run_diff(a.old_db, a.new_db, a.renter, a.app)
        emit(d, a.md, md_run_diff(d))
        return 0
    if a.cmd == "check-evidence":
        d = check_evidence(a.db, a.repo, a.renter, a.app)
        emit(d, a.md, md_check_evidence(d))
        bad = d["counts"]["broken"] + d["counts"]["unparseable"] + (0 if a.allow_missing else d["counts"]["missing"])
        return 1 if bad else 0
    if a.cmd == "score":
        d = score(a.db, a.gold, a.candidates, a.renter, a.app)
        if a.bar:
            bar = load_json(a.bar) if Path(a.bar).is_file() else json.loads(a.bar)
            if isinstance(bar.get("score"), dict):  # 分节的及格线文件，只取 score 一节
                bar = bar["score"]
            d["bar"] = bar
            d["bar_failures"] = check_bar(d, bar)
        emit(d, a.md, md_score(d))
        return 1 if d.get("bar_failures") else 0
    if a.cmd == "stability":
        if len(a.dbs) < 2:
            sys.exit("至少需要两个 db")
        d = stability(a.dbs, a.renter, a.app)
        emit(d, a.md, md_stability(d))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
