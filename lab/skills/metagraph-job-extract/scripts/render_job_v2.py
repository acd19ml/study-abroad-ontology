#!/usr/bin/env python3
"""Render the Markdown document from a carrier and the evidence file of the same name, or lint an existing document.

Usage:
  python render_job_v2.py <草稿目录>/carriers/X.json [--out-dir DIR]     default DIR: <草稿目录>/Job
  python render_job_v2.py --lint X.md
The Markdown is never edited by hand: change the carrier and render again.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from common import read_doc, record_path
from standard import TaskDoc, file_name, lint, render


def document(carrier: str | Path) -> tuple[str, str]:
    """(file name, text) as it follows from the carrier and its evidence file."""
    task = TaskDoc(carrier)
    if task.errors:
        raise SystemExit("载体有误，不能生成：\n  " + "\n  ".join(task.errors))
    record = record_path(carrier)
    if not record.exists():
        raise SystemExit(f"缺少证据文件 {record}")
    fm, body = read_doc(record)
    return file_name(task.code) + ".md", render(task, fm, body, [fm.get("unit_id"), *(fm.get("merged") or {})])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("carrier", nargs="?")
    ap.add_argument("--out-dir")
    ap.add_argument("--lint")
    a = ap.parse_args()
    if a.lint:
        errors = lint(Path(a.lint).read_bytes(), Path(a.lint).name)
        print(*(errors or ["符合 V2"]), sep="\n")
        sys.exit(bool(errors))
    if not a.carrier:
        ap.error("写载体的路径，或 --lint")
    name, text = document(a.carrier)
    out = Path(a.out_dir) if a.out_dir else Path(a.carrier).resolve().parent.parent / "Job"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_bytes(text.encode("utf-8"))
    print(out / name)


if __name__ == "__main__":
    main()
