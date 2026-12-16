#!/usr/bin/env python3
"""Progress manifest for resumable runs (_state/progress.yaml). See references/incremental.md.

Commands:
  init   --state DIR --profile PROFILE     add units from the profile (existing statuses are kept)
  next   --state DIR [--max-fail 3]        list units to process, shared units first
  start  UNIT --state DIR                  mark in progress
  done   UNIT --doc PATH --state DIR [--repos name=path ...]
                                           validate the final document, then mark done
  fail   UNIT --reason TEXT --state DIR    mark failed, count attempts
  reset  UNIT... --state DIR               mark pending again (incremental re-run)
  retire UNIT... --state DIR               mark removed from the profile
  touch  --out DIR --checked name=snapshot ... [--skip UNIT...]
                                           set run.last_checked on done, unaffected documents
  status --state DIR                       counts per status
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from common import SHARED_TYPES, all_docs, parse_repo_args, read_doc, write_doc

PENDING, RUNNING, DONE, FAILED, RETIRED = "待处理", "进行中", "完成", "失败", "已移出"


def load(state: str) -> dict:
    p = Path(state) / "progress.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {"profile_version": None, "units": {}}


def save(state: str, data: dict) -> None:
    p = Path(state)
    p.mkdir(parents=True, exist_ok=True)
    tmp = p / "progress.yaml.writing"
    tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    tmp.replace(p / "progress.yaml")


def unit(data: dict, uid: str) -> dict:
    if uid not in data["units"]:
        sys.exit(f"进度清单中没有单元：{uid}")
    return data["units"][uid]


def order_key(item):
    uid, u = item
    t = u.get("type", "job")
    return (SHARED_TYPES.index(t) if t in SHARED_TYPES else len(SHARED_TYPES), uid)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "next", "start", "done", "fail", "reset", "retire", "touch", "status"])
    ap.add_argument("units", nargs="*")
    ap.add_argument("--state")
    ap.add_argument("--profile")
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
        for path in all_docs(a.out):
            fm, body = read_doc(path)
            if fm.get("unit_id") in a.skip:
                continue
            fm.setdefault("run", {}).setdefault("last_checked", {}).update(checked)
            write_doc(path, fm, body)
            n += 1
        print(f"已更新 {n} 份文档的 last_checked")
        return

    data = load(a.state)
    if a.cmd == "init":
        prof = yaml.safe_load(Path(a.profile).read_text(encoding="utf-8"))
        data["profile_version"] = prof.get("version")
        added = 0
        for su in prof.get("shared_units") or []:
            if su["id"] not in data["units"]:
                data["units"][su["id"]] = {"type": su["type"], "status": PENDING, "fails": 0}
                added += 1
        for job in prof.get("jobs") or []:
            if job["id"] not in data["units"]:
                data["units"][job["id"]] = {"type": "job", "status": PENDING, "fails": 0}
                added += 1
        save(a.state, data)
        print(f"新增 {added} 个单元，共 {len(data['units'])} 个")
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
        u = unit(data, uid)
        u.update(status=DONE, doc=str(a.doc), run=fm.get("run"), reason="")
        save(a.state, data)
        print(f"{uid} 已完成")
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
