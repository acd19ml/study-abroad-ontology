#!/usr/bin/env python3
"""Build index.md and _state/dependency-index.yaml from the documents' front matter.

Usage: python build_index.py --out <产出目录>
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from common import PURPOSES, all_docs, read_doc
from contract import TRIGGER_REF, TRIGGER_UNKNOWN


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)

    progress, state = {}, {}
    pp = out / "_state" / "progress.yaml"
    if pp.exists():
        state = yaml.safe_load(pp.read_text(encoding="utf-8")) or {}
        progress = state.get("units", {})

    jobs, shared, deps = [], [], {}
    for p in all_docs(out):
        fm, _ = read_doc(p)
        uid = fm.get("unit_id")
        deps[uid] = fm.get("evidence") or []
        names = fm.get("names") or {}
        run = fm.get("run") or {}
        row = {
            "id": uid,
            "name": names.get("业务名") or names.get("登记名") or "",
            "link": p.relative_to(out).as_posix(),
            "status": fm.get("status", ""),
            "progress": (progress.get(uid) or {}).get("status", ""),
            "checked": ", ".join(f"{k}@{v}" for k, v in {**(run.get("sources") or {}), **(progress.get(uid) or {}).get("last_checked", {})}.items()),
        }
        if fm.get("unit_type") == "job":
            row.update(purpose=fm.get("purpose", ""), timing=fm.get("timing", ""), in_use=fm.get("in_use", ""))
            jobs.append(row)
        else:
            row.update(type=fm.get("unit_type", ""))
            shared.append(row)

    (out / "_state").mkdir(parents=True, exist_ok=True)
    (out / "_state" / "dependency-index.yaml").write_text(
        yaml.safe_dump(deps, allow_unicode=True, sort_keys=True), encoding="utf-8")

    banner = []
    if state.get("unfinished_checks"):
        banner += ["> **这不一定是全部任务。** 清单中没有完成的检查项：", *(f"> - {x}" for x in state["unfinished_checks"]), ""]
    if any((state.get("not_mined") or {}).values()):
        banner += [f"> 清单中另有待定 {state['not_mined']['待定']} 个、排除 {state['not_mined']['排除']} 个，没有抽取，见 `_state/Job.md`。", ""]
    fb = out / "feedback.yaml"
    feedback = (yaml.safe_load(fb.read_text(encoding="utf-8")) or []) if fb.exists() else []
    if feedback:
        banner += [f"> 已向清单侧反馈 {len(feedback)} 项，其中漏检 {sum(x['kind'] == '漏检' for x in feedback)} 项，见 [反馈](feedback.yaml)。", ""]
    rank = {p: i for i, p in enumerate(PURPOSES)}
    jobs.sort(key=lambda r: (rank.get(r["purpose"], len(rank)), str(r["id"])))
    timed = [r for r in jobs if r["timing"] not in (TRIGGER_UNKNOWN, TRIGGER_REF)]
    unsure = [r for r in jobs if r["timing"] in (TRIGGER_UNKNOWN, TRIGGER_REF)]

    def rows(items):
        return ["| 任务 | 业务名 | 用途 | 是否在用 | 文档状态 | 进度 | 核对快照 |", "|---|---|---|---|---|---|---|"] + [
            f"| [{r['id']}]({r['link']}) | {r['name']} | {r['purpose']} | {r['in_use']} | {r['status']} | {r['progress']} | {r['checked']} |" for r in items]

    lines = ["# 定时任务语义索引", "", f"依据的清单指纹：`{state.get('inventory_fingerprint')}`", "", *banner,
             f"定时任务 {len(timed)} 个，触发方式未知或被引用触发 {len(unsure)} 个，共享单元 {len(shared)} 个。", "", "## 任务", "", *rows(timed)]
    if unsure:
        lines += ["", "## 触发方式未知或被引用触发", "", "已挖掘，但没有证据表明按时间执行，不计入定时任务。", "", *rows(unsure)]
    lines += ["", "## 共享单元", "", "| 单元 | 类型 | 业务名 | 文档状态 | 进度 | 核对快照 |", "|---|---|---|---|---|---|"]
    lines += [f"| [{r['id']}]({r['link']}) | {r['type']} | {r['name']} | {r['status']} | {r['progress']} | {r['checked']} |" for r in shared]
    missing = [u for u, v in progress.items() if v.get("status") != "已移出" and u not in deps]
    if missing:
        lines += ["", "## 尚无文档的单元", ""] + [f"- {u}（{progress[u].get('status')}）" for u in sorted(missing)]
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"index.md：任务 {len(jobs)}，共享单元 {len(shared)}")


if __name__ == "__main__":
    main()
