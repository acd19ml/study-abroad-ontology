#!/usr/bin/env python3
"""Progress manifest for resumable runs (_state/progress.yaml). See references/incremental.md.

Commands:
  init   --state <产物根目录>/<范围>/job-extract/_state --model 元模型编码 --list Job.md [--only-purpose 业务 ...] [--repos name=path ...]
                                           copy the task list and take the 纳入 rows; unchanged units keep their status;
                                           documents go to <产物根目录>/<元模型编码>/Job/
  next   --state DIR [--max-fail 3] [--ready]
                                           list units to process, shared units first, then by purpose; --ready keeps
                                           those that may start now, side by side
  start  UNIT --state DIR                  mark in progress, create its draft directory _state/work/UNIT/ and print the codes it may use
  done   UNIT --state DIR [--repos name=path ...]
                                           validate the draft, move it to its final place, mark done, remove the draft directory
  merge  UNIT... --into UNIT --state DIR   tasks of one name that do the same thing become one document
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
import re
import shutil
import sys
from pathlib import Path

import yaml

from common import CHECKED, GAP_HEADER, SKILL_VERSION, is_task_doc, read_doc, record_path, seal, table_rows, write_doc
from contract import (EXTRACT, FEEDBACK_KINDS, PURPOSES, SCOPE, SHARED_TYPES, check_out, check_scope, digest, key_parts,
                      parse_job_md, parse_repo_args, snapshot, write_yaml)
from standard import STANDARD_VERSION, TaskDoc, file_name

PENDING, RUNNING, DONE, PARTIAL, FAILED, RETIRED, FILTERED, MERGED = "待处理", "进行中", "完成", "部分完成", "失败", "已移出", "筛选排除", "已合并"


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
LIST_ROW = re.compile(r"第 \d+ 行")  # a row of the list the inventory was given
NOT_IDENTITY = ("待决问题", "人工说明")  # the number of a question; what older lists said about rows


def pinned(state: str) -> dict | None:
    p = Path(state) / "Job.md"
    return parse_job_md(p.read_text(encoding="utf-8"))[0] if p.exists() else None


def identity(t: dict) -> dict:
    """What a task is, as far as mining is concerned: rows and question numbers move about without changing it."""
    return {**{k: t[k] for k in KEY_FIELDS}, "note": {k: v for k, v in t["note"].items() if k not in NOT_IDENTITY},
            "evidence": [e for e in t["evidence"] if not LIST_ROW.fullmatch(e["path"])]}


def redo(data: dict, uid: str) -> None:
    if data["units"][uid]["status"] != RETIRED:
        data["units"][uid].update(status=PENDING, fails=0)


def split(data: dict, uid: str) -> None:
    """Undo a merge: both documents have to be written again."""
    if into := data["units"][uid].pop("into", None):
        data["units"][uid].update(status=PENDING, fails=0)
        redo(data, into)


def same_named(tasks: dict) -> list[list[str]]:
    """Tasks that differ in nothing but the deployment unit: candidates for one document."""
    groups: dict[tuple, list[str]] = {}
    for uid, t in tasks.items():
        groups.setdefault(key_parts(t["key"])[:3], []).append(uid)
    return [sorted(ids) for ids in groups.values() if len(ids) > 1]


def codes_for(key: str) -> list[str]:
    """The codes a task may take, the usual one first: the scheduled name, with what tells it from others of that name."""
    _, name, arg, place = key_parts(key)
    if "#" in name:
        owner, _, method = name.partition("#")
        name = f"{owner.split('.')[-1]}_{method}"
    values = "_".join(x.split("=", 1)[-1] for x in arg.split("&")) if arg else ""
    full = "_".join(x for x in (name, values) if x)
    return [file_name(x) for x in dict.fromkeys((full, f"{full}_{place}" if place else full, name))]


def sync(data: dict, state: str, list_file: str, only: list[str], repos: dict, allow: bool) -> str:
    """Copy Job.md and sync units with it. Later changes to the original do not affect this run until init is run again."""
    text = Path(list_file).read_text(encoding="utf-8")
    new, notes = parse_job_md(text)
    for s in new["sources"]:
        if s["snapshot"] and s["id"] in repos and snapshot(repos[s["id"]][0]) != s["snapshot"]:
            sys.exit(f"{s['id']} 的本地代码与 Job.md 的基线 {s['snapshot']} 不一致")
    before = pinned(state)
    if before:
        check_scope(Path(state).resolve().parent, *({s["id"] for s in x["sources"] if s["snapshot"]} for x in (before, new)), allow)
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
        if uid in old and identity(old[uid]) != identity(tasks[uid]):
            changed.append(uid)
            if u["status"] == MERGED:
                redo(data, u["into"])
            else:
                u.update(status=PENDING, fails=0)
        u.pop("human", None)  # written by versions 1.4 to 1.6
        if only and info["purpose"] not in only:
            if u["status"] in (PENDING, FAILED):
                u["status"] = FILTERED
        elif u["status"] == FILTERED:
            u["status"] = PENDING
    gone = [uid for uid, u in units.items() if uid not in wanted and u.get("origin") == "list" and u["status"] != RETIRED]
    for uid in gone:
        split(data, uid)
        units[uid]["status"] = RETIRED
    for uid, u in units.items():  # what was merged into a task that is gone stands alone again
        if u["status"] == MERGED and units[u["into"]]["status"] == RETIRED:
            split(data, uid)
    data.pop("human", None)
    data["inventory_fingerprint"] = digest(text)
    data["unfinished_checks"] = [f"{s['id']}（{s['result']}）：{s['note']}" for s in new["sources"] if s["result"] != "已完成"]
    data["not_mined"] = {c: sum(t["choice"] == c for t in new["objects"]) for c in ("待定", "排除")}
    Path(state).mkdir(parents=True, exist_ok=True)
    (Path(state) / "Job.md").write_text(text, encoding="utf-8")
    return "\n".join([f"Job.md {data['inventory_fingerprint']}：新增 {added} 个单元，移出 {len(gone)} 个，"
                      f"清单内容有变需重做 {len(changed)} 个 {changed or ''}，共 {len(units)} 个；"
                      f"不抽取：待定 {data['not_mined']['待定']} 个，排除 {data['not_mined']['排除']} 个",
                      *(f"同名任务，读过代码再决定要不要合并：{'、'.join(ids)}" for ids in same_named(tasks) if len({units[i].get("into", i) for i in ids}) > 1),
                      *(f"提醒：{n}" for n in notes), *(f"未完成的检查项：{x}" for x in data["unfinished_checks"])])


def stable_codes(data: dict, uid: str, doc: Path) -> dict:
    """Codes others refer to. The task code must be unique; codes that disappear are reported, not blocked."""
    task = TaskDoc(doc)
    new = {"任务": [task.code], "规则": sorted(task.rules), "计划": [r["计划标识"] for r in task.plans], "实体": list(task.entities), "配置": list(task.switches),
           "数据操作": [r["操作编码"] for r in task.operations], "异常": [r["编码"] for r in task.issues]}
    for other, u in data["units"].items():
        if other != uid and task.code.lower() in {str(x).lower() for x in (u.get("codes") or {}).get("任务", [])}:
            sys.exit(f"任务编码 {task.code} 已被 {other} 使用；同名但做不同事的，编码加上参数值或部署单元")
    for kind, old in (data["units"][uid].get("codes") or {}).items():
        if gone := sorted(set(old) - set(new[kind])):
            print(f"提醒：上一版的{kind}编码 {gone} 不见了。含义没变就沿用旧编码；确实合并、拆分或废止的，在运行汇总写明去向")
    return new


def drafted(state: Path, uid: str, kind: str) -> Path:
    """The one draft of a unit: _state/work/<unit>/carriers/X.json with evidence/X.md and Job/X.md, or shared/X.md."""
    folder, pattern = state / "work" / uid / ("shared" if kind in SHARED_TYPES else "carriers"), "*.md" if kind in SHARED_TYPES else "*.json"
    found = sorted(folder.glob(pattern))
    if len(found) != 1:
        sys.exit(f"{folder} 中应有一份草稿，实际 {len(found)} 份")
    return found[0]


def published(state: Path, model: str, doc: Path) -> Path:
    """<产物根目录>/<元模型编码>/Job/X.md; every scope below the same root writes to that directory."""
    return state.parent.parent.parent / model / "Job" / f"{doc.stem}.md"


def promote(state: Path, uid: str, draft: Path, model: str) -> str:
    """Move a validated draft to its final place and drop the unit's draft directory. Returns the path inside the output."""
    out, work = state.parent, state / "work" / uid
    moves = [(draft, out / draft.parent.name / draft.name)]
    if is_task_doc(draft):  # evidence first: a document never stands without it
        moves = [(record_path(draft), record_path(moves[0][1])), *moves, (work / "Job" / f"{draft.stem}.md", published(state, model, draft))]
    for p, to in moves:
        to.parent.mkdir(parents=True, exist_ok=True)
        p.replace(to)
    if (work / "tmp").is_dir():
        shutil.rmtree(work / "tmp")
    if left := [p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()]:
        print(f"提醒：{work} 中还有 {'、'.join(left)}，确认不要后删除")
    else:
        shutil.rmtree(work)
    return f"{draft.parent.name}/{draft.name}"


def archive(state: Path, u: dict) -> None:
    """One version of each task is in place; the one before it moves to _state/history/<name>/<version>/."""
    if not u.get("doc"):
        return
    old = state.parent / u["doc"]
    if old.suffix == ".json":
        files = [old, record_path(old), *([state.parent.parent.parent / u["published"]] if u.get("published") else [])]
        version = TaskDoc(old).version if old.exists() else ""
    else:  # written by 1.x: jobs/X.md with evidence/X.md
        files, version = [old, state.parent / "evidence" / old.name], ""
    to = base = state / "history" / old.stem / (version or "1.x")
    n = 1
    while to.exists():
        n += 1
        to = base.with_name(f"{base.name}-{n}")
    for p, kind in zip(files, ("carriers", "evidence", "Job") if old.suffix == ".json" else ("jobs", "evidence")):
        if p.exists():
            (to / kind).mkdir(parents=True, exist_ok=True)
            p.replace(to / kind / p.name)


def refuse_foreign(state: Path, u: dict, model: str, draft: Path) -> Path:
    """The final place of a document, unless a file that this unit did not publish is already there."""
    to = published(state, model, draft)
    if to.exists() and u.get("published") != to.relative_to(state.parent.parent.parent).as_posix():
        sys.exit(f"{to} 已经存在，不是本单元发布的，可能属于别的范围；核对是不是同一个任务，不是的话编码加上部署单元")
    return to


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "next", "start", "done", "merge", "fail", "reset", "retire", "touch", "add-shared", "feedback", "status"])
    ap.add_argument("units", nargs="*")
    ap.add_argument("--state")
    ap.add_argument("--only-purpose", nargs="*", default=[], choices=PURPOSES)
    ap.add_argument("--list")
    ap.add_argument("--model", help="元模型编码，由用户给出")
    ap.add_argument("--into")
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
        if Path(a.state).name != "_state":
            ap.error("--state 须为 <产物根目录>/<范围>/job-extract/_state")
        out = check_out(Path(a.state).resolve().parent, EXTRACT, parse_repo_args(a.repos))
        model = a.model or data.get("model")
        if not model or not SCOPE.fullmatch(model) or model == out.parent.name:
            ap.error("init 需要 --model <元模型编码>，由用户给出，不能与范围同名")
        if data.get("model") not in (None, model):
            ap.error(f"这个范围已经用元模型编码 {data['model']}；换编码须先由用户决定原有文档怎么处理")
        data["model"] = model
        msg = sync(data, a.state, a.list, a.only_purpose, parse_repo_args(a.repos), a.allow_source_change)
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
        listed = {t["id"]: t for t in (pinned(a.state) or {"objects": []})["objects"]}
        for uid in a.units:
            if unit(data, uid)["status"] == MERGED:
                sys.exit(f"{uid} 已并入 {data['units'][uid]['into']}")
            unit(data, uid)["status"] = RUNNING
            work = Path(a.state).resolve() / "work" / uid
            work.mkdir(parents=True, exist_ok=True)
            print(f"{uid} 的草稿目录：{work}")
            if uid in listed:
                print(f"{uid} 的任务编码：{' 或 '.join(codes_for(listed[uid]['key']))}（第一个是通常用的）")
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
        joined = {k for k, x in data["units"].items() if x.get("into") == uid}
        if set(fm.get("merged") or {}) != joined:
            sys.exit(f"证据文件的 merged 与登记的合并不一致，应为 {'、'.join(sorted(joined)) or '没有'}；先用 merge 登记")
        for t in listed["objects"]:
            told = fm.get("entry") if t["id"] == uid else (fm.get("merged") or {}).get(t["id"])
            if t["id"] in joined | {uid} and t["entry"] != told:
                sys.exit(f"证据文件中 {t['id']} 的入口与清单不一致，应为 {t['entry']}；清单有误时用 feedback 反馈")
            if t["id"] == uid and (code := fm.get("code")) not in codes_for(t["key"]):
                sys.exit(f"任务编码 {code} 不对，应为 {' 或 '.join(codes_for(t['key']))}；清单中的任务名有误时用 feedback 反馈")
            if t["id"] == uid and t["timing"] != fm.get("timing"):
                sys.exit(f"证据文件的定时依据与清单不一致，应为 {t['timing']}")
        told = state.parent / "feedback.yaml"
        sent = [x for x in (yaml.safe_load(told.read_text(encoding="utf-8")) or [] if told.exists() else []) if x.get("task") == uid]
        if str(fm.get("route_vs_list", "")).startswith("不符") and not sent:
            sys.exit(f"{uid} 的派活方式与清单不符，先用 feedback --task {uid} 反馈：{fm['route_vs_list']}")
        u.pop("last_checked", None)
        job = is_task_doc(draft)
        if job:
            to = refuse_foreign(state, u, data["model"], draft)
            u["codes"] = stable_codes(data, uid, draft)
        fm["run"] = {**fm["run"], "skill_version": SKILL_VERSION, **({"standard_version": STANDARD_VERSION} if job else {})}
        lacking = list(dict.fromkeys(f"{g['原因']}（{g['待核项']}）" for _, g in table_rows(body, GAP_HEADER)))  # why a task is only partly done
        fm[CHECKED] = {"errors": 0, "kept_warnings": len(report["warnings"]), "digest": seal(fm, body, draft if job else None)}
        write_doc(record_path(draft), fm, body)
        if job:
            archive(state, u)
            u["published"] = to.relative_to(state.parent.parent.parent).as_posix()
        doc = promote(state, uid, draft, data["model"])
        partial = str(fm.get("status", "")).startswith("部分完成")
        u.update(status=PARTIAL if partial else DONE, doc=doc, run=fm.get("run"), reason="；".join(lacking) if partial else "")
        save(a.state, data)
        print(f"{uid} {u['status']}")
    elif a.cmd == "merge":
        if not a.into or a.into in a.units:
            ap.error("merge 需要 --into <单元>")
        keys = {t["id"]: key_parts(t["key"])[:3] for t in pinned(a.state)["objects"]}
        if unit(data, a.into)["status"] == MERGED:
            sys.exit(f"{a.into} 自己已并入 {data['units'][a.into]['into']}")
        for uid in a.units:
            u = unit(data, uid)
            if keys.get(uid) is None or keys.get(uid) != keys.get(a.into):
                sys.exit(f"{uid} 与 {a.into} 不同名，不能合并")
            if any(x.get("into") == uid for x in data["units"].values()):
                sys.exit(f"已有任务并入 {uid}，换个方向合并")
            if u.get("doc"):
                archive(Path(a.state).resolve(), u)
            for k in ("doc", "published", "codes"):
                u.pop(k, None)
            u.update(status=MERGED, into=a.into)
        if data["units"][a.into]["status"] != RUNNING:
            redo(data, a.into)
        save(a.state, data)
    elif a.cmd == "fail":
        u = unit(data, a.units[0])
        u.update(status=FAILED, fails=u.get("fails", 0) + 1, reason=a.reason)
        save(a.state, data)
    elif a.cmd in ("reset", "retire"):
        for uid in a.units:
            u = unit(data, uid)
            split(data, uid)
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
