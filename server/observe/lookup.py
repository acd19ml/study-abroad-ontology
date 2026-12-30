"""没有查到定义的原因（模块设计 observe.md 3.4.1）。B 类。

已知应该找到哪个定义时，原因由程序得出：按次序逐个试改法，停在第一个能找到的，原因与改法一一对应。
"""
from __future__ import annotations

from server.observe.steps import returned
from server.semantic import LIMIT, Semantic

DATA = "data"  # 要找的是业务数据，不是定义
SEARCH, READ = "search_definition", "read_definition"
CAUSES = [
    {"key": "data", "name": "查错了工具", "does": "要找的是业务数据，没有用对查数据的工具：改 search_definition 和 run_query 的说明"},
    {"key": "read", "name": "已经读到", "does": "定义已经读到，不是查找的问题：改选“AI 表述”"},
    {"key": "unread", "name": "查到了没有读", "does": "返回的结果里有，AI 没有选它：改返回中的说明，或这个定义的第一句话"},
    {"key": "unasked", "name": "没有查定义", "does": "AI 没有查就回答了：改系统提示或工具说明"},
    {"key": "now", "name": "现在能找到", "does": "当时没有找到，按现在的模型和方法能找到：用原问题再问一次"},
    {"key": "kinds", "name": "类型选错", "does": "去掉类型的限制就能找到：改“类型”参数的说明"},
    {"key": "keyword", "name": "关键词换偏了", "does": "用提问的原话能找到，AI 换的词找不到：改“关键词”参数的说明"},
    {"key": "cut", "name": "排得太后", "does": "对得上，但排在返回的条数之外：在评测集上调整排序或条数"},
    {"key": "alias", "name": "缺少这种说法", "does": "定义中没有这种说法：业务上通用的，补成别名"},
    {"key": "wording", "name": "含义没写清", "does": "定义中有相同的词，意思没有对上：改含义的第一句话"}]
NEAR = 15  # 排在这以内算排得太后；评测中返回条数的最高一档
KEYS = {x["key"]: x for x in CAUSES}


def cause(sem: Semantic, want: list[str] | str, searches: list[dict], read: set[str], question: str | None) -> str:
    """want：应该找到的编号，找到任一个即可；或 DATA。searches：当时的各次查找，found 为当时返回的编号。read：读过的编号。"""
    if want == DATA:
        return "data"
    wanted = set(want)
    if wanted & read:
        return "read"
    if any(wanted & set(s["found"]) for s in searches):
        return "unread"
    if not searches:
        return "unasked"

    def finds(keyword: str, kinds: list[str] | None = None, limit: int = LIMIT) -> bool:
        return bool(wanted & {c["id"] for c in sem.locate(keyword, kinds, limit=limit)["candidates"]})
    if any(finds(s["keyword"], s["kinds"]) for s in searches):
        return "now"
    if any(s["kinds"] and finds(s["keyword"]) for s in searches):
        return "kinds"
    if question and finds(question):
        return "keyword"
    if any(finds(s["keyword"], limit=NEAR) or any(sem.called(i, s["keyword"]) for i in wanted) for s in searches):
        return "cut"
    return "wording" if any(sem.shares(i, s["keyword"]) for i in wanted for s in searches) else "alias"


def _ids(output: dict | None) -> list[str]:
    """当时返回给大模型的编号。"""
    back = returned(output)
    data = (back.get("数据") if isinstance(back, dict) else None) or {}
    return [x["编号"] for part in ("精确匹配", "相近的结果") for x in data.get(part) or []]


def explain(conn, sem: Semantic, run_id: str, want: str) -> dict:
    """一次运行没有找到 want 的原因和当时用过的关键词。"""
    searches, read = [], set()
    for name, given, output in conn.execute("SELECT name, input->'args', output FROM run_step WHERE run_id = %s AND kind = 'tool' AND name = ANY(%s) ORDER BY seq", (run_id, [SEARCH, READ])):
        given = given or {}
        if name == READ:
            read.add(given.get("编号"))
        elif given.get("关键词"):
            searches.append({"keyword": given["关键词"], "kinds": given.get("类型") or None, "found": _ids(output)})
    question, expired = conn.execute("SELECT detail->>'question', expired_at FROM run WHERE id = %s", (run_id,)).fetchone()
    if expired:  # 记录内容已删除，查不出当时的原因
        return {"want": want, "cause": None, "keywords": []}
    return {"want": want, "cause": cause(sem, want if want == DATA else [want], searches, read, question), "keywords": list(dict.fromkeys(s["keyword"] for s in searches))}


def shown(sem: Semantic, missed: dict | None) -> dict | None:
    """加上名称和改法，供页面显示。模型中已经没有的编号照原样显示。"""
    if not missed:
        return None
    want, why = missed["want"], KEYS.get(missed["cause"]) or {"name": "记录已到期删除，查不出原因", "does": None}
    return {**missed, "name": None if want == DATA else sem.full_name(want) if want in sem.nodes else want, "said": why["name"], "does": why["does"]}
