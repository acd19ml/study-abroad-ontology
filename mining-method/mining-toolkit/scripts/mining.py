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
  artifact-diff   无版本记录的两个 db 产物对比：节点配对、逐节点内容差异、结构与数量变化、HTML 报告
  artifact-merge  合并模型两个方向的节点对应判断，写成 artifact-diff 的对照文件

所有子命令输出 JSON 到标准输出；--md 另写一份 Markdown 摘要。
术语见 mining-vocabulary 技能。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifact_diff  # noqa: E402  无版本记录的产物对比，单独成模块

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


# ---------- CLI ----------

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows 管道的默认编码不是 UTF-8，中文和特殊字符会报错
        sys.stdout.reconfigure(encoding="utf-8")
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
    sp.add_argument("--node-table", help="节点表名；默认自动识别（有 class_code 和 code 列的表）")
    sp.add_argument("--rel-table", help="关系表名；默认自动识别（有 source_metagraph_id 和 target_metagraph_id 列的表）")
    sp.add_argument("--mapping", help="对照文件：节点的人工或模型对应关系，见 FORMATS.md")
    sp.add_argument("--ignore", action="append", default=[], metavar="路径", help="不算差异的路径前缀，可重复")
    sp.add_argument("--html", help="写 HTML 报告到此路径")
    sp.add_argument("--summary", help="写进 HTML 报告开头的结论（纯文本或简单 Markdown）")
    sp.add_argument("--pending", help="把没配上的节点及其候选写到此路径，供模型判断对应")
    sp.add_argument("--json", dest="json_out", help="完整结果写到此路径，不输出到标准输出")
    for k, v in artifact_diff.DEFAULTS.items():
        sp.add_argument("--" + k.replace("_", "-"), type=type(v), help=f"默认 {v}")
    common(sp, scoped=False)

    sp = sub.add_parser("artifact-merge", help="合并模型两个方向的节点对应判断，写成对照文件")
    sp.add_argument("--forward", required=True, help="正向判断（对新库节点）的 JSON 文件，可重复", action="append")
    sp.add_argument("--reverse", required=True, help="反向判断（对旧库节点）的 JSON 文件，可重复", action="append")
    sp.add_argument("--existing", help="已有的对照文件，条目原样保留")
    sp.add_argument("-o", "--out", required=True, help="写出的对照文件")

    a = p.parse_args(argv)
    if a.cmd == "artifact-merge":
        fw = [x for f in a.forward for x in load_json(f)]
        rv = [x for f in a.reverse for x in load_json(f)]
        ex = artifact_diff.load_mapping(a.existing) if a.existing else []
        out = artifact_diff.merge_matches(fw, rv, ex)
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        c = Counter((m["kind"], m["confidence"]) for m in out[len(ex):])
        print(f"写出 {len(out)} 条（新增 {len(out) - len(ex)}）：" + "，".join(f"{k} {cf} {n}" for (k, cf), n in sorted(c.items())))
        return 0
    if a.cmd == "artifact-diff":
        ad = artifact_diff
        d = ad.artifact_diff(a.db_a, a.db_b, a.node_table, a.rel_table,
                             ad.load_mapping(a.mapping) if a.mapping else None, a.ignore,
                             **{k: getattr(a, k) for k in ad.DEFAULTS})
        if a.html:
            summary = Path(a.summary).read_text(encoding="utf-8") if a.summary else None
            Path(a.html).write_text(ad.to_html(d, summary), encoding="utf-8")
        if a.pending:
            Path(a.pending).write_text(json.dumps(ad.pending(d), ensure_ascii=False, indent=2), encoding="utf-8")
        if a.json_out:
            lean = {**d, "matching": {"groups": d.get("matching", {}).get("groups", [])}} if "matching" in d else d
            Path(a.json_out).write_text(json.dumps(lean, ensure_ascii=False, indent=2), encoding="utf-8")
            if a.md:
                Path(a.md).write_text(ad.md(d), encoding="utf-8")
        else:
            emit(d, a.md, ad.md(d))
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
