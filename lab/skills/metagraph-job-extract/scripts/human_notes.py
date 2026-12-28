#!/usr/bin/env python3
"""What people wrote about a task in a list they keep by hand (人工清单), and how it compares with the code.

The list is copied by `progress.py init --human MAT-001=<file> --detail-col 功能详情`; the note 人工说明 in Job.md says which
row describes which task. Such a description names things and hints at gaps; it never proves what the code does.

Commands:
  clues  UNIT --state DIR              the short columns (name, address, entry, tables), to start tracing from
  detail <草稿目录>/evidence/X.md --repos name=path ...
                                       the long description, one row per statement for the table 人工说明对照表.
                                       Shown only when the ledger is complete, so that the code is read without its influence.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

from common import GAP_HEADER, HUMAN_HEADER, NO_SOURCE, RECORD_HEADINGS, evidence_ids, read_doc, section, split_list, table_rows
from contract import HUMAN_NOTE, digest, md_row, parse_job_md, parse_repo_args, table_records

SAME, DIFFERENT, ABSENT, UNREADABLE, SETTING = RESULTS = ("一致", "冲突", "代码里没找到", "缺源码", "环境取值")
MARK = "人工清单说明，未核实"  # stands beside anything the document takes from the list alone
ASK = "待核："
REF = re.compile(r"(\S+):(\d+)")
FROM_PEOPLE = re.compile(rf"{HUMAN_NOTE} (\S+:\d+)")  # 含义来源 of a ledger row
AT = re.compile(r"(E-[A-Za-z0-9]+):(\d+)(?:-(\d+))?")


def state_of(path: str | Path) -> Path | None:
    """The _state directory of the output that a draft or a finished document belongs to."""
    for p in Path(path).resolve().parents:
        if p.name == "_state":
            return p
        if (p / "_state").is_dir():
            return p / "_state"
    return None


def words(s: str) -> set[str]:
    """Names long enough to tell one task from another."""
    return {x.lower() for x in re.findall(r"[A-Za-z][A-Za-z0-9]{5,}", s)}


def elsewhere(unit: dict, cells: dict, others: dict[int, dict], skip: set[str]) -> list[int]:
    """Rows that name this task when the row given for it does not: the row was probably matched to the wrong task."""
    ours = words(" ".join([str(unit["entry"]), unit["key"], *(v for k, v in unit["note"].items() if k != HUMAN_NOTE)]))
    ours |= {re.sub(r"(?:Task|Job|Handler)$", "", x, flags=re.I) for x in words(str(unit["entry"]))}
    held = {n: ours & words(" ".join(v for k, v in c.items() if k not in skip)) for n, c in others.items()}
    common = {w for w in ours if sum(w in h for h in held.values()) > max(2, len(held) // 20)}  # an application name tells nothing
    mine = ours & words(" ".join(v for k, v in cells.items() if k not in skip)) - common
    best = max((len(h - common) for h in held.values()), default=0)
    return [] if mine or not best else [n for n, h in held.items() if len(h - common) == best]


def notes(state: Path | None, uid: str, listed: dict | None = None, data: dict | None = None) -> list[dict]:
    """The rows that describe a unit: [{ref, clues, detail, better}]. A note with better rows is not used. Empty when there are none or the list was not provided."""
    if state is None or not (state / "progress.yaml").exists() and data is None:
        return []
    data = data if data is not None else yaml.safe_load((state / "progress.yaml").read_text(encoding="utf-8")) or {}
    lists = data.get("human") or {}
    if not lists:
        return []
    listed = listed or parse_job_md((state / "Job.md").read_text(encoding="utf-8"))[0]
    out, read = [], {}
    mine = next((o for o in listed["objects"] if o["id"] == uid), None)
    for source, row in mine["human"] if mine else []:
        if source not in lists:
            continue
        kept = lists[source]
        if source not in read:
            read[source] = {r["row"]: r["cells"] for r in table_records((state / kept["file"]).read_text(encoding="utf-8"))}
        cells = read[source].get(row)
        if cells is None:
            raise SystemExit(f"{source} 没有第 {row} 行；清单和 Job.md 用的不是同一份")
        better = elsewhere(mine, cells, read[source], {kept["detail"], *kept["hide"]})
        out.append({"ref": f"{source}:{row}", "better": [f"第 {n} 行" for n in better], "detail": cells.get(kept["detail"], ""),
                    "clues": {k: " ".join(v.split()) for k, v in cells.items() if k and v and k != kept["detail"] and k not in kept["hide"]}})
    return out


def doubt(n: dict) -> str:
    return f"{n['ref']} 没有提到本任务的入口或标识，{'、'.join(n['better'][:5])}提到了；多半对错了行，不拿它对照，按“入口或归类有误”反馈给清单侧"


def fingerprint(found: list[dict]) -> str | None:
    """Changes when the text changes, not when rows move."""
    return digest([[n["clues"], n["detail"]] for n in found]) if found else None


def plain(s: str) -> str:
    return re.sub(r"[\s\"'“”‘’`|\\]+", "", s)


def statements(detail: str) -> list[str]:
    """A first cut into statements at commas and stops outside brackets; the agent splits or joins further."""
    out, now, depth = [], "", 0
    for c in detail:
        depth = max(0, depth + (c in "（(") - (c in "）)"))
        if c in "，,。；;\n" and not depth:
            out.append(now)
            now = ""
        else:
            now += c
    return [x for x in (s.strip(" \t\"“”") for s in [*out, now]) if len(plain(x)) > 1]


def uncovered(detail: str, quotes: list[str]) -> tuple[list[str], list[str]]:
    """(parts of the description no row quotes, quotes that are not in it)."""
    left, wrong = plain(detail), []
    for q in sorted(quotes, key=lambda x: -len(plain(x))):  # a long quote is not broken by a short one inside it
        p = plain(q)
        if not p or p not in plain(detail):
            wrong.append(q)
        else:
            left = left.replace(p, "\0", 1)
    return re.findall(r"[^\W_][\w.]{2,}", left), wrong


def check(path: Path, fm: dict, body: str, text: str, positions: set[str], open_at: set[str], ledger_rows: list[dict]) -> list[str]:
    """Every statement has a result and a place; nothing that only the list says passes as verified."""
    found = notes(state_of(path), str(fm.get("unit_id")))
    rows = [r for _, r in table_rows(section(body, RECORD_HEADINGS[2]), HUMAN_HEADER)]
    gaps = {g["待核项"]: g for _, g in table_rows(section(body, RECORD_HEADINGS[1]), GAP_HEADER)}
    misplaced = {n["ref"]: n for n in found if n["better"]}
    found = [n for n in found if not n["better"]]
    known = {n["ref"] for n in found}
    evidence = {str(e.get("id")) for e in fm.get("evidence") or []}
    errors = [f"人工说明 {doubt(n)}；删去对照表中的这些行" for i, n in misplaced.items() if any(r["人工说明"] == i for r in rows)]
    for n in found:
        left, wrong = uncovered(n["detail"], [r["原话"] for r in rows if r["人工说明"] == n["ref"]])
        errors += [f"人工说明 {n['ref']} 的这部分没有对照：{x}" for x in left]
        errors += [f"人工说明 {n['ref']} 中没有这句原话：{x}" for x in wrong]
    for r in rows:
        where, to, result = f"对照“{r['原话'][:30]}”", split_list(r["去向"]), r["对照结果"]
        if lost := [h for h in HUMAN_HEADER if r[h] in ("", "—", "-")]:
            errors.append(f"{where}：缺少{'、'.join(lost)}")
            continue
        if r["人工说明"] in misplaced:
            continue
        if r["人工说明"] not in known:
            errors.append(f"{where}：{r['人工说明']} 不是本任务的人工说明")
        if result not in RESULTS:
            errors.append(f"{where}：对照结果只能是 {'、'.join(RESULTS)}")
            continue
        places, asked = [x for x in to if x in positions], [x.removeprefix(ASK) for x in to if x.startswith(ASK)]
        errors += [f"{where}：去向“{x}”不对；写标准文档中的位置或“{ASK}待核项”" for x in to if x not in positions and not x.startswith(ASK)]
        errors += [f"{where}：待核项“{x}”没有列入第 2 节" for x in asked if x not in gaps]
        reasons = {gaps[x]["原因"].partition("：")[0] for x in asked if x in gaps}
        if result in (SAME, DIFFERENT, SETTING):
            cited = AT.findall(r["代码情况"])
            if not cited or any(i not in evidence for i, *_ in cited):
                errors.append(f"{where}：结果为{result}时，代码情况要写出证据编号和行号，如 E-03:41")
            if not places:
                errors.append(f"{where}：结果为{result}时，去向要写标准文档中的位置")
        if result == SETTING and not any(x.startswith("relatedConfigurations.") for x in places):
            errors.append(f"{where}：环境取值的去向须为读取它的那项 relatedConfigurations")
        if result in (DIFFERENT, ABSENT) and HUMAN_NOTE not in reasons:
            errors.append(f"{where}：结果为{result}时，去向要有“{ASK}待核项”，第 2 节中原因写“{HUMAN_NOTE}”")
        if result == ABSENT and not r["代码情况"].startswith("查过："):
            errors.append(f"{where}：没找到的，代码情况写“查过：哪些方法和语句”")
        if result == UNREADABLE:
            if NO_SOURCE not in reasons:
                errors.append(f"{where}：缺源码时，去向要有“{ASK}待核项”，第 2 节中原因写“{NO_SOURCE}：仓或文件”")
            if not places or not set(places) & open_at or any(x.startswith("RULE_") for x in places):
                errors.append(f"{where}：缺源码的说法写在步骤等位置并记为待核实，不写进规则")
            if MARK not in text:
                errors.append(f"{where}：标准文档中写到它的地方要标明“{MARK}”")
    for r in ledger_rows:
        if not (m := FROM_PEOPLE.fullmatch(r["含义来源"])):
            continue
        where, rules = f"登记“{r['证据']} {r['代码原文'][:40]}”", {x for x in split_list(r["去向"]) if x in positions}
        backed = any(h["人工说明"] == m[1] and h["对照结果"] == SAME and any(i == r["id"] and int(a) <= r["last"] and r["first"] <= int(b or a) for i, a, b in AT.findall(h["代码情况"]))
                     for h in rows)
        if not backed:
            errors.append(f"{where}：含义取自人工说明，对照表中却没有结果为一致、引用这一行的说法")
        if not any(g["原因"] == HUMAN_NOTE and rules & set(split_list(g["位置"])) for g in gaps.values()):
            errors.append(f"{where}：含义只有人工说明支持，须在第 2 节列一个待核项，原因写“{HUMAN_NOTE}”，位置含用到它的地方")
    return errors


def questions(fm: dict, body: str) -> list[dict]:
    """What only a person can settle, for human-questions.csv."""
    out, seen = [], set()
    gaps = [g for _, g in table_rows(section(body, RECORD_HEADINGS[1]), GAP_HEADER)]
    for _, r in table_rows(section(body, RECORD_HEADINGS[2]), HUMAN_HEADER):
        if r["对照结果"] in (DIFFERENT, ABSENT, UNREADABLE):
            asked = [x.removeprefix(ASK) for x in split_list(r["去向"]) if x.startswith(ASK)]
            seen.update(asked)
            out.append({"人工说明": r["人工说明"], "原话": r["原话"], "情况": r["对照结果"], "代码情况": r["代码情况"], "请确认": "；".join(asked)})
    return out + [{"人工说明": "", "原话": "", "情况": g["原因"], "代码情况": "", "请确认": g["待核项"]}
                  for g in gaps if g["原因"] in ("业务含义", HUMAN_NOTE) and g["待核项"] not in seen]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["clues", "detail"])
    ap.add_argument("what", help="单元编号，或证据文件")
    ap.add_argument("--state")
    ap.add_argument("--repos", nargs="*", default=[])
    a = ap.parse_args()
    if a.cmd == "clues":
        if not a.state:
            ap.error("clues 需要 --state")
        found = notes(Path(a.state).resolve(), a.what)
        print("没有人工说明" if not found else "只是线索，逐项由代码核实：")
        for n in found:
            if n["better"]:
                print(f"\n{doubt(n)}")
                continue
            print(f"\n{n['ref']}", *(f"- {k}：{v}" for k, v in n["clues"].items()), sep="\n")
            print("- 详细说明：" + (f"有，{len(plain(n['detail']))} 字，登记完整后再看" if plain(n["detail"]) else "无"))
        return
    if not a.repos:
        ap.error("detail 需要 --repos")
    from code_points import check_ledger
    fm, body = read_doc(a.what)
    report = check_ledger(fm, body, parse_repo_args(a.repos))
    if report["missing"] or report["errors"]:
        sys.exit(f"代码登记还不完整（没登记 {len(report['missing'])} 处，错误 {len(report['errors'])} 处）；先按 code_points.py 补完，再看人工说明")
    found = [n for n in notes(state_of(a.what), str(fm.get("unit_id"))) if plain(n["detail"])]
    for n in found:
        if n["better"]:
            print(doubt(n))
    found = [n for n in found if not n["better"]]
    if not found:
        print("没有详细说明，不用对照")
        return
    for n in found:
        print(f"{n['ref']} 原文：\n{n['detail'].strip()}\n")
    print("放进第 3 节，一句说法一行；粗切的句子可以再拆或合并，原话照抄：\n")
    print(md_row(HUMAN_HEADER) + "\n" + md_row(["---"] * len(HUMAN_HEADER)))
    for n in found:
        for s in statements(n["detail"]):
            print(md_row([n["ref"], s]) + "  |  |  |")


if __name__ == "__main__":
    main()
