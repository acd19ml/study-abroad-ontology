#!/usr/bin/env python3
"""Find code that writes a table (INSERT / UPDATE / DELETE / MERGE), and other references to it.

Used for the "all writers" part of a task-data-table shared unit. Text search only: ORM writes
that never name the table (entity save calls) are reported as references to the entity class
when --entity is given; review each hit and classify the trigger side yourself.

Usage:
  python search_writers.py --repo repo-a=/path repo-b=/path --table task_t [--column status] [--entity TaskEntity]
Output: YAML list of hits; record the repos searched as the search scope in the document.
"""
from __future__ import annotations

import argparse
import os
import re

import yaml

from common import parse_repo_args

EXTS = {".java", ".kt", ".groovy", ".xml", ".sql", ".pks", ".pkb", ".pck", ".prc", ".fnc", ".plsql", ".py", ".js", ".ts"}
SKIP_DIRS = {".git", "node_modules", "target", "build", "dist", ".idea", "out"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", nargs="+", required=True)
    ap.add_argument("--table", required=True)
    ap.add_argument("--column")
    ap.add_argument("--entity")
    ap.add_argument("--window", type=int, default=8, help="lines after a write statement searched for --column")
    a = ap.parse_args()

    t = re.escape(a.table)
    write_re = re.compile(rf"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO)\s+(\w+\.)?{t}\b", re.I)
    ref_re = re.compile(rf"\b{t}\b", re.I)
    ent_re = re.compile(rf"\b{re.escape(a.entity)}\b") if a.entity else None
    col_re = re.compile(rf"\b{re.escape(a.column)}\b", re.I) if a.column else None

    hits = []
    for name, (root, _) in parse_repo_args(a.repo).items():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() not in EXTS:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    lines = open(full, encoding="utf-8", errors="replace").read().splitlines()
                except OSError:
                    continue
                rel = os.path.relpath(full, root)
                for i, line in enumerate(lines):
                    m = write_re.search(line)
                    if m:
                        hit = {"source": name, "path": rel, "line": i + 1, "kind": m.group(1).split()[0].upper(), "text": line.strip()[:200]}
                        if col_re:
                            hit["touches_column"] = any(col_re.search(l) for l in lines[i: i + a.window])
                        hits.append(hit)
                    elif ref_re.search(line) or (ent_re and ent_re.search(line)):
                        hits.append({"source": name, "path": rel, "line": i + 1, "kind": "REFERENCE", "text": line.strip()[:200]})

    print(yaml.safe_dump({"table": a.table, "scope": list(parse_repo_args(a.repo)), "hits": hits},
                         allow_unicode=True, sort_keys=False))


if __name__ == "__main__":
    main()
