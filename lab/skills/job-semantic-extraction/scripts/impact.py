#!/usr/bin/env python3
"""Incremental extraction helpers. See references/incremental.md.

Commands:
  hash     --repo PATH [--commit C] --path FILE [--lines A-B]
           content hash for a depends_on entry
  affected --out DIR --repo name=path@commit ... [--external FILE] [--profile NEW --old-profile OLD]
           [--skill-version V]
           units whose evidence, profile entry, shared units or processing version changed (YAML)
  reuse    --doc OLD_DOC --repo name=path@commit ... [--external FILE] [--skill-version V]
           conclusion ids in OLD_DOC whose evidence is unchanged (safe to keep verbatim);
           nothing is reusable when --skill-version differs from the document's

--external YAML: {<来源名>: {<路径或对象名>: <新的更新时间或内容哈希>}} for sources outside git.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from common import (all_docs, content_hash, evidence_refs, git_changed, match_dependency,
                    parse_conclusions, parse_repo_args, read_doc, read_source)


class Checker:
    """Decides whether a depends_on entry is unchanged at the new snapshots."""

    def __init__(self, repos: dict, external: dict):
        self.repos, self.external, self._diffs = repos, external, {}

    def changed(self, entry: dict, old_sources: dict) -> str | None:
        src, path = entry.get("source"), str(entry.get("path"))
        if src in self.external:
            new = (self.external[src] or {}).get(path)
            if new is None:
                return None
            return None if str(new) == str(entry.get("hash")) else f"{src}:{path} 更新时间或哈希变化"
        if src not in self.repos:
            return None  # source not supplied this run: treat as unchanged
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
    for p in all_docs(a.out):
        fm, _ = read_doc(p)
        docs[fm.get("unit_id")] = fm
        for d in fm.get("depends_on") or []:
            why = checker.changed(d, old_sources(fm))
            if why:
                affected.setdefault(fm["unit_id"], []).append(why)
        if a.skill_version and (fm.get("run") or {}).get("skill_version") != a.skill_version:
            affected.setdefault(fm["unit_id"], []).append("skill 版本变化")

    new_units, retired = [], []
    if a.profile and a.old_profile:
        new = yaml.safe_load(Path(a.profile).read_text(encoding="utf-8"))
        old = yaml.safe_load(Path(a.old_profile).read_text(encoding="utf-8"))
        for key in ("jobs", "shared_units"):
            nmap = {x["id"]: x for x in new.get(key) or []}
            omap = {x["id"]: x for x in old.get(key) or []}
            new_units += [i for i in nmap if i not in omap]
            retired += [i for i in omap if i not in nmap]
            for i in nmap.keys() & omap.keys():
                if nmap[i] != omap[i]:
                    affected.setdefault(i, []).append("画像条目变化")

    # jobs referencing an affected shared unit
    for uid, fm in docs.items():
        for su in fm.get("shared_units") or []:
            if su in affected and uid not in affected:
                affected.setdefault(uid, []).append(f"引用的共享单元 {su} 受影响")

    print(yaml.safe_dump({"affected": [{"unit": u, "reasons": r} for u, r in sorted(affected.items())],
                          "new": sorted(new_units), "retired": sorted(retired)},
                         allow_unicode=True, sort_keys=False))


def cmd_reuse(a, checker: Checker) -> None:
    fm, body = read_doc(a.doc)
    deps, srcs = fm.get("depends_on") or [], old_sources(fm)
    reusable, redo = [], []
    if a.skill_version and (fm.get("run") or {}).get("skill_version") != a.skill_version:
        # processing version changed: nothing is reused (references/incremental.md)
        print(yaml.safe_dump({"reusable": [], "redo": [c["id"] for c in parse_conclusions(body)],
                              "note": "skill 版本变化，不复用"}, allow_unicode=True, sort_keys=False))
        return
    for c in parse_conclusions(body):
        refs = evidence_refs(c["evidence"])
        if c["confidence"] == "待采集" or not refs:
            redo.append(c["id"])
            continue
        entries = [match_dependency(r, deps) for r in refs]
        if all(e is not None and checker.changed(e, srcs) is None for e in entries):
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
    ap.add_argument("--external")
    ap.add_argument("--profile")
    ap.add_argument("--old-profile")
    ap.add_argument("--skill-version")
    ap.add_argument("--doc")
    a = ap.parse_args()

    if a.cmd == "hash":
        text = read_source(a.repo[0], a.path, a.commit)
        if text is None:
            raise SystemExit(f"找不到 {a.path}")
        print(content_hash(text, a.lines))
        return

    external = yaml.safe_load(Path(a.external).read_text(encoding="utf-8")) if a.external else {}
    checker = Checker(parse_repo_args(a.repo), external or {})
    (cmd_affected if a.cmd == "affected" else cmd_reuse)(a, checker)


if __name__ == "__main__":
    main()
