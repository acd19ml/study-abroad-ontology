#!/usr/bin/env python3
"""Build index.md and _state/dependency-index.yaml from the documents' front matter.

Usage: python build_index.py --out <产出目录>
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from common import all_docs, read_doc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)

    progress = {}
    pp = out / "_state" / "progress.yaml"
    if pp.exists():
        progress = (yaml.safe_load(pp.read_text(encoding="utf-8")) or {}).get("units", {})

    jobs, shared, deps = [], [], {}
    for p in all_docs(out):
        fm, _ = read_doc(p)
        uid = fm.get("unit_id")
        deps[uid] = fm.get("depends_on") or []
        names = fm.get("names") or {}
        run = fm.get("run") or {}
        row = {
            "id": uid,
            "name": names.get("业务名") or names.get("登记名") or "",
            "link": p.relative_to(out).as_posix(),
            "status": fm.get("status", ""),
            "progress": (progress.get(uid) or {}).get("status", ""),
            "checked": ", ".join(f"{k}@{v}" for k, v in (run.get("last_checked") or run.get("sources") or {}).items()),
        }
        if fm.get("unit_type") == "job":
            row.update(mechanism=fm.get("mechanism", ""), in_use=fm.get("in_use", ""))
            jobs.append(row)
        else:
            row.update(type=fm.get("unit_type", ""))
            shared.append(row)

    (out / "_state").mkdir(parents=True, exist_ok=True)
    (out / "_state" / "dependency-index.yaml").write_text(
        yaml.safe_dump(deps, allow_unicode=True, sort_keys=True), encoding="utf-8")

    lines = ["# 定时任务语义索引", "", f"任务 {len(jobs)} 个，共享单元 {len(shared)} 个。", "",
             "## 任务", "", "| 任务 | 业务名 | 机制 | 是否在用 | 文档状态 | 进度 | 核对快照 |", "|---|---|---|---|---|---|---|"]
    lines += [f"| [{r['id']}]({r['link']}) | {r['name']} | {r['mechanism']} | {r['in_use']} | {r['status']} | {r['progress']} | {r['checked']} |" for r in jobs]
    lines += ["", "## 共享单元", "", "| 单元 | 类型 | 业务名 | 文档状态 | 进度 | 核对快照 |", "|---|---|---|---|---|---|"]
    lines += [f"| [{r['id']}]({r['link']}) | {r['type']} | {r['name']} | {r['status']} | {r['progress']} | {r['checked']} |" for r in shared]
    missing = [u for u, v in progress.items() if v.get("status") != "完成" and u not in deps]
    if missing:
        lines += ["", "## 尚无文档的单元", ""] + [f"- {u}（{progress[u].get('status')}）" for u in sorted(missing)]
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"index.md：任务 {len(jobs)}，共享单元 {len(shared)}")


if __name__ == "__main__":
    main()
