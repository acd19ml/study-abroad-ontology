"""起草归因和考题（模块设计 observe.md 3.3）：后台任务，请求一次大模型。结果只是建议，人确认后才生效；不合要求的不采用。"""
from __future__ import annotations

import json
import re
import time
import uuid

from server import schema
from server.mask import mask_of
from server.observe import cases, steps
from server.observe.evaluation import CORRECT

TASK = "draft_attribution"
OTHERS = 30  # 最多列出几条其他没处理完的提问，用来找同类
CODE = re.compile(r"[^\s，。、：；]{1,4}-[0-9a-f]{6}\b")  # 代号的样子：名称加编号前 6 位

TEXTS = {"type": "array", "items": {"type": "string"}}
SCHEMA = {"type": "object", "required": ["layer", "why", "impact", "business_fact", "same", "exam"], "properties": {
    "layer": {"enum": [x["key"] for x in cases.LAYERS], "description": "停在哪一层"},
    "why": {"type": "string", "description": "凭什么这样判断，一两句话，写明查到或没有查到什么"},
    "step": {"type": "integer", "description": "问题出在第几步，说不准的不写"},
    "impact": {"enum": [x["key"] for x in cases.IMPACTS]},
    "business_fact": {"type": "boolean", "description": "对错取决于业务事实本身（规则对不对、要求有没有变），需要业务方裁定"},
    "same": {**TEXTS, "description": "问的是同一件事、错在同一处的其他提问的编号，没有的为空"},
    "exam": {"type": "object", "required": ["question", "behavior", "conclusion", "must", "must_not", "variants"], "properties": {
        "question": {"type": "string"}, "behavior": {"enum": [x["key"] for x in cases.BEHAVIORS]},
        "conclusion": {"type": "string", "description": "正确的结论，一两句话"},
        "must": {**TEXTS, "description": "回答必须说到的要点"}, "must_not": {**TEXTS, "description": "回答不能说的，取自这次的错误"},
        "variants": {**TEXTS, "description": "同一问题的其他问法，最多 3 个"}}}}}


def _listed(items, key: str) -> str:
    return "\n".join(f"- {x['key']}（{x['name']}）：{x[key]}" for x in items)


PROMPT = f"""你分析业务助手的一次回答为什么错，并把它写成考题的草稿。你的结果由人核对后才生效。

一、归因。按下面的次序从上往下逐层排查，停在第一个成立的一层：
{_listed(cases.LAYERS, "does")}
只依据给出的步骤记录判断：工具返回中没有的，是没有查到还是本来就没有，要分清。反馈本身可能是错的。

二、影响。
{_listed(cases.IMPACTS, "means")}

三、考题。
- 问题：补全指代，单独看也能明白；写成提问人会说的话。
- 怎样回应：answer 直接回答；decline 说明答不了和原因；choose 有几个可能的对象，请提问人选择。
- 正确的结论：依据步骤记录和反馈写；都不能确定的，写目前能确定的部分，并把 business_fact 记为 true。
- 要点用短句，一条只写一件事。
- 人名、代号和能认出具体人的内容都换成虚构的，如“张同学”，不要出现“某某-1a2b3c”这样的代号。规则和公开的要求照实写。"""


class Unusable(ValueError):
    """返回不合要求。"""


def _load(conn, run_id: str) -> tuple | None:
    """没有归因、已确认、内容已到期删除的不起草。"""
    return conn.execute("SELECT r.request, r.detail, r.model_version FROM run r JOIN run_attribution a ON a.run_id = r.id"
                        " WHERE r.id = %s AND a.confirmed_at IS NULL AND a.draft IS NULL AND r.expired_at IS NULL", (run_id,)).fetchone()


def _content(conn, run_id: str, request: dict | None, detail: dict, others: dict[str, tuple[str, str]]) -> str:
    done = steps.saved(conn, [run_id])[run_id]
    lines = []
    for s in done["steps"]:
        back = done["returns"].get(s["ret"]) if s["ret"] else None
        lines.append(f"第 {s['step']} 步 {s['label']}" + (f"\n参数：{json.dumps(s['args'], ensure_ascii=False)}\n状态：{s['returned']}\n返回：{json.dumps(back, ensure_ascii=False)}" if s["tool"] else ""))
    said = [n for (n,) in conn.execute("SELECT note FROM run_evaluation WHERE run_id = %s AND criterion = %s AND NOT passed AND note IS NOT NULL ORDER BY created_at", (run_id, CORRECT))]
    asked, sent, kept = conn.execute("SELECT coalesce(m.sent_question, m.question), m.sent_answer, m.parts FROM run r LEFT JOIN conversation_message m ON m.run_id = r.id WHERE r.id = %s", (run_id,)).fetchone()
    before = [f"问：{q}\n答：{a}" for q, a in steps.history(conn, run_id)]
    parts = {"前文": "\n\n".join(before), "问题": asked or detail.get("question") or "", "当前对象": json.dumps((request or {}).get("focus") or [], ensure_ascii=False),
             "步骤记录": "\n\n".join(lines), "回答": steps.answer(sent, kept) or json.dumps(detail.get("parts") or [], ensure_ascii=False), "反馈": "\n".join(said) or "只标了答错，没有写说明",
             "其他没处理完的提问": "\n".join(f"{k}：{q}" for k, (_, q) in others.items())}
    return "\n\n".join(f"【{k}】\n{v or '没有'}" for k, v in parts.items())


def _others(conn, run_id: str) -> dict[str, tuple[str, str]]:
    rows = conn.execute(f"SELECT a.run_id::text, {cases.question('r')} FROM run_attribution a JOIN run r ON r.id = a.run_id WHERE a.run_id <> %s AND a.same_as IS NULL"
                        " AND a.fixed_at IS NULL AND a.layer IS DISTINCT FROM 'invalid' AND r.expired_at IS NULL ORDER BY a.created_at DESC LIMIT %s", (run_id, OTHERS)).fetchall()
    return {f"e{k}": (i, q) for k, (i, q) in enumerate(rows, 1)}


def _checked(draft: dict, seqs: set[int], others: dict, leaks) -> dict:
    if not isinstance(draft, dict) or schema.errors(SCHEMA, draft := schema.drop_empty(draft)):
        raise Unusable("格式不合要求")
    if draft.get("step") is not None and draft["step"] not in seqs:
        raise Unusable("没有这一步")
    if not draft["exam"]["question"].strip() or not draft["exam"]["conclusion"].strip():
        raise Unusable("考题不完整")
    if leaks(draft["exam"]):
        raise Unusable("考题中还有代号")
    return {**{k: draft.get(k) for k in SCHEMA["properties"]}, "same": [others[k][0] for k in dict.fromkeys(draft["same"]) if k in others]}


def leaking(registry, conn):
    """内容中还有登记的名称或代号。"""
    mask = mask_of(registry, conn)
    codes = [c for c in set(registry.hidden_names(conn).values()) if CODE.fullmatch(c) or "-" in c]

    def leaks(v) -> bool:
        text = json.dumps(v, ensure_ascii=False)
        return mask(v) != v or any(c in text for c in codes) or CODE.search(text) is not None
    return leaks


def handler(app):
    """任务处理函数：请求在事务外，写入在事务内。"""
    def gather(conn, params):
        run_id, llm = params["run"], app.state.llm
        row = _load(conn, run_id)
        if row is None or llm is None:
            return None
        request, detail, version = row
        others = _others(conn, run_id)
        content = mask_of(app.state.registry, conn)(_content(conn, run_id, request, detail, others))
        own, began = str(uuid.uuid4()), time.monotonic()
        steps.background(conn, own, "attribution", (None, "system"), version, {"run": run_id}, via="policy")

        def close(fault: str | None) -> None:
            steps.close(conn, own, fault is None, {"status": "failed" if fault else "completed", "failed_step": fault and f"起草：{fault}"}, int((time.monotonic() - began) * 1000), False)
        try:
            got, _ = llm.structured(TASK, [{"role": "system", "content": PROMPT}, {"role": "user", "content": content}], SCHEMA, own)
            seqs = {s for (s,) in conn.execute("SELECT seq FROM run_step WHERE run_id = %s", (run_id,))}
            draft = _checked(got, seqs, others, leaking(app.state.registry, conn))
        except Exception as ex:
            close(type(ex).__name__)
            raise
        close(None)
        return draft

    def run(conn, params, draft):
        return {"drafted": bool(draft and cases.save_draft(conn, params["run"], draft))}
    run.gather = gather  # type: ignore[attr-defined]
    return run
