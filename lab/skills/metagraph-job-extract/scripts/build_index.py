#!/usr/bin/env python3
"""Build index.md, relations.csv, entities.csv, human-questions.csv and _state/dependency-index.yaml from the finished documents.

Refuses while the output holds files outside the layout, and lists names that differ between tasks.

Usage: python build_index.py --out <产出目录>
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from common import GAP_HEADER, PURPOSES, RECORD_HEADINGS, all_records, evidence_ids, parse_conclusions, read_doc, section, split_list, table_rows, unchecked
from contract import EXTRACT, TRIGGER_REF, TRIGGER_UNKNOWN, check_out, clear_tmp, refuse_stray
from render_job_v2 import document
from standard import ASSETS, ENTITY_CODE, Background, TaskDoc


def questions(task: TaskDoc, body: str) -> list[dict]:
    """Meanings that no code, comment or registry gives: only the business side can tell."""
    where = {}
    for _, g in table_rows(body, GAP_HEADER):
        if g["原因"] == "业务含义":
            where.setdefault(g["待核项"], []).append(g["位置"])
    return [{"请确认": k, "缺口与影响": task.gaps.get(k, ""), "用在哪里": "；".join(v)} for k, v in where.items()]


def relations_of(task: TaskDoc, fm: dict, body: str) -> list[dict]:
    """Reads and writes follow from chapter 5, the rest is kept in the evidence file."""
    facts, evidence = parse_conclusions(body), {str(e.get("id")): e for e in fm.get("evidence") or []}
    out = []
    for o in task.operations:
        cited = dict.fromkeys(i for c in facts if f"5.{o['操作编码']}" in split_list(c["at"]) for i in evidence_ids(c["evidence"]) if i in evidence)
        where = "；".join(f"{Path(str(evidence[i].get('path'))).name}:{evidence[i].get('lines') or 1}" for i in cited)
        out += [dict(zip(ASSETS, (task.code, "READS" if o["参与方式"] == "读" else "WRITES", t, f"{o['名称']}：{o['操作条件与频次']}", where))) for t in task.tables_of(o)]
    back = Background(section(body, RECORD_HEADINGS[0]), section(body, RECORD_HEADINGS[2]))
    return out + [{"来源": task.code, **r} for r in back.relations]


def entity_codes(body: str) -> dict[str, str]:
    """table -> code taken from a registry"""
    end = f".{ENTITY_CODE}"
    return {p.removeprefix("3.2.").removesuffix(end): c["content"] for c in parse_conclusions(body) if c["state"] == "已核实"
            for p in split_list(c["at"]) if p.startswith("3.2.") and p.endswith(end)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = check_out(a.out, EXTRACT, {})
    refuse_stray(out, EXTRACT)

    progress, state = {}, {}
    pp = out / "_state" / "progress.yaml"
    if pp.exists():
        state = yaml.safe_load(pp.read_text(encoding="utf-8")) or {}
        progress = state.get("units", {})

    jobs, shared, deps, relations, tables, wording, asked = [], [], {}, [], [], {}, []
    doubtful, outdated = [], []
    model, root = state.get("model"), out.parent.parent
    for p in all_records(out):
        fm, body = read_doc(p)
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
        doc = out / "carriers" / f"{p.stem}.json" if fm.get("unit_type") == "job" else None
        if doc and not doc.exists():
            if (out / "jobs" / p.name).exists():  # written by 1.x
                outdated.append(uid)
                deps.pop(uid)
                continue
            raise SystemExit(f"{p} 没有对应的 {doc}")
        why = unchecked(fm, body, doc)
        made = root / str(model) / "Job" / f"{p.stem}.md"
        if doc and not why:
            why = "正式文档不在" if not made.exists() else "" if made.read_bytes() == document(doc)[1].encode("utf-8") else "正式文档被手工改过"
        if why:
            row["status"] += f"；{why}"
            doubtful.append(f"{uid}（{why}）")
        if doc:
            parsed = TaskDoc(doc)
            row.update(purpose=fm.get("purpose", ""), timing=fm.get("timing", ""), in_use=fm.get("in_use", ""), link=f"../../{model}/Job/{p.stem}.md",
                       proof=p.relative_to(out).as_posix(), code=parsed.code, name=parsed.name,
                       app=parsed.basic.get("所属应用", ""), plans=len(parsed.plans))
            row["id"] = "、".join([uid, *(fm.get("merged") or {})])
            relations += relations_of(parsed, fm, body)
            known, access = entity_codes(body), parsed.access()
            for what, said in parsed.names():
                wording.setdefault(what, {}).setdefault(said, set()).add(uid)
            tables += [{"表名": t, "业务名称": e["中文名称"], "实体编码": known.get(t, "待匹配"), "任务编码": parsed.code,
                        "清单编号": uid, "参与方式": access.get(t, ""), "用途": e["用途"]} for t, e in parsed.entities.items()]
            asked += [{"清单编号": uid, "任务名称": parsed.name, **q} for q in questions(parsed, body)]
            jobs.append(row)
        else:
            row.update(type=fm.get("unit_type", ""))
            shared.append(row)

    (out / "_state").mkdir(parents=True, exist_ok=True)
    (out / "_state" / "dependency-index.yaml").write_text(
        yaml.safe_dump(deps, allow_unicode=True, sort_keys=True), encoding="utf-8")

    with (out / "relations.csv").open("w", encoding="utf-8", newline="") as f:  # edges for import, one per row
        w = csv.DictWriter(f, ASSETS)
        w.writeheader()
        w.writerows(relations)

    with (out / "entities.csv").open("w", encoding="utf-8", newline="") as f:  # tables of all tasks, to be matched with an entity list
        w = csv.DictWriter(f, ["表名", "业务名称", "实体编码", "任务编码", "清单编号", "参与方式", "用途"])
        w.writeheader()
        w.writerows(sorted(tables, key=lambda r: (str(r["表名"]), str(r["清单编号"]))))

    with (out / "human-questions.csv").open("w", encoding="utf-8", newline="") as f:  # what only people can settle
        w = csv.DictWriter(f, ["清单编号", "任务名称", "请确认", "缺口与影响", "用在哪里"])
        w.writeheader()
        w.writerows(asked)

    banner = []
    if doubtful:
        banner += [f"> **有 {len(doubtful)} 份文档没有通过校验的记录，结论不可直接使用：**{'、'.join(doubtful)}。", ""]
    if outdated:
        banner += [f"> 有 {len(outdated)} 份旧格式的文档在 `jobs/`，还没有转成 V2，没有列入：{'、'.join(outdated)}。", ""]
    if asked:
        banner += [f"> 有 {len(asked)} 个问题要请业务确认，见 [问题清单](human-questions.csv)。", ""]
    if unmatched := {r["表名"] for r in tables if r["实体编码"] == "待匹配"}:
        banner += [f"> 有 {len(unmatched)} 张表的实体编码待匹配，见 [表清单](entities.csv)。", ""]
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
        return ["| 清单编号 | 任务编码 | 任务名称 | 所属应用 | 已知计划 | 用途 | 是否在用 | 文档状态 | 进度 | 证据 | 核对快照 |", "|" + "---|" * 11] + [
            f"| {r['id']} | {r['code']} | [{r['name']}]({r['link']}) | {r['app']} | {r['plans']} | {r['purpose']} | {r['in_use']} | {r['status']} | {r['progress']} | [证据]({r['proof']}) | {r['checked']} |" for r in items]

    lines = ["# 定时任务语义索引", "", f"依据的清单指纹：`{state.get('inventory_fingerprint')}`", "", *banner,
             f"定时任务 {len(timed)} 个，触发方式未知或被引用触发 {len(unsure)} 个，共享单元 {len(shared)} 个。", "", "## 任务", "", *rows(timed)]
    if unsure:
        lines += ["", "## 触发方式未知或被引用触发", "", "已挖掘，但没有证据表明按时间执行，不计入定时任务。", "", *rows(unsure)]
    lines += ["", "## 共享单元", "", "| 单元 | 类型 | 业务名 | 文档状态 | 进度 | 核对快照 |", "|---|---|---|---|---|---|"]
    lines += [f"| [{r['id']}]({r['link']}) | {r['type']} | {r['name']} | {r['status']} | {r['progress']} | {r['checked']} |" for r in shared]
    missing = [u for u, v in progress.items() if v.get("status") not in ("已移出", "已合并") and u not in deps]
    if missing:
        lines += ["", "## 尚无文档的单元", ""] + [f"- {u}（{progress[u].get('status')}）" for u in sorted(missing)]
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    clear_tmp(out)
    print(f"index.md：任务 {len(jobs)}，共享单元 {len(shared)}")
    if doubtful:
        print(f"没有通过校验的记录：{'、'.join(doubtful)}；放回草稿目录改好，再执行 progress.py done")
    for what, names in sorted(wording.items()):
        if len(names) > 1:
            print(f"说法不一致：{what}　" + "；".join(f"{n}（{'、'.join(sorted(ids))}）" for n, ids in sorted(names.items())))
    if left := sorted(p.name for p in (out / "_state" / "work").glob("*") if (progress.get(p.name) or {}).get("status") in ("完成", "部分完成", None)):
        print(f"提醒：_state/work/ 中还有已完成或不在清单中的单元：{'、'.join(left)}")


if __name__ == "__main__":
    main()
