#!/usr/bin/env python3
"""相邻快照的差异与 skill 写入的重叠，setup-mining-workspace 技能专用。只用标准库，macOS、Linux、Windows 通用。

  python3 snapshot_diff.py diff <前一份快照> <后一份快照> [--skill <名称>] [--json <…>] [--md <…>]
  python3 snapshot_diff.py overlap <差异1.json> <差异2.json> [--json <…>] [--md <…>]

diff：两份快照来自同一次运行，中间只跑了一个 skill，所以只按业务键（class_code:code）配对，
code 不同就是不同节点。得到这个 skill 的写入：新增的节点和关系（出处记录）、改写的上游节点（逐路径列出
改前改后）、删除的节点和关系；并统计新增节点的实测（各类数量、属性和 metadata 路径的填充率、关系的类对、
证据来源种类），供事实卡的“实测”一栏使用。

overlap：两个 skill 的 diff 结果，按类比较它们碰过的节点（新增或改写）：共有多少、各自独有多少，附样例。
用于找合并候选。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

SYSTEM_COLUMNS = {"metagraph_id", "metagraph_rel_id", "source_metagraph_id", "target_metagraph_id",
                  "created_by", "creation_date", "last_updated_by", "last_update_date"}
MAX_ENTRIES = 50   # 每个改写的节点最多列多少条路径
MAX_VALUE = 300    # 每个取值最多保留多少字
SAMPLES = 10       # 每类样例数


# ---------- 读取 ----------

def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _parse(v):
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _clip(v):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= MAX_VALUE else s[:MAX_VALUE] + f"…（共 {len(s)} 字）"


def load(db: str, node_table=None, rel_table=None) -> dict:
    if not Path(db).is_file():
        sys.exit(f"找不到快照：{db}")
    con = sqlite3.connect(f"file:{Path(db).resolve().as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cols = {t: {r[1] for r in con.execute(f"PRAGMA table_info({_qi(t)})")}
            for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    nt = node_table or next((t for t, c in sorted(cols.items()) if {"class_code", "code"} <= c), None)
    rt = rel_table or next((t for t, c in sorted(cols.items())
                            if {"source_metagraph_id", "target_metagraph_id"} <= c), None)
    if nt is None:
        sys.exit(f"{db}：找不到节点表（需要有 class_code 和 code 列），用 --node-table 指定")
    side = {"nodes": {}, "rels": {}}
    live = " WHERE delete_flag = 'N'" if "delete_flag" in cols[nt] else ""
    ids = {}
    for r in con.execute(f"SELECT * FROM {_qi(nt)}{live}"):
        r = dict(r)
        if not r.get("class_code") or not r.get("code"):
            continue
        k = f"{r['class_code']}:{r['code']}"
        side["nodes"][k] = {c: _parse(v) for c, v in r.items() if c not in SYSTEM_COLUMNS and c != "delete_flag"}
        ids[r.get("metagraph_id")] = k
    if rt:
        rlive = " WHERE delete_flag = 'N'" if "delete_flag" in cols[rt] else ""
        for r in con.execute(f"SELECT * FROM {_qi(rt)}{rlive}"):
            r = dict(r)
            s, t = ids.get(r["source_metagraph_id"]), ids.get(r["target_metagraph_id"])
            if s and t:
                side["rels"][(s, t)] = {c: _parse(v) for c, v in r.items()
                                        if c not in SYSTEM_COLUMNS and c != "delete_flag"}
    con.close()
    return side


# ---------- diff ----------

def _cls(key: str) -> str:
    return key.split(":", 1)[0]


def _flat(v, prefix: str, out: dict) -> dict:
    """对象逐层展开，数组整体当一个值。"""
    if isinstance(v, dict) and v:
        for k, x in v.items():
            _flat(x, f"{prefix}.{k}" if prefix else str(k), out)
    else:
        out[prefix] = v
    return out


def _paths(v, prefix: str, out: set) -> set:
    """有值的路径，数组下标记为 []，用于填充率。"""
    if isinstance(v, dict):
        for k, x in v.items():
            _paths(x, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(v, list):
        for x in v:
            _paths(x, prefix + "[]", out)
    elif not _empty(v):
        out.add(prefix)
    return out


def _source_types(node: dict) -> list:
    ev = node.get("source_evidence")
    items = ev if isinstance(ev, list) else [ev] if isinstance(ev, dict) else []
    return sorted({str(e["sourceType"]) for e in items if isinstance(e, dict) and e.get("sourceType")}) or ["未注明"]


def measured(nodes: dict, rels: dict) -> dict:
    """新增节点的实测：每类数量、路径填充率、证据来源种类；新增关系的类对。"""
    by_cls = defaultdict(list)
    for k, n in nodes.items():
        by_cls[_cls(k)].append(n)
    out = {}
    for c, ns in sorted(by_cls.items()):
        fill = Counter(p for n in ns for p in _paths(n, "", set()))
        out[c] = {"count": len(ns),
                  "fill": {p: round(x / len(ns), 4) for p, x in sorted(fill.items())},
                  "source_types": dict(Counter(t for n in ns for t in _source_types(n)))}
    pairs = Counter((_cls(s), _cls(t)) for s, t in rels)
    return {"classes": out, "relation_class_pairs": [{"source": s, "target": t, "count": n}
                                                      for (s, t), n in pairs.most_common()]}


def diff(before: dict, after: dict, skill: str | None = None) -> dict:
    ka, kb = set(before["nodes"]), set(after["nodes"])
    added = {k: after["nodes"][k] for k in sorted(kb - ka)}
    changed = []
    for k in sorted(ka & kb):
        fa, fb = _flat(before["nodes"][k], "", {}), _flat(after["nodes"][k], "", {})
        entries = [{"path": p, "before": None if _empty(fa.get(p)) else _clip(fa.get(p)),
                    "after": None if _empty(fb.get(p)) else _clip(fb.get(p))}
                   for p in sorted(fa.keys() | fb.keys())
                   if fa.get(p) != fb.get(p) and not (_empty(fa.get(p)) and _empty(fb.get(p)))]
        if entries:
            changed.append({"key": k, "total": len(entries), "entries": entries[:MAX_ENTRIES]})
    ra, rb = set(before["rels"]), set(after["rels"])
    rel_added = {r: after["rels"][r] for r in sorted(rb - ra)}
    rel_changed = sorted(f"{s} -> {t}" for s, t in ra & rb if before["rels"][(s, t)] != after["rels"][(s, t)])
    removed = sorted(ka - kb)
    return {
        "skill": skill,
        "counts": {"nodes_added": len(added), "nodes_changed": len(changed), "nodes_removed": len(removed),
                   "relations_added": len(rel_added), "relations_changed": len(rel_changed),
                   "relations_removed": len(ra - rb)},
        "added": sorted(added),
        "changed": changed,
        "removed": removed,
        "relations_added": [f"{s} -> {t}" for s, t in rel_added],
        "relations_changed": rel_changed,
        "relations_removed": sorted(f"{s} -> {t}" for s, t in ra - rb),
        "measured": measured(added, rel_added),
    }


# ---------- overlap ----------

def overlap(d1: dict, d2: dict) -> dict:
    """两个 skill 碰过的节点（新增或改写）按类比较。"""
    def touched(d):
        return set(d["added"]) | {c["key"] for c in d["changed"]}
    t1, t2 = touched(d1), touched(d2)
    out = []
    for c in sorted({_cls(k) for k in t1 | t2}):
        a = {k for k in t1 if _cls(k) == c}
        b = {k for k in t2 if _cls(k) == c}
        if not (a and b):
            continue
        both = sorted(a & b)
        out.append({"class": c, "both": len(both), "only_1": len(a - b), "only_2": len(b - a),
                    "samples_both": both[:SAMPLES], "samples_only_1": sorted(a - b)[:SAMPLES],
                    "samples_only_2": sorted(b - a)[:SAMPLES]})
    return {"skill_1": d1.get("skill"), "skill_2": d2.get("skill"), "classes": out}


# ---------- Markdown ----------

def _pct(x) -> str:
    return f"{x * 100:.0f}%"


def md_diff(d: dict) -> str:
    c = d["counts"]
    L = [f"# 快照差异{'：' + d['skill'] if d['skill'] else ''}", "",
         f"节点：新增 {c['nodes_added']}，改写 {c['nodes_changed']}，删除 {c['nodes_removed']}；"
         f"关系：新增 {c['relations_added']}，改动 {c['relations_changed']}，删除 {c['relations_removed']}。", ""]
    m = d["measured"]
    if m["classes"]:
        L += ["## 新增节点的实测", ""]
        for cls, x in m["classes"].items():
            L.append(f"### {cls}：{x['count']} 个；证据来源 {x['source_types']}")
            L += [f"- `{p}` {_pct(v)}" for p, v in x["fill"].items()]
            L.append("")
    if m["relation_class_pairs"]:
        L += ["## 新增关系的类对", ""] + [f"- {r['source']} → {r['target']}：{r['count']}" for r in m["relation_class_pairs"]] + [""]
    if d["changed"]:
        L += ["## 改写的上游节点（隐式耦合）", ""]
        for n in d["changed"][:30]:
            L.append(f"- {n['key']}：" + "、".join(f"`{e['path']}`" for e in n["entries"][:8])
                     + (f" 等 {n['total']} 处" if n["total"] > 8 else ""))
        if len(d["changed"]) > 30:
            L.append(f"- ……另有 {len(d['changed']) - 30} 个")
        L.append("")
    if d["removed"]:
        L += ["## 删除的节点（隐式耦合）", ""] + [f"- {k}" for k in d["removed"][:30]]
        if len(d["removed"]) > 30:
            L.append(f"- ……另有 {len(d['removed']) - 30} 个")
    return "\n".join(L).rstrip() + "\n"


def md_overlap(o: dict) -> str:
    L = [f"# 写入重叠：{o['skill_1'] or '差异 1'} 与 {o['skill_2'] or '差异 2'}", ""]
    if not o["classes"]:
        return "\n".join(L + ["两者没有碰过同一个类。"]) + "\n"
    L += ["| 类 | 共有 | 只有 1 | 只有 2 |", "|---|---|---|---|"]
    L += [f"| {c['class']} | {c['both']} | {c['only_1']} | {c['only_2']} |" for c in o["classes"]]
    for c in o["classes"]:
        L += ["", f"## {c['class']}", f"- 共有：{'、'.join(c['samples_both']) or '无'}",
              f"- 只有 1：{'、'.join(c['samples_only_1']) or '无'}", f"- 只有 2：{'、'.join(c['samples_only_2']) or '无'}"]
    return "\n".join(L) + "\n"


# ---------- 命令行 ----------

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows 管道的默认编码不是 UTF-8
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="snapshot_diff.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("diff", help="相邻两份快照的差异：一个 skill 的写入和实测")
    sp.add_argument("before", help="前一份快照")
    sp.add_argument("after", help="后一份快照")
    sp.add_argument("--skill", help="这一步运行的 skill，写进结果")
    sp.add_argument("--node-table", help="节点表名；默认自动识别（有 class_code 和 code 列的表）")
    sp.add_argument("--rel-table", help="关系表名；默认自动识别")
    sp2 = sub.add_parser("overlap", help="两个 skill 的写入重叠，输入是两份 diff 的 JSON")
    sp2.add_argument("diff_1")
    sp2.add_argument("diff_2")
    for x in (sp, sp2):
        x.add_argument("--json", dest="json_out", help="结果写到此路径，不输出到标准输出")
        x.add_argument("--md", help="另写一份 Markdown 摘要到此路径")
    a = p.parse_args(argv)
    if a.cmd == "diff":
        d = diff(load(a.before, a.node_table, a.rel_table), load(a.after, a.node_table, a.rel_table), a.skill)
        text = md_diff(d)
    else:
        def rd(f):
            return json.loads(Path(f).read_text(encoding="utf-8"))
        d = overlap(rd(a.diff_1), rd(a.diff_2))
        text = md_overlap(d)
    out = json.dumps(d, ensure_ascii=False, indent=2)
    if a.json_out:
        Path(a.json_out).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out + "\n")
    if a.md:
        Path(a.md).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
