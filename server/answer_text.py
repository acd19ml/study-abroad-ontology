"""回答各部分的文字形式：发给大模型的前文和观测台的整段对话共用。A 类。"""
from __future__ import annotations

import json
import re
from typing import Any

UNFILLED = "未填写"
STOPPED = "（用户已停止，回答不完整）"


def _said(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("名称") or v.get("id") or json.dumps(v, ensure_ascii=False, default=str))
    if isinstance(v, list):
        return "、".join(_said(x) for x in v)
    return UNFILLED if v is None else str(v)


def _cited(r: dict, before: str) -> str:
    """引用换成的文字。“是”“否”单独读不出说的是什么：补上项名，前面已经写了的不重复。页面同一写法见 web/src/ask/Answer.tsx。"""
    v = _said(r["value"])
    if v not in ("是", "否"):
        return v
    name, said = r["ref"].rpartition(".")[2], before.rstrip()
    if not re.search("[\u4e00-\u9fff]", name) or said.endswith(("：", ":", "（", "(")):
        return v
    return f"：{v}" if said.endswith(name) else f"{name}：{v}"


def answer_text(parts: list, stopped: bool = False) -> str:
    """回答：引用换成实际的值，系统判定、比较表、组件和选项各附一段文字摘要。"""
    cards = {p["card"]: p for p in parts if p["type"] == "card"}
    out = []
    for p in parts:
        kind = p["type"]
        if kind == "text":
            text = p["markdown"]
            for r in p.get("refs", []):
                mark = f"[[{r['n']}]]"
                text = text.replace(mark, _cited(r, text.partition(mark)[0]) if r["ok"] else "（无依据）")
            out.append(text)
        elif kind == "card":
            out.append(f"（系统判定：{card_text(p)}）")
        elif kind == "table":
            rows = [cards[r["card"]] for r in p.get("rows", []) if r.get("card") in cards]
            out.append("（比较表：" + "；".join(f"{_said(c.get('object'))}，{_said(c.get('value'))}" for c in rows) + "）")
        elif kind == "component":
            args = {k: v for k, v in (p.get("args") or {}).items() if v not in (None, [], "")}
            out.append(f"（已显示{p.get('name') or '组件'}" + (f"，条件 {json.dumps(args, ensure_ascii=False, default=str)}" if args else "") + "）")
        elif kind == "choices":
            out.append(f"（请用户选择：{_said(p.get('instances', []))}）")
    return "\n\n".join([*out, *([STOPPED] if stopped else [])]) or "（没有回答）"


def card_text(card: dict) -> str:
    """一条系统判定：什么、对象、结果。"""
    return "，".join(_said(x) for x in (card.get("name") or card.get("metric"), card.get("object"), card.get("value")) if x is not None)
