#!/usr/bin/env python3
"""Progress manifest for resumable runs (_state/progress.yaml). See references/incremental.md.

Commands:
  init   --state <产物根目录>/<范围>/job-extract/_state --list Job.md [--only-purpose 业务 ...] [--repos name=path ...]
                                           copy the task list and take the 纳入 rows; unchanged units keep their status
         [--human MAT-001=<人工清单> --detail-col 功能详情 [--hide-col 分析责任人 ...]]
                                           also copy a list kept by people; its rows are matched through the note 人工说明
  next   --state DIR [--max-fail 3] [--ready]
                                           list units to process, shared units first, then by purpose; --ready keeps
                                           those that may start now, side by side
  start  UNIT --state DIR                  mark in progress and create its draft directory _state/work/UNIT/
  done   UNIT --state DIR [--repos name=path ...]
                                           validate the draft, move it to its final place, mark done, remove the draft directory
  fail   UNIT --reason TEXT --state DIR    mark failed, count attempts
  reset  UNIT... --state DIR               mark pending again (incremental re-run)
  retire UNIT... --state DIR               mark removed
  touch  --out DIR --checked name=snapshot ... [--skip UNIT...]
                                           record checked snapshots for done units in the progress manifest
  add-shared UNIT --type table --state DIR add a shared unit recognised while mining
  feedback --out DIR --kind 漏检 --at 位置 --text 说明 [--task JOB-0001]
                                           append to feedback.yaml; the inventory itself is never edited here
  status --state DIR                       counts per status

Only one process may run this script at a time: with sub-agents, the main agent alone calls it.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import yaml

from common import CHECKED, GAP_HEADER, is_task_doc, read_doc, record_path, seal, table_rows, write_doc
from contract import (EXTRACT, FEEDBACK_KINDS, HUMAN_LIST, HUMAN_NOTE, PURPOSES, SHARED_TYPES, check_out, check_scope, decode, digest, parse_job_md,
                      parse_repo_args, snapshot, table_records, write_yaml)
from human_notes import doubt, fingerprint, notes as human_notes
from standard import LISTS, TaskDoc, rows

PENDING, RUNNING, DONE, PARTIAL, FAILED, RETIRED, FILTERED = "待处理", "进行中", "完成", "部分完成", "失败", "已移出", "筛选排除"


def load(state: str) -> dict:
    p = Path(state) / "progress.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {"inventory_fingerprint": None, "units": {}}


def save(state: str, data: dict) -> None:
    write_yaml(Path(state) / "progress.yaml", data)


def unit(data: dict, uid: str) -> dict:
    if uid not in data["units"]:
        sys.exit(f"进度清单中没有单元：{uid}")
    return data["units"][uid]


def order_key(item):
    uid, u = item
    t = u.get("type", "job")
    if t in SHARED_TYPES:
        return (SHARED_TYPES.index(t), 0, uid)
    p = u.get("purpose", "待判断")
    return (len(SHARED_TYPES), PURPOSES.index(p) if p in PURPOSES else len(PURPOSES), uid)


KEY_FIELDS = ("key", "repo", "entry_path", "entry", "evidence", "timing", "note")


def pinned(state: str) -> dict | None:
    p = Path(state) / "Job.md"
    return parse_job_md(p.read_text(encoding="utf-8"))[0] if p.exists() else None


def identity(t: dict) -> dict:
    """What a task is, as far as mining is concerned. Rows of a list kept by people move about; their text is compared instead."""
    where = [(s, f"第 {n} 行") for s, n, _ in t["human"]]
    return {**{k: t[k] for k in KEY_FIELDS}, "note": {k: v for k, v in t["note"].items() if k != HUMAN_NOTE},
            "evidence": [e for e in t["evidence"] if (e["source"], e["path"]) not in where]}


def keep_lists(data: dict, state: Path, given: dict, detail: str, hide: list[str], listed: dict) -> list[str]:
    """Copy the lists kept by people into _state/human/. Returns what the user should know."""
    used = {s for t in listed["objects"] for s, *_ in t["human"]}
    for source, path in given.items():
        if source not in used:
            sys.exit(f"Job.md 中没有任务的“{HUMAN_NOTE}”指向 {source}；行号后面没有任务名的旧写法也不算。由清单侧登记材料、重新导入并对账后发布")
        text = decode(Path(path).read_bytes())
        found = table_records(text)
        for col in (detail, *hide):
            if not found or col not in found[0]["cells"]:
                sys.exit(f"{source} 没有列“{col}”，现有列：{list(found[0]['cells']) if found else []}")
        to = state / "human" / f"{source}.txt"
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(text, encoding="utf-8", newline="")
        data.setdefault("human", {})[source] = {"file": f"human/{to.name}", "detail": detail, "hide": hide, "digest": digest(text)}
    lacking = sorted(used - set(data.get("human") or {}))
    return [f"没有提供{HUMAN_LIST} {'、'.join(lacking)}，对应任务不做人工说明对照；要用时加 --human"] if lacking else []


def sync(data: dict, state: str, list_file: str, only: list[str], repos: dict, allow: bool, human: dict, detail: str, hide: list[str]) -> str:
    """Copy Job.md and sync units with it. Later changes to the original do not affect this run until init is run again."""
    text = Path(list_file).read_text(encoding="utf-8")
    new, notes = parse_job_md(text)
    for s in new["sources"]:
        if s["snapshot"] and s["id"] in repos and snapshot(repos[s["id"]][0]) != s["snapshot"]:
            sys.exit(f"{s['id']} 的本地代码与 Job.md 的基线 {s['snapshot']} 不一致")
    before = pinned(state)
    if before:
        check_scope(Path(state).resolve().parent, *({s["id"] for s in x["sources"] if s["snapshot"]} for x in (before, new)), allow)
    notes += keep_lists(data, Path(state), human, detail, hide, new)
    old = {t["id"]: t for t in before["objects"]} if before else {}
    tasks = {t["id"]: t for t in new["objects"] if t["choice"] == "纳入"}
    units, added, changed = data["units"], 0, []
    wanted = {uid: {"type": kind} for t in tasks.values() for kind, uid in t["shared"]}
    wanted |= {i: {"type": "job", "purpose": t["purpose"]} for i, t in tasks.items()}
    for uid, info in wanted.items():
        if uid not in units:
            units[uid] = {"status": PENDING, "fails": 0}
            added += 1
        u = units[uid]
        u.update(info, origin="list")
        if u["status"] == RETIRED:
            u["status"] = PENDING
        if info["type"] != "job":
            continue
        said = fingerprint(human_notes(Path(state), uid, new, data))
        if uid in old and (identity(old[uid]) != identity(tasks[uid]) or said != u.get("human")):
            changed.append(uid)
            u.update(status=PENDING, fails=0)
        u.update({"human": said} if said else {})
        if not said:
            u.pop("human", None)
        if only and info["purpose"] not in only:
            if u["status"] in (PENDING, FAILED):
                u["status"] = FILTERED
        elif u["status"] == FILTERED:
            u["status"] = PENDING
    gone = [uid for uid, u in units.items() if uid not in wanted and u.get("origin") == "list" and u["status"] != RETIRED]
    for uid in gone:
        units[uid]["status"] = RETIRED
    data["inventory_fingerprint"] = digest(text)
    data["unfinished_checks"] = [f"{s['id']}（{s['result']}）：{s['note']}" for s in new["sources"] if s["result"] != "已完成"]
    data["not_mined"] = {c: sum(t["choice"] == c for t in new["objects"]) for c in ("待定", "排除")}
    Path(state).mkdir(parents=True, exist_ok=True)
    (Path(state) / "Job.md").write_text(text, encoding="utf-8")
    return "\n".join([f"Job.md {data['inventory_fingerprint']}：新增 {added} 个单元，移出 {len(gone)} 个，"
                      f"清单内容有变需重做 {len(changed)} 个 {changed or ''}，共 {len(units)} 个；"
                      f"不抽取：待定 {data['not_mined']['待定']} 个，排除 {data['not_mined']['排除']} 个",
                      *(f"提醒：{n}" for n in notes), *(f"未完成的检查项：{x}" for x in data["unfinished_checks"])])


def stable_codes(data: dict, uid: str, doc: Path) -> dict:
    """Codes others refer to. The task code must be unique; codes that disappear are reported, not blocked."""
    task = TaskDoc(doc)
    new = {"任务": [task.fields["code"]] if "code" in task.fields else [], "规则": sorted(task.rules),
           **{kind: [str(r.get(LISTS[f][0])) for r in rows(task.fields, f)]
              for kind, f in (("计划", "scheduling"), ("实体", "relatedEntities"), ("配置", "relatedConfigurations"),
                              ("数据操作", "dataOperations"), ("异常", "potentialIssues"))}}
    for other, u in data["units"].items():
        if other != uid and set((u.get("codes") or {}).get("任务", [])) & set(new["任务"]):
            sys.exit(f"任务编码 {new['任务'][0]} 已被 {other} 使用")
        if other != uid and u.get("doc") and Path(u["doc"]).name == doc.name:
            sys.exit(f"文件 {doc.name} 已被 {other} 使用；任务名称须能区分这两个任务")
    for kind, old in (data["units"][uid].get("codes") or {}).items():
        if gone := sorted(set(old) - set(new[kind])):
            print(f"提醒：上一版的{kind}编码 {gone} 不见了。含义没变就沿用旧编码；确实合并、拆分或废止的，在运行汇总写明去向")
    return new


def drafted(state: Path, uid: str, kind: str) -> Path:
    """The one draft of a unit: _state/work/<unit>/jobs/X.md with evidence/X.md, or shared/X.md."""
    folder = state / "work" / uid / ("shared" if kind in SHARED_TYPES else "jobs")
    found = sorted(folder.glob("*.md"))
    if len(found) != 1:
        sys.exit(f"{folder} 中应有一份草稿，实际 {len(found)} 份")
    return found[0]


def promote(state: Path, uid: str, draft: Path) -> str:
    """Move a validated draft to its final place and drop the unit's draft directory. Returns the path inside the output."""
    out, work = state.parent, state / "work" / uid
    for p in dict.fromkeys((record_path(draft), draft)):  # evidence first: a document never stands without it
        to = out / p.parent.name / p.name
        to.parent.mkdir(parents=True, exist_ok=True)
        p.replace(to)
    if (work / "tmp").is_dir():
        shutil.rmtree(work / "tmp")
    if left := [p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()]:
        print(f"提醒：{work} 中还有 {'、'.join(left)}，确认不要后删除")
    else:
        shutil.rmtree(work)
    return f"{draft.parent.name}/{draft.name}"


def archive(state: Path, old: str | None, new: str) -> None:
    """jobs/ and evidence/ hold one version of each task; an earlier one moves to _state/history."""
    if not old or Path(old).name == Path(new).name:
        return
    previous = state.parent / "jobs" / Path(old).name
    for p in (previous, record_path(previous)):
        if p.exists():
            to = state / "history" / p.parent.name / p.name
            to.parent.mkdir(parents=True, exist_ok=True)
            p.replace(to)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "next", "start", "done", "fail", "reset", "retire", "touch", "add-shared", "feedback", "status"])
    ap.add_argument("units", nargs="*")
    ap.add_argument("--state")
    ap.add_argument("--only-purpose", nargs="*", default=[], choices=PURPOSES)
    ap.add_argument("--list")
    ap.add_argument("--human", nargs="*", default=[], help="<材料编号>=<人工清单文件>")
    ap.add_argument("--detail-col")
    ap.add_argument("--hide-col", nargs="*", default=[], help="不给挖掘者看的列，如责任人")
    ap.add_argument("--type", choices=SHARED_TYPES)
    ap.add_argument("--kind", choices=FEEDBACK_KINDS)
    ap.add_argument("--at", default="")
    ap.add_argument("--text")
    ap.add_argument("--task")
    ap.add_argument("--ready", action="store_true")
    ap.add_argument("--allow-source-change", action="store_true")
    ap.add_argument("--reason", default="")
    ap.add_argument("--max-fail", type=int, default=3)
    ap.add_argument("--repos", nargs="*", default=[])
    ap.add_argument("--out")
    ap.add_argument("--checked", nargs="*", default=[])
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()

    if a.cmd == "touch":
        checked = {k: v for k, v in (c.split("=", 1) for c in a.checked)}
        n = 0
        state = Path(a.out) / "_state"
        data = load(state)
        for uid, u in data["units"].items():
            if uid not in a.skip and u["status"] in (DONE, PARTIAL):
                u.setdefault("last_checked", {}).update(checked)
                n += 1
        if n:
            save(state, data)
        print(f"已更新 {n} 个单元的复核记录")
        return

    if a.cmd == "feedback":
        if not (a.out and a.kind and a.text and a.at):
            ap.error("feedback 需要 --out、--kind、--at、--text")
        p = Path(a.out) / "feedback.yaml"
        items = (yaml.safe_load(p.read_text(encoding="utf-8")) or []) if p.exists() else []
        fb = {"kind": a.kind, "task": a.task, "at": a.at, "text": a.text,
              "inventory_fingerprint": load(Path(a.out) / "_state")["inventory_fingerprint"]}
        fb = {"id": "FB-" + digest(fb)[:8], **fb}
        if fb["id"] not in {x["id"] for x in items}:
            write_yaml(p, items + [fb])
        print(fb["id"])
        return

    data = load(a.state)
    if a.cmd == "init":
        if not a.list:
            ap.error("init 需要 --list <Job.md>")
        if a.human and not a.detail_col:
            ap.error("--human 需要 --detail-col，写明哪一列是详细说明")
        if any("=" not in x for x in a.human):
            ap.error("--human 写成 材料编号=文件")
        if Path(a.state).name != "_state":
            ap.error("--state 须为 <产物根目录>/<范围>/job-extract/_state")
        check_out(Path(a.state).resolve().parent, EXTRACT, parse_repo_args(a.repos))
        msg = sync(data, a.state, a.list, a.only_purpose, parse_repo_args(a.repos), a.allow_source_change,
                   dict(x.split("=", 1) for x in a.human), " ".join((a.detail_col or "").split()), [" ".join(x.split()) for x in a.hide_col])
        save(a.state, data)
        print(msg)
    elif a.cmd == "add-shared":
        if not a.type:
            ap.error("add-shared 需要 --type")
        for uid in a.units:
            data["units"].setdefault(uid, {"type": a.type, "status": PENDING, "fails": 0, "origin": "mining"})
        save(a.state, data)
    elif a.cmd == "next":
        left = [(uid, u) for uid, u in sorted(data["units"].items(), key=order_key)
                if u["status"] in (PENDING, RUNNING) or (u["status"] == FAILED and u.get("fails", 0) < a.max_fail)]
        if a.ready and left:  # one stage at a time: each kind of shared unit, then the tasks
            stage = order_key(left[0])[0]
            left = [x for x in left if order_key(x)[0] == stage and x[1]["status"] != RUNNING]
        for uid, u in left:
            print(f"{uid}\t{u.get('type')}\t{u['status']}")
    elif a.cmd == "start":
        for uid in a.units:
            unit(data, uid)["status"] = RUNNING
            work = Path(a.state).resolve() / "work" / uid
            work.mkdir(parents=True, exist_ok=True)
            print(f"{uid} 的草稿目录：{work}")
        save(a.state, data)
    elif a.cmd == "done":
        from validate_doc import validate
        uid = a.units[0]
        u, state = unit(data, uid), Path(a.state).resolve()
        draft = drafted(state, uid, u.get("type", "job"))
        report = validate(str(draft), parse_repo_args(a.repos))
        if report["errors"] or report.get("unanswered"):
            print("校验未通过，未标记完成：", *report["errors"], *(f"警告没有处理：{w}" for w in report.get("unanswered", [])), sep="\n  ")
            sys.exit(1)
        if u.get("type", "job") == "job" and any(w.startswith("未提供 --repos") for w in report["warnings"]):
            sys.exit("须用 --repos 提供全部来源，否则没有核对登记是否完整")
        fm, body = read_doc(record_path(draft))
        if fm.get("unit_id") != uid:
            sys.exit(f"文档的 unit_id 是 {fm.get('unit_id')}，不是 {uid}")
        if (fm.get("run") or {}).get("inventory_fingerprint") != data.get("inventory_fingerprint"):
            sys.exit("文档记录的清单指纹与本轮使用的 Job.md 不一致，应为 " + str(data.get("inventory_fingerprint")) + "")
        listed = pinned(a.state)
        for s in listed["sources"]:
            used = ((fm.get("run") or {}).get("sources") or {}).get(s["id"])
            if s["snapshot"] and used not in (None, s["snapshot"]):
                sys.exit(f"文档使用的 {s['id']} 快照与 Job.md 的基线不一致")
        for t in listed["objects"]:
            if t["id"] == uid and t["entry"] != fm.get("entry"):
                sys.exit(f"证据文件的入口与清单不一致，应为 {t['entry']}；清单有误时用 feedback 反馈")
            if t["id"] == uid and t["timing"] != fm.get("timing"):
                sys.exit(f"证据文件的定时依据与清单不一致，应为 {t['timing']}")
        told = state.parent / "feedback.yaml"
        sent = [x for x in (yaml.safe_load(told.read_text(encoding="utf-8")) or [] if told.exists() else []) if x.get("task") == uid]
        if str(fm.get("route_vs_list", "")).startswith("不符") and not sent:
            sys.exit(f"{uid} 的派活方式与清单不符，先用 feedback --task {uid} 反馈：{fm['route_vs_list']}")
        for n in human_notes(state, uid, listed, data) if is_task_doc(draft) else []:
            if n["better"] and not any(x["kind"] == FEEDBACK_KINDS[3] for x in sent):
                sys.exit(f"先用 feedback --task {uid} --kind {FEEDBACK_KINDS[3]} 反馈：人工说明 {doubt(n)}")
        u.pop("last_checked", None)
        if is_task_doc(draft):
            u["codes"] = stable_codes(data, uid, draft)
        lacking = list(dict.fromkeys(f"{g['原因']}（{g['待核项']}）" for _, g in table_rows(body, GAP_HEADER)))  # why a task is only partly done
        fm[CHECKED] = {"errors": 0, "kept_warnings": len(report["warnings"]), "digest": seal(fm, body, draft if is_task_doc(draft) else None)}
        write_doc(record_path(draft), fm, body)
        doc = promote(state, uid, draft)
        if doc.startswith("jobs/"):
            archive(state, u.get("doc"), doc)
        partial = str(fm.get("status", "")).startswith("部分完成")
        u.update(status=PARTIAL if partial else DONE, doc=doc, run=fm.get("run"), reason="；".join(lacking) if partial else "")
        save(a.state, data)
        print(f"{uid} {u['status']}")
    elif a.cmd == "fail":
        u = unit(data, a.units[0])
        u.update(status=FAILED, fails=u.get("fails", 0) + 1, reason=a.reason)
        save(a.state, data)
    elif a.cmd in ("reset", "retire"):
        for uid in a.units:
            u = unit(data, uid)
            u["status"] = PENDING if a.cmd == "reset" else RETIRED
            if a.cmd == "reset":
                u["fails"] = 0
        save(a.state, data)
    elif a.cmd == "status":
        counts: dict = {}
        for u in data["units"].values():
            counts[u["status"]] = counts.get(u["status"], 0) + 1
        print(yaml.safe_dump(counts, allow_unicode=True))


if __name__ == "__main__":
    main()
