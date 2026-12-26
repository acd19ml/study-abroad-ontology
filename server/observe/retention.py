"""运行记录到期删除（数据保护设计第 5 节）。每日任务：满期的运行只留下面列出的指标，其余删除。

答错的在归因确认之前不删。留什么写成清单：以后新增的内容不在清单中，到期时默认删除。
"""
from __future__ import annotations

import os
import re
from datetime import timedelta

from psycopg.types.json import Jsonb

KIND = "expire_runs"
DAYS = 180
BATCH = 500

DETAIL = {
    "ask": ("status", "unsupported", "unbacked", "limited", "graph", "first_ms", "unanswered"),
    "activity": ("kind", "rule_id", "failed", "missing", "error", "transition", "events", "tasks", "policies_disabled", "withheld"),
    "file_parse": ("step",),
}


def days() -> int:
    return int(os.environ.get("RUN_KEEP_DAYS", DAYS))


def _pick(d: dict, keys) -> dict:
    return {k: d[k] for k in keys if k in d}


def indicators(kind: str, request: dict | None, detail: dict) -> tuple[dict, dict]:
    """一次运行到期后留下的（输入，输出）。"""
    request, out = request or {}, _pick(detail, DETAIL.get(kind, ()))
    if kind == "ask":
        if failure := detail.get("failure"):
            out["failure"] = failure
        if m := re.match(r"[^：]+(?:：\w+)?", detail.get("failed_step") or ""):
            out["failed_step"] = m[0]  # 步骤和错误类型；以前的记录后面还有错误说明
        return {"focus": [_pick(f, ("类型", "id")) for f in request.get("focus") or []]}, out
    if kind == "file_parse":
        out["tried"] = [_pick(t, ("step", "ok")) for t in detail.get("tried") or []]
        return _pick(request, ("file",)), out
    return _pick(request, ("target",)), out


def expire(conn, now) -> int:
    """删除满期的，返回条数；中断后再执行会接着做。"""
    n, before = 0, now - timedelta(days=days())
    while rows := conn.execute(
            "SELECT id, kind, request, detail FROM run r WHERE expired_at IS NULL AND started_at < %s"
            " AND NOT EXISTS (SELECT 1 FROM run_attribution WHERE run_id = r.id AND confirmed_at IS NULL) ORDER BY started_at LIMIT %s FOR UPDATE", (before, BATCH)).fetchall():
        for rid, kind, request, detail in rows:
            request, detail = indicators(kind, request, detail or {})
            conn.execute("UPDATE run SET resumable = false, request = %s, detail = %s, expired_at = %s WHERE id = %s", (Jsonb(request), Jsonb(detail), now, rid))
        conn.execute("UPDATE run_step SET input = NULL, output = jsonb_strip_nulls(jsonb_build_object('status', output->'status', 'usage', output->'usage'))"
                     " WHERE run_id = ANY(%s)", ([r[0] for r in rows],))
        conn.execute("UPDATE run_evaluation SET note = NULL WHERE source <> 'program' AND run_id = ANY(%s)", ([r[0] for r in rows],))
        conn.execute("UPDATE run_attribution SET draft = NULL, note = NULL, change = NULL WHERE run_id = ANY(%s)", ([r[0] for r in rows],))
        # 以前的错误说明可能复述请求内容，只留错误类型
        conn.execute(r"UPDATE llm_call SET error = substring(error FROM '^\w+( HTTP \d+)?') WHERE error IS NOT NULL AND run_id = ANY(%s)", ([r[0] for r in rows],))
        n += len(rows)
    return n


def handler(clock):
    def run(conn, params, gathered=None):
        return {"expired": expire(conn, clock())}
    return run
