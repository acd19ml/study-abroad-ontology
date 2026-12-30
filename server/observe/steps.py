"""问 AI 的步骤（ask-ai-run.md 第 5 节）。B 类，写 run（kind = 'ask'）、run_step、llm_prompt。

运行在开始时写入，每一步在开始时写入、结束时补上输出和状态：中断后能看出停在哪一步，也能从那里继续。
输入和输出是大模型实际发出和收到的内容，名称为代号；取回时由调用方按查看人的权限换回。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from server.answer_text import answer_text
from server.observe import evaluation
from server.version import app_version

DECIDE, ANSWER = "决定下一步", "写回答"


def prompt_id(system: str, tools: list) -> str:
    return hashlib.sha256(json.dumps([system, tools], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Recorder:
    """一次运行的记录。每次写入另起连接、自己提交。"""

    def __init__(self, db_url: str, run_id: str):
        self.db_url, self.run_id = db_url, run_id

    def begin(self, message_id: str | None, actor: tuple, request: dict, version: str, system: str, tools: list, llm: str | None,
              compaction: str | None = None, recheck_of: str | None = None) -> None:
        """recheck_of：核对改正结果时再问一次，值为原来的运行。"""
        pid = prompt_id(system, tools)
        with psycopg.connect(self.db_url) as c, c.transaction():
            c.execute("INSERT INTO llm_prompt (id, system, tools) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (pid, system, Jsonb(tools)))
            c.execute("INSERT INTO run (id, kind, actor, actor_id, via, request, detail, model_version, message_id, prompt_id, llm, app_version, compaction_id, recheck_of, started_at)"
                      " VALUES (%s, 'ask', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
                      (self.run_id, actor[1], actor[0], "recheck" if recheck_of else "page", Jsonb(request), Jsonb({"status": "generating", "question": request.get("question")}), version,
                       message_id, pid, llm, app_version(), compaction, recheck_of))

    def compacted(self, compaction: str | None) -> None:
        """回答中途压缩了前文：改用新的压缩记录。"""
        with psycopg.connect(self.db_url) as c:
            c.execute("UPDATE run SET compaction_id = %s WHERE id = %s", (compaction, self.run_id))

    def reopen(self) -> None:
        with psycopg.connect(self.db_url) as c:
            c.execute("UPDATE run SET outcome = NULL, detail = jsonb_set(detail - 'failed_step', '{status}', '\"generating\"') WHERE id = %s", (self.run_id,))

    def start(self, seq: int, kind: str, actor: str, name: str, input: dict | None) -> str:
        """开始一步；继续时停在这一步的，用原来的那条。"""
        with psycopg.connect(self.db_url) as c:
            row = c.execute("INSERT INTO run_step (id, run_id, seq, kind, actor, name, input, status, started_at) VALUES (%s, %s, %s, %s, %s, %s, %s, 'running', clock_timestamp())"
                            " ON CONFLICT (run_id, seq) DO UPDATE SET kind = excluded.kind, actor = excluded.actor, name = excluded.name, input = excluded.input, status = 'running', output = NULL, started_at = clock_timestamp() RETURNING id::text",
                            (str(uuid.uuid4()), self.run_id, seq, kind, actor, name, Jsonb(input))).fetchone()
            assert row
            return row[0]

    def finish(self, step: str, status: str, output: dict | None, elements: list[str], ms: int, name: str | None = None) -> None:
        with psycopg.connect(self.db_url) as c:
            c.execute("UPDATE run_step SET status = %s, output = %s, elements = %s, duration_ms = %s, name = coalesce(%s, name) WHERE id = %s",
                      (status, Jsonb(output), elements, ms, name, step))


def background(conn, run_id: str, kind: str, actor: tuple, version: str, request: dict, via: str = "page") -> None:
    """不是回答问题、但也请求大模型的运行，如压缩上下文：费用要能查到。"""
    conn.execute("INSERT INTO run (id, kind, actor, actor_id, via, request, detail, model_version, app_version, started_at)"
                 " VALUES (%s, %s, %s, %s, %s, %s, '{\"status\": \"generating\"}', %s, %s, clock_timestamp())", (run_id, kind, actor[1], actor[0], via, Jsonb(request), version, app_version()))


def context_tokens(conn, run_ids: list[str]) -> dict[str, tuple[int, int]]:
    """运行 -> （首次请求的输入，最后一次的输出）：服务方返回的实际数。"""
    return {r: (a, b) for r, a, b in conn.execute("SELECT run_id::text, (array_agg(tokens_in ORDER BY at, id))[1], (array_agg(tokens_out ORDER BY at DESC, id))[1] FROM llm_call"
                                                  " WHERE run_id = ANY(%s::uuid[]) AND outcome = 'ok' AND tokens_in > 0 GROUP BY run_id", (run_ids,))}


def consumption(conn, conversation: str) -> dict:
    """一个会话的消耗（ask-ai-run.md 第 6 节）：全部运行，包括失败、重试和压缩。没有返回命中数的不计入命中率。"""
    runs = ("(SELECT r.id FROM run r JOIN conversation_message m ON m.id = r.message_id WHERE m.conversation_id = %(c)s"
            " UNION SELECT run_id FROM conversation_compaction WHERE conversation_id = %(c)s)")
    keys = ("input", "cached", "known", "output", "output_ms")
    row = conn.execute("SELECT coalesce(sum(tokens_in), 0)::int, coalesce(sum(tokens_cached), 0)::int, coalesce(sum(tokens_in) FILTER (WHERE tokens_cached IS NOT NULL), 0)::int,"
                       " coalesce(sum(tokens_out), 0)::int, coalesce(sum(duration_ms - first_ms) FILTER (WHERE first_ms IS NOT NULL), 0)::int"
                       f" FROM llm_call WHERE run_id IN {runs}", {"c": conversation}).fetchone()
    count = conn.execute(f"SELECT (SELECT count(*) FROM conversation_message WHERE conversation_id = %(c)s)::int, (SELECT count(*) FROM run_step WHERE run_id IN {runs})::int", {"c": conversation}).fetchone()
    return dict(zip((*keys, "rounds", "steps"), (*row, *count)))


def close(conn, run_id: str, ok: bool, detail: dict, ms: int, resumable: bool, used: bool = True, blank: bool = False) -> None:
    """写运行的终态和程序检查的结果；与消息的终态在同一事务。继续过的，耗时累加。used：回答用到了正常的返回；没有用到的记下答不了的原因；blank：引用的取值全是未填写，原因为没有数据。"""
    evaluation.check(conn, run_id)
    if blank and detail.get("status") == "completed":
        detail = {**detail, "unanswered": evaluation.NO_DATA}
    elif not used and detail.get("status") == "completed":
        detail = {**detail, "unanswered": evaluation.unanswered(conn, run_id)}
    conn.execute("UPDATE run SET outcome = %s, detail = %s, duration_ms = coalesce(duration_ms, 0) + %s, resumable = %s WHERE id = %s",
                 ("ok" if ok else "error", Jsonb(detail), ms, resumable, run_id))


def abandon(conn, run_id: str) -> None:
    """改为重新回答：原来的运行记为失败，步骤保留。"""
    conn.execute("UPDATE run SET outcome = 'error', detail = jsonb_set(detail, '{status}', '\"failed\"') WHERE id = %s", (run_id,))


def interrupt(conn, reason: str) -> None:
    """进程启动时：上次没有结束的运行标为失败，停在的那一步标为中断。"""
    conn.execute("UPDATE run_step SET status = 'interrupted' WHERE status = 'running'")
    conn.execute("UPDATE run SET outcome = 'error', resumable = true, detail = detail || jsonb_build_object('status', 'failed', 'failed_step', %s::text)"
                 " WHERE kind IN ('ask', 'compaction') AND outcome IS NULL", (reason,))


def answer(sent: str | None, parts: list | None) -> str | None:
    """一问的回答，按发送的形式。较早的没有保存，由回答的各部分组成。"""
    return sent if sent is not None or not parts else answer_text(parts)


def history(conn, run_id: str) -> list[tuple[str, str]]:
    """当时带上的前文：在它之前、已完成和已停止的问答，按发送的形式。"""
    rows = conn.execute("SELECT coalesce(h.sent_question, h.question), h.sent_answer, h.parts FROM conversation_message h JOIN conversation_message m"
                        " ON m.conversation_id = h.conversation_id AND h.seq < m.seq WHERE m.run_id = %s AND h.status IN ('completed', 'stopped') ORDER BY h.seq", (run_id,)).fetchall()
    return [(q, answer(sent, parts) or "") for q, sent, parts in rows]


def returned(output: dict | None) -> Any:
    """一次工具调用的返回：内容是大模型收到的文字，第一行是编号和可引用的项。"""
    if not output:
        return None
    if "return" in output:  # 转存的旧记录
        return output["return"]
    head, _, body = output.get("text", "").partition("\n")
    try:
        return json.loads(body or head)
    except ValueError:
        return None


def saved(conn, run_ids: list[str]) -> dict[str, dict]:
    """运行 ID -> {steps, returns}：页面和观测台显示用。每步的发送（含重试）取自 llm_call。"""
    out: dict[str, dict] = {r: {"steps": [], "returns": {}} for r in run_ids}
    sends: dict[str, list] = {}
    for step, *r in conn.execute("SELECT step_id::text, attempt, outcome, fault, error, wait_ms, queued_ms, tokens_in, tokens_out, tokens_cached, duration_ms, cost::float"
                                 " FROM llm_call WHERE run_id = ANY(%s::uuid[]) AND step_id IS NOT NULL ORDER BY at, attempt", (run_ids,)):
        sends.setdefault(step, []).append(dict(zip(("attempt", "outcome", "fault", "error", "wait_ms", "queued_ms", "tokens_in", "tokens_out", "tokens_cached",
                                                    "duration_ms", "cost"), r)))
    for sid, rid, seq, kind, actor, name, input, output, status, elements, ms in conn.execute(
            "SELECT id::text, run_id::text, seq, kind, actor, name, input, output, status, elements, duration_ms FROM run_step"
            " WHERE run_id = ANY(%s::uuid[]) ORDER BY run_id, seq", (run_ids,)):
        tool, o = kind == "tool", output or {}
        out[rid]["steps"].append({"step": seq, "actor": actor, "tool": name if tool else None, "label": name, "args": (input or {}).get("args") if tool else None,
                                  "ret": o.get("tid"), "ms": ms, "elements": elements, "status": status, "returned": o.get("status"), "said": None if tool else o.get("content"), "thinking": None if tool else o.get("thinking"),
                                  "asked": None if tool else [c["name"] for c in o.get("calls") or []],
                                  "tokens": o.get("usage"), "cost": sum(x["cost"] for x in sends.get(sid, [])) if not tool else None, "sends": sends.get(sid, [])})
        if o.get("tid"):
            out[rid]["returns"][o["tid"]] = returned(o)
    return out
