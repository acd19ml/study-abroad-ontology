#!/usr/bin/env python3
"""Incremental extraction helpers. See references/incremental.md.

Commands:
  hash     --repo PATH [--commit C] --path FILE [--lines A-B]
           content hash for an evidence entry
  affected --out DIR --repo name=path@commit ...
           units whose code evidence or shared dependencies changed (YAML)
  standard --out DIR
           units written under an older standard, and what to convert, move, look up or redo in each (YAML)
  reuse    --doc OLD_RECORD --repo name=path@commit ...
           evidence file of a task, or a shared document: conclusion ids safe to keep, that is, their evidence is
           unchanged and no later standard changed how they are judged (references/standard-changes.yaml)

For non-Git source trees, use --repo name=path without a commit.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from common import (REFERENCES, UNPROVEN, all_records, content_hash, evidence_ids, git_changed,
                    parse_conclusions, parse_repo_args, read_doc, read_source, split_list)


class Checker:
    """Decides whether an evidence entry is unchanged at the new snapshots."""

    def __init__(self, repos: dict):
        self.repos, self._diffs = repos, {}

    def changed(self, entry: dict, old_sources: dict) -> str | None:
        src, path = entry.get("source"), str(entry.get("path"))
        if src not in self.repos:
            raise ValueError(f"未提供代码仓 {src}")
        repo, new_commit = self.repos[src]
        old_commit = old_sources.get(src)
        if old_commit and new_commit and old_commit != new_commit:
            key = (src, old_commit, new_commit)
            if key not in self._diffs:
                self._diffs[key] = git_changed(repo, old_commit, new_commit)
            diff = self._diffs[key]
            if diff is not None and path not in diff:
                return None
        text = read_source(repo, path, new_commit)
        if text is None:
            return f"{src}:{path} 已不存在"
        if content_hash(text, entry.get("lines")) != entry.get("hash"):
            return f"{src}:{path}#{entry.get('symbol') or ''} 内容变化"
        return None


def old_sources(fm: dict) -> dict:
    run = fm.get("run") or {}
    merged = dict(run.get("sources") or {})
    merged.update(run.get("last_checked") or {})
    return merged


def pending_changes(fm: dict) -> list[dict]:
    """Changes to the standard made after the version this record follows; a record without a version predates them all."""
    if fm.get("unit_type") != "job":
        return []
    versions = yaml.safe_load((REFERENCES / "standard-changes.yaml").read_text(encoding="utf-8"))
    known = [v["version"] for v in versions]
    used = (fm.get("run") or {}).get("standard_version", known[0])
    if used not in known:  # 1.x agents wrote both versions by hand and mixed them up; such a file is at least one format behind
        print(f"注意：{fm.get('unit_id')} 的标准版本“{used}”没有登记，可能与 skill 版本填混；按 1.x 格式处理，见 incremental.md", file=sys.stderr)
        used = known[-2]
    return [c for v in versions[known.index(used) + 1:] for c in v["changes"]]


def rejudged(conclusion: dict, changes: list[dict]) -> bool:
    marks = tuple(m for c in changes for m in c.get("redo", []))
    return any(x.startswith(marks) for x in (conclusion["id"], *split_list(conclusion["at"]))) if marks else False


def cmd_standard(a) -> None:
    units = {}
    for p in all_records(a.out):
        fm, body = read_doc(p)
        if changes := pending_changes(fm):
            units[fm["unit_id"]] = {
                "转换": [c["what"] for c in changes if c["kind"] == "写法"],
                "整理": [c["what"] for c in changes if c["kind"] == "换位置"],
                "补查": [c["what"] for c in changes if c["kind"] == "增加内容"],
                "重做": [c["id"] for c in parse_conclusions(body) if rejudged(c, changes)]}
    print(yaml.safe_dump(units, allow_unicode=True, sort_keys=False))


def cmd_affected(a, checker: Checker) -> None:
    affected: dict[str, list[str]] = {}
    docs = {}
    unverified = {}
    for p in all_records(a.out):
        fm, _ = read_doc(p)
        docs[fm.get("unit_id")] = fm
        for d in fm.get("evidence") or []:
            if d.get("source") not in checker.repos:
                unverified.setdefault(fm["unit_id"], set()).add(str(d.get("source")))
                continue
            why = checker.changed(d, old_sources(fm))
            if why:
                affected.setdefault(fm["unit_id"], []).append(why)

    # jobs referencing an affected shared unit
    for uid, fm in docs.items():
        for su in fm.get("shared_units") or []:
            if su in affected and uid not in affected:
                affected.setdefault(uid, []).append(f"引用的共享单元 {su} 受影响")

    print(yaml.safe_dump({"affected": [{"unit": u, "reasons": r} for u, r in sorted(affected.items())],
                          "unverified": {u: sorted(v) for u, v in unverified.items()}},
                         allow_unicode=True, sort_keys=False))


def cmd_reuse(a, checker: Checker) -> None:
    fm, body = read_doc(a.doc)
    deps, srcs = {str(e.get("id")): e for e in fm.get("evidence") or []}, old_sources(fm)
    reusable, redo = [], []
    changes = pending_changes(fm)
    for c in parse_conclusions(body):
        refs = evidence_ids(c["evidence"])
        if c["state"] in UNPROVEN or not refs or rejudged(c, changes):
            redo.append(c["id"])
            continue
        entries = [deps.get(r) for r in refs]
        if all(e is not None and e.get("source") in checker.repos and
               checker.changed(e, srcs) is None for e in entries):
            reusable.append(c["id"])
        else:
            redo.append(c["id"])
    print(yaml.safe_dump({"reusable": reusable, "redo": redo}, allow_unicode=True, sort_keys=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["hash", "standard", "affected", "reuse"])
    ap.add_argument("--repo", nargs="*", default=[])
    ap.add_argument("--commit")
    ap.add_argument("--path")
    ap.add_argument("--lines")
    ap.add_argument("--out")
    ap.add_argument("--doc")
    a = ap.parse_args()

    if a.cmd == "hash":
        text = read_source(a.repo[0], a.path, a.commit)
        if text is None:
            raise SystemExit(f"找不到 {a.path}")
        print(content_hash(text, a.lines))
        return

    if a.cmd == "standard":
        cmd_standard(a)
        return

    checker = Checker(parse_repo_args(a.repo))
    (cmd_affected if a.cmd == "affected" else cmd_reuse)(a, checker)


if __name__ == "__main__":
    main()
