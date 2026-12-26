"""发给大模型的前文（ask-ai-run.md 第 2 节）。B 类。

问题和回答在一问结束时按发送的形式保存，以后原样使用：前面的内容一字不变，服务方才能命中缓存。
保存的是名称已换成代号的内容；以后新登记的名称会改变替换结果，所以不重新替换。
"""
from __future__ import annotations

import json
from typing import Any, Callable

STOPPED = "（用户已停止，回答不完整）"


def _said(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("名称") or v.get("id") or json.dumps(v, ensure_ascii=False, default=str))
    if isinstance(v, list):
        return "、".join(_said(x) for x in v)
    return "未填写" if v is None else str(v)


def question_text(question: str, focus: list | None, notes: list[str] = ()) -> str:  # type: ignore[assignment]
    """问题，后面是当前对象；notes：首次出现的对象类型说明、带上的筛选。"""
    out = [question]
    if focus:
        out.append("焦点对象（可用 [[fN]] 引用）：\n" + "\n".join(f"[[f{k}]]：{json.dumps(f, ensure_ascii=False)}" for k, f in enumerate(focus, 1)))
    return "\n\n".join([*out, *notes])


def filters_text(filters: dict) -> str:
    """这一问带上的筛选：条件和条数。结果不写，需要时由大模型用这些条件查询。"""
    return f"用户在上一个回答的“{filters['component']}”中改了筛选，按这些条件问：{json.dumps(filters['filters'], ensure_ascii=False)}（{filters['summary']}）"


def answer_text(parts: list, stopped: bool = False) -> str:
    """回答：引用换成实际的值，系统判定、比较表、组件和选项各附一段文字摘要。"""
    cards = {p["card"]: p for p in parts if p["type"] == "card"}
    out = []
    for p in parts:
        kind = p["type"]
        if kind == "text":
            text = p["markdown"]
            for r in p.get("refs", []):
                text = text.replace(f"[[{r['n']}]]", _said(r["value"]) if r["ok"] else "（无依据）")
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


def types_of(focus: list | None) -> list[str]:
    return list(dict.fromkeys(f["类型"] for f in focus or [] if f.get("类型")))


def card_text(card: dict) -> str:
    """一条系统判定：什么、对象、结果。"""
    return "，".join(_said(x) for x in (card.get("name") or card.get("metric"), card.get("object"), card.get("value")) if x is not None)


def sent(sent_question, sent_answer, question, focus, parts, status, coded: Callable[[str], str]) -> tuple[str, str]:
    """一问的发送形式：保存过的原样使用，以前没有保存的现在组成。"""
    if sent_question is not None and sent_answer is not None:
        return sent_question, sent_answer
    return coded(question_text(question, focus)), coded(answer_text(parts, status == "stopped"))


def history(conn, conversation: str, before: int, coded: Callable[[str], str], after: int = 0) -> tuple[list[tuple[str, str]], set[str]]:
    """第 after 问之后、第 before 问之前的（问题，回答），以及已附过说明的对象类型（包括已压缩的）。失败的不包括。没有保存发送形式的旧问答在这里补上。"""
    out, seen = [], set()
    for seq, mid, q, focus, parts, status, sq, sa in conn.execute(
            "SELECT seq, id, question, focus, parts, status, sent_question, sent_answer FROM conversation_message"
            " WHERE conversation_id = %s AND seq < %s AND status IN ('completed', 'stopped') ORDER BY seq", (conversation, before)).fetchall():
        if sq is None or sa is None:
            sq, sa = sent(sq, sa, q, focus, parts, status, coded)
            conn.execute("UPDATE conversation_message SET sent_question = %s, sent_answer = %s WHERE id = %s", (sq, sa, mid))
        else:
            seen |= set(types_of(focus))
        if seq > after:
            out.append((sq, sa))
    return out, seen
