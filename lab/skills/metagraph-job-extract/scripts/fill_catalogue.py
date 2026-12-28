#!/usr/bin/env python3
"""Write the rule table of chapter 06 from the rules in chapter 04, so the two cannot disagree.

Usage: python fill_catalogue.py <草稿目录>/jobs/<标准文档>.md
Run it after the rules are final and again after every change to them.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from contract import md_table
from standard import CATALOGUE, TaskDoc

LEAD = "规则正文在 04 章对应步骤下，这里是目录。"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    found = TaskDoc(path).catalogue_rows()
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## 06 业务规则\n.*?(?=^## |\Z)", text, re.S | re.M)
    if not m or not found:
        sys.exit("没有“## 06 业务规则”一章，或 04 章没有规则；没有规则时在 06 章写明“没有……”和查过哪里")
    path.write_text(text[:m.start()] + "\n".join(["## 06 业务规则", "", LEAD, "", *md_table(CATALOGUE, found), "", ""]) + text[m.end():], encoding="utf-8")
    print(f"06 章已按 04 章写入 {len(found)} 条规则")


if __name__ == "__main__":
    main()
