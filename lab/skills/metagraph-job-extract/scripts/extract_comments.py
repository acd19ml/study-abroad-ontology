#!/usr/bin/env python3
"""Print the comment attached to a symbol: Javadoc / line comments above a Java class or method,
or the comments above and at the head of a PL/SQL procedure, function or package.

Description-type content is based on these comments first (hard rule 11); behaviour comes from code.

Usage:
  python extract_comments.py --repo /path/repo-a --path src/.../RetryJob.java --symbol RetryJob#execute
  python extract_comments.py --repo /path/plsql --path pkg/pkg_x.pkb --symbol PKG_X.REFRESH_P
Output: YAML {symbol, decl_line, comment_lines, comment}; comment is empty when none is found.
"""
from __future__ import annotations

import argparse
import re

import yaml

from common import read_source


def find_decl(lines: list[str], name: str) -> int | None:
    n = re.escape(name)
    patterns = [
        rf"\b(class|interface|enum|record)\s+{n}\b",
        rf"^\s*(public|protected|private|static|final|synchronized|abstract|default|\s)*[\w<>\[\],\s]+\s+{n}\s*\(",
        rf"\b(PROCEDURE|FUNCTION|PACKAGE\s+BODY|PACKAGE)\s+(\w+\.)?{n}\b",
    ]
    for p in patterns:
        rx = re.compile(p, re.I)
        for i, line in enumerate(lines):
            if rx.search(line) and not line.strip().startswith(("//", "*", "--")):
                return i
    return None


def comment_above(lines: list[str], decl: int) -> tuple[list[int], list[str]]:
    i, out = decl - 1, []
    while i >= 0 and lines[i].strip().startswith("@"):  # annotations
        i -= 1
    if i >= 0 and lines[i].strip().endswith("*/"):
        while i >= 0:
            out.insert(0, (i, lines[i]))
            if "/*" in lines[i]:
                break
            i -= 1
    else:
        while i >= 0 and lines[i].strip().startswith(("//", "--")):
            out.insert(0, (i, lines[i]))
            i -= 1
    return [n + 1 for n, _ in out], [t for _, t in out]


def comment_after(lines: list[str], decl: int, limit: int = 15) -> tuple[list[int], list[str]]:
    """PL/SQL header comments placed right after IS / AS."""
    out, in_block = [], False
    for i in range(decl + 1, min(len(lines), decl + 1 + limit)):
        s = lines[i].strip()
        if in_block or s.startswith("/*"):
            out.append((i, lines[i]))
            in_block = "*/" not in s
        elif s.startswith("--"):
            out.append((i, lines[i]))
        elif s and out:
            break
    return [n + 1 for n, _ in out], [t for _, t in out]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--path", required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--commit")
    a = ap.parse_args()

    text = read_source(a.repo, a.path, a.commit)
    if text is None:
        raise SystemExit(f"找不到 {a.path}")
    lines = text.splitlines()
    name = re.split(r"[#.]", a.symbol)[-1]
    decl = find_decl(lines, name)
    result = {"symbol": a.symbol, "decl_line": None, "comment_lines": [], "comment": ""}
    if decl is not None:
        nums, texts = comment_above(lines, decl)
        if re.search(r"\b(PROCEDURE|FUNCTION|PACKAGE)\b", lines[decl], re.I):
            n2, t2 = comment_after(lines, decl)
            nums, texts = nums + n2, texts + t2
        result.update(decl_line=decl + 1, comment_lines=nums, comment="\n".join(t.strip() for t in texts))
    print(yaml.safe_dump(result, allow_unicode=True, sort_keys=False))


if __name__ == "__main__":
    main()
