#!/usr/bin/env python3
"""Progress manifest for resumable runs (_state/progress.yaml). See references/incremental.md.

Commands:
  init   --state DIR --handoff FILE [--only-purpose 业务 ...] [--repos name=path ...]
                                           pin a published handoff; unchanged units keep their status
  next   --state DIR [--max-fail 3]        list units to process, shared units first, then by purpose
  start  UNIT --state DIR                  mark in progress
  done   UNIT --doc PATH --state DIR [--repos name=path ...]
                                           validate the final document, then mark done
  fail   UNIT --reason TEXT --state DIR    mark failed, count attempts
  reset  UNIT... --state DIR               mark pending again (incremental re-run)
  retire UNIT... --state DIR               mark removed
  touch  --out DIR --checked name=snapshot ... [--skip UNIT...]
                                           record checked snapshots for done units in the progress manifest
  add-shared UNIT --type table --state DIR add a shared unit recognised while mining
  feedback --out DIR --kind 漏检 --at 位置 --text 说明 [--task T-001]
                                           append to feedback.yaml; the inventory itself is never edited here
  status --state DIR                       counts per status
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from common import read_doc
from contract import (FEEDBACK_KINDS, PURPOSES, SHARED_TYPES, digest, load_handoff, parse_repo_args, snapshot,
                      write_yaml)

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


KEY_FIELDS = ("app", "repo", "entry", "dispatch", "target", "route", "plans", "timing")


def sync(data: dict, state: str, handoff_file: str, only: list[str], repos: dict) -> str:
    """Pin a published handoff and sync units with it. Later releases do not affect this run until init is run again."""
    new = load_handoff(handoff_file)
    for s in new["sources"]:
        if s["id"] in repos and snapshot(repos[s["id"]][0]) != s["snapshot"]:
            sys.exit(f"{s['id']} 的本地代码与交接快照 {s['snapshot']} 不一致")
    pinned = Path(state) / "handoff.yaml"
    old = {t["id"]: t for t in (load_handoff(pinned)["tasks"] if pinned.exists() else [])}
    units, added, changed = data["units"], 0, []
    wanted = {s["id"]: {"type": s["type"]} for s in new["shared_units"]}
    wanted |= {t["id"]: {"type": "job", "purpose": t["purpose"]} for t in new["tasks"]}
    for uid, info in wanted.items():
        if uid not in units:
            units[uid] = {"status": PENDING, "fails": 0}
            added += 1
        u = units[uid]
        u.update(info, origin="handoff")
        if u["status"] == RETIRED:
            u["status"] = PENDING
        if info["type"] != "job":
            continue
        task = next(t for t in new["tasks"] if t["id"] == uid)
        if uid in old and any(old[uid].get(k) != task.get(k) for k in KEY_FIELDS):
            changed.append(uid)
            u.update(status=PENDING, fails=0)
        if only and info["purpose"] not in only:
            if u["status"] in (PENDING, FAILED):
                u["status"] = FILTERED
        elif u["status"] == FILTERED:
            u["status"] = PENDING
    gone = [uid for uid, u in units.items() if uid not in wanted and u.get("origin") == "handoff" and u["status"] != RETIRED]
    for uid in gone:
        units[uid]["status"] = RETIRED
    data["inventory_fingerprint"], data["discovery_status"] = new["fingerprint"], new["status"]
    write_yaml(pinned, new)
    return (f"交接 {new['fingerprint']}（{new['status']}）：新增 {added} 个单元，移出 {len(gone)} 个，"
            f"清单内容有变需重做 {len(changed)} 个 {changed or ''}，共 {len(units)} 个")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "next", "start", "done", "fail", "reset", "retire", "touch", "add-shared", "feedback", "status"])
    ap.add_argument("units", nargs="*")
    ap.add_argument("--state")
    ap.add_argument("--only-purpose", nargs="*", default=[], choices=PURPOSES)
    ap.add_argument("--handoff")
    ap.add_argument("--type", choices=SHARED_TYPES)
    ap.add_argument("--kind", choices=FEEDBACK_KINDS)
    ap.add_argument("--at", default="")
    ap.add_argument("--text")
    ap.add_argument("--task")
    ap.add_argument("--doc")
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
        if not a.handoff:
            ap.error("init 需要 --handoff")
        msg = sync(data, a.state, a.handoff, a.only_purpose, parse_repo_args(a.repos))
        save(a.state, data)
        print(msg)
    elif a.cmd == "add-shared":
        if not a.type:
            ap.error("add-shared 需要 --type")
        for uid in a.units:
            data["units"].setdefault(uid, {"type": a.type, "status": PENDING, "fails": 0, "origin": "mining"})
        save(a.state, data)
    elif a.cmd == "next":
        for uid, u in sorted(data["units"].items(), key=order_key):
            s = u["status"]
            if s in (PENDING, RUNNING) or (s == FAILED and u.get("fails", 0) < a.max_fail):
                print(f"{uid}\t{u.get('type')}\t{s}")
    elif a.cmd == "start":
        for uid in a.units:
            unit(data, uid)["status"] = RUNNING
        save(a.state, data)
    elif a.cmd == "done":
        from validate_doc import validate
        uid = a.units[0]
        report = validate(a.doc, parse_repo_args(a.repos))
        if report["errors"]:
            print("校验未通过，未标记完成：", *report["errors"], sep="\n  ")
            sys.exit(1)
        fm, _ = read_doc(a.doc)
        if fm.get("unit_id") != uid:
            sys.exit(f"文档的 unit_id 是 {fm.get('unit_id')}，不是 {uid}")
        if (fm.get("run") or {}).get("inventory_fingerprint") != data.get("inventory_fingerprint"):
            sys.exit("文档的清单指纹与本轮固定的交接文件不一致")
        handoff = load_handoff(Path(a.state) / "handoff.yaml")
        for s in handoff["sources"]:
            used = ((fm.get("run") or {}).get("sources") or {}).get(s["id"])
            if used not in (None, s["snapshot"]):
                sys.exit(f"文档使用的 {s['id']} 快照与交接文件不一致")
        for t in handoff["tasks"]:
            if t["id"] == uid and t["entry"] != fm.get("entry"):
                sys.exit(f"文档入口与清单不一致，应为 {t['entry']}；清单有误时用 feedback 反馈")
            if t["id"] == uid and t["timing"] != fm.get("timing"):
                sys.exit(f"文档的定时依据与清单不一致，应为 {t['timing']}")
        u = unit(data, uid)
        u.pop("last_checked", None)
        u.update(status=PARTIAL if str(fm.get("status", "")).startswith("部分完成") else DONE, doc=str(a.doc), run=fm.get("run"), reason="")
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
