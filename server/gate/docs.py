"""设计文档的检查：提到的接口都在代码中，相对链接有效；工单编号和进度用语只提示。B 类，不看含义。

完整的接口清单由代码生成（inventory.py）。
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

METHODS = "GET|POST|PUT|PATCH|DELETE"


def _path(p: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", p.split("?")[0]).removeprefix("/api")


def interfaces(doc: str, openapi: dict) -> list[str]:
    """文档提到而代码没有的，每条一行；路径参数的名称和查询参数不比较。"""
    section = re.search(r"^## 2\. .*?(?=^## |\Z)", doc, re.M | re.S)
    said = {f"{m} {_path(p)}" for m, p in re.findall(rf"`({METHODS}) (/[^`\s]*)`", section.group(0) if section else "")}
    real = {f"{m.upper()} {_path(p)}" for p, ops in openapi["paths"].items() for m in ops if m.upper() in METHODS.split("|")}
    return [f"代码没有：{x}" for x in sorted(said - real)]


LINK = re.compile(r"\]\(([^)\s]+)\)")
PROGRESS = re.compile(r"工单 ?\d+|\.scratch/|编码时编写|待走查|本批|第 ?\d+ ?批|尚未实现|暂未实现|还没有实现|已实现")
DETAIL = re.compile(r"`(?:GET|POST|PUT|DELETE) /|\b[a-z]+(?:_[a-z]+)+\b|\b(?:act|rule|fact|obj)\.[a-z]+\.")


def _prose(text: str) -> str:
    """去掉代码块，行数不变。"""
    return re.sub(r"```.*?```", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)


def links(files: list[Path], root: Path) -> list[str]:
    """指向不存在的文件的相对链接。"""
    out = []
    for f in files:
        for i, line in enumerate(_prose(f.read_text(encoding="utf-8")).splitlines(), 1):
            out += [f"{f.relative_to(root)}:{i}: 链接无效 {t}" for t in LINK.findall(re.sub(r"`[^`]*`", "", line))
                    if not re.match(r"[a-z]+:|#", t) and not (f.parent / unquote(t.split("#")[0])).exists()]
    return out


def hints(files: list[Path], root: Path, proposal: str = "proposal") -> list[str]:
    """设计文档中的工单编号和进度用语；技术提案中的接口、表和元素编号。"""
    out = []
    for f in files:
        for i, line in enumerate(_prose(f.read_text(encoding="utf-8")).splitlines(), 1):
            found = [m[0] for m in PROGRESS.finditer(line)] + ([m[0] for m in DETAIL.finditer(LINK.sub("", line))] if f.parent.name == proposal else [])
            out += [f"{f.relative_to(root)}:{i}: {x}" for x in dict.fromkeys(found)]
    return out
