"""实现设计第 2 节的接口清单与 OpenAPI 是否一致（工单 18）。B 类：只比较方法和路径，不看含义。"""
from __future__ import annotations

import re

METHODS = "GET|POST|PUT|PATCH|DELETE"


def _path(p: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", p.split("?")[0]).removeprefix("/api")


def interfaces(doc: str, openapi: dict) -> list[str]:
    """两边的差异，每条一行；路径参数的名称和查询参数不比较。"""
    section = re.search(r"^## 2\. .*?(?=^## |\Z)", doc, re.M | re.S)
    said = {f"{m} {_path(p)}" for m, p in re.findall(rf"`({METHODS}) (/[^`\s]*)`", section.group(0) if section else "")}
    real = {f"{m.upper()} {_path(p)}" for p, ops in openapi["paths"].items() for m in ops if m.upper() in METHODS.split("|")}
    return [f"文档没有：{x}" for x in sorted(real - said)] + [f"代码没有：{x}" for x in sorted(said - real)]
