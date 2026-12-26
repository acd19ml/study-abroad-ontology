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

from server.version import app_version

DECIDE, ANSWER = "决定下一步", "写回答"


def prompt_id(system: str, tools: list) -> str:
    return hashlib.sha256(json.dumps([system, tools], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Recorder:
    """一次运行的记录。每次写入另起连接、自己提交。"""

    def __init__(self, db_url: str, run_id: str):
        self.db_url, self.run_id = db_url, run_id

    def begin(self, message_id: str, actor: tuple, request: dict, version: str, system: str, tools: list, llm: str | None) -> None:
        pid = prompt_id(system, tools)
        with psycopg.connect(self.db_url) as c, c.transaction():
            c.execute("INSERT INTO llm_prompt (id, system, tools) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (pid, system, Jsonb(tools)))
            c.execute("INSERT INTO run (id, kind, actor, actor_id, via, request, detail, model_version, message_id, prompt_id, llm, app_version, started_at)"
                      " VALUES (%s, 'ask', %s, %s, 'page', %s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
                      (self.run_id, actor[1], actor[0], Jsonb(request), Jsonb({"status": "generating", "question": request.get("question")}), version,
                       message_id, pid, llm, app_version()))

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


def close(conn, run_id: str, ok: bool, detail: dict, ms: int, resumable: bool) -> None:
    """写运行的终态；与消息的终态在同一事务。继续过的，耗时累加。"""
    conn.execute("UPDATE run SET outcome = %s, detail = %s, duration_ms = coalesce(duration_ms, 0) + %s, resumable = %s WHERE id = %s",
                 ("ok" if ok else "error", Jsonb(detail), ms, resumable, run_id))


def interrupt(conn, reason: str) -> None:
    """进程启动时：上次没有结束的运行标为失败，停在的那一步标为中断。"""
    conn.execute("UPDATE run_step SET status = 'interrupted' WHERE status = 'running'")
    conn.execute("UPDATE run SET outcome = 'error', resumable = true, detail = detail || jsonb_build_object('status', 'failed', 'failed_step', %s::text)"
                 " WHERE kind = 'ask' AND outcome IS NULL", (reason,))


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
                                  "ret": o.get("tid"), "ms": ms, "elements": elements, "status": status, "returned": o.get("status"),
                                  "tokens": o.get("usage"), "cost": sum(x["cost"] for x in sends.get(sid, [])) if not tool else None, "sends": sends.get(sid, [])})
        if o.get("tid"):
            out[rid]["returns"][o["tid"]] = returned(o)
    return out
