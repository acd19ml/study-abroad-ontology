#!/usr/bin/env python3
"""Compute a stable conclusion id: <PREFIX>-<6 hex>, from normalized feature strings.

Same features -> same id in every run. Features are source identifiers (symbols, table names,
state codes), never natural-language descriptions. See references/doc-template.md.

Usage: python stable_id.py ST task_t FAILED PENDING 人工接口
"""
import argparse
import hashlib
import re


def stable_id(prefix: str, features: list[str]) -> str:
    norm = "\x1f".join(re.sub(r"\s+", " ", f.strip()).lower() for f in features)
    return f"{prefix}-{hashlib.sha1(norm.encode('utf-8')).hexdigest()[:6]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prefix")
    ap.add_argument("features", nargs="+")
    a = ap.parse_args()
    print(stable_id(a.prefix, a.features))


if __name__ == "__main__":
    main()
