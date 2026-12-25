#!/usr/bin/env python3
"""Check that whoever runs the skill tells the concepts apart before reading any code.

Usage:
  python concept_check.py                          print the questions
  python concept_check.py --answers C A B ...      grade them in order; exit code 1 when any is wrong
"""
from __future__ import annotations

import argparse
import sys

import yaml

from common import REFERENCES


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--answers", nargs="+")
    a = ap.parse_args()
    questions = yaml.safe_load((REFERENCES / "concept-check.yaml").read_text(encoding="utf-8"))
    if not a.answers:
        for n, x in enumerate(questions, 1):
            print(f"{n}. {x['q']}", *(f"   {k}. {v}" for k, v in x["options"].items()), sep="\n")
        print("\n作答：python concept_check.py --answers 第1题 第2题 …")
        return
    if len(a.answers) != len(questions):
        sys.exit(f"共 {len(questions)} 题，收到 {len(a.answers)} 个答案")
    wrong = [(n, x) for n, (x, given) in enumerate(zip(questions, a.answers), 1) if given.strip().upper() != x["answer"]]
    for n, x in wrong:
        print(f"第 {n} 题不对：{x['q']}\n   应为 {x['answer']}：{x['why']}")
    if wrong:
        sys.exit("回到 references/concepts.md 重读相关概念，再答一遍")
    print("全部正确")


if __name__ == "__main__":
    main()
