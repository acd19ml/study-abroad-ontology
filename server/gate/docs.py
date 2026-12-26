"""接口文档提到的接口是否都在代码中。B 类：只比较方法和路径，不看含义。完整的清单由代码生成（inventory.py）。"""
from __future__ import annotations

import re

METHODS = "GET|POST|PUT|PATCH|DELETE"


def _path(p: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", p.split("?")[0]).removeprefix("/api")


def interfaces(doc: str, openapi: dict) -> list[str]:
    """文档提到而代码没有的，每条一行；路径参数的名称和查询参数不比较。"""
    section = re.search(r"^## 2\. .*?(?=^## |\Z)", doc, re.M | re.S)
    said = {f"{m} {_path(p)}" for m, p in re.findall(rf"`({METHODS}) (/[^`\s]*)`", section.group(0) if section else "")}
    real = {f"{m.upper()} {_path(p)}" for p, ops in openapi["paths"].items() for m in ops if m.upper() in METHODS.split("|")}
    return [f"代码没有：{x}" for x in sorted(said - real)]
