#!/usr/bin/env python3
"""Incremental extraction helpers. See references/incremental.md.

Commands:
  hash     --repo PATH [--commit C] --path FILE [--lines A-B]
           content hash for an evidence entry
  affected --out DIR --repo name=path@commit ...
           units whose code evidence or shared dependencies changed (YAML)
  reuse    --doc OLD_RECORD --repo name=path@commit ... [--skill-version V]
           evidence file of a task, or a shared document: conclusion ids whose evidence is unchanged (safe to keep verbatim);
           nothing is reusable when --skill-version differs from the document's

For non-Git source trees, use --repo name=path without a commit.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from common import (UNPROVEN, all_records, content_hash, evidence_ids, git_changed,
                    parse_conclusions, parse_repo_args, read_doc, read_source)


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
    if a.skill_version and (fm.get("run") or {}).get("skill_version") != a.skill_version:
        # During explicit re-extraction, avoid mixing interpretations from different versions.
        print(yaml.safe_dump({"reusable": [], "redo": [c["id"] for c in parse_conclusions(body)],
                              "note": "skill 版本变化，不复用"}, allow_unicode=True, sort_keys=False))
        return
    for c in parse_conclusions(body):
        refs = evidence_ids(c["evidence"])
        if c["state"] in UNPROVEN or not refs:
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
    ap.add_argument("cmd", choices=["hash", "affected", "reuse"])
    ap.add_argument("--repo", nargs="*", default=[])
    ap.add_argument("--commit")
    ap.add_argument("--path")
    ap.add_argument("--lines")
    ap.add_argument("--out")
    ap.add_argument("--skill-version")
    ap.add_argument("--doc")
    a = ap.parse_args()

    if a.cmd == "hash":
        text = read_source(a.repo[0], a.path, a.commit)
        if text is None:
            raise SystemExit(f"找不到 {a.path}")
        print(content_hash(text, a.lines))
        return

    checker = Checker(parse_repo_args(a.repo))
    (cmd_affected if a.cmd == "affected" else cmd_reuse)(a, checker)


if __name__ == "__main__":
    main()
