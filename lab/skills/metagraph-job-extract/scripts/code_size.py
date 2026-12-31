#!/usr/bin/env python3
"""Count the size of the methods traced for one task and print the 代码规模 table of the evidence file.

Usage:
  python code_size.py --repos repo-a=/path [repo-b=/path@commit ...] --methods repo-a:src/X.java:10-60 [repo-a:src/Y.java:5-20 ...]
List every method body read on the way from the entry to the SQL, once each. Blank lines and comments are not counted.
"""
from __future__ import annotations

import argparse
import re
import sys

from common import parse_repo_args, read_source

NOISE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*.*?\*/|<!--.*?-->', re.S)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repos", nargs="+", required=True)
    ap.add_argument("--methods", nargs="+", required=True)
    a = ap.parse_args()
    repos, lines, words = parse_repo_args(a.repos), 0, {"if": 0, "throw": 0, "catch": 0}
    for item in dict.fromkeys(a.methods):
        m = re.fullmatch(r"([^:]+):(.+):(\d+)-(\d+)", item)
        if not m or m[1] not in repos:
            sys.exit(f"{item}：写成 来源:文件:起始行-结束行，来源须在 --repos 中")
        text = read_source(repos[m[1]][0], m[2], repos[m[1]][1])
        if text is None or int(m[4]) > len(text.splitlines()):
            sys.exit(f"{item}：找不到这个文件或行号超出范围")
        body = "\n".join(text.splitlines()[int(m[3]) - 1:int(m[4])])
        body = NOISE.sub(lambda x: '""' if x[0][0] in "\"'" else "\n" * x[0].count("\n"), body)
        lines += sum(bool(l.strip()) for l in body.splitlines())
        for w in words:
            words[w] += len(re.findall(rf"(?<!<)(?<!</)\b{w}\b", body))
    print("| 指标 | 值 |\n|---|---|")
    print(f"| 扫描方法 | {len(dict.fromkeys(a.methods))} |\n| 代码行 | {lines} |\n| if / throw / catch | {' / '.join(str(n) for n in words.values())} |")


if __name__ == "__main__":
    main()
