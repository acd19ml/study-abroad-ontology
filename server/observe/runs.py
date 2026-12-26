"""写入已经结束的运行记录。B 类。

业务活动和文件解析各自在一个事务中完成，结束时写一条；问 AI 分步写，见 steps.py。
"""
from __future__ import annotations

import json


def finished(conn, run_id: str, kind: str, request: dict, outcome: str, detail: dict, version: str, ms: int | None, *, activity: str | None = None,
             actor: tuple = (None, None), via: str | None = None, parent: str | None = None, initiator: str | None = None) -> None:
    """actor：(用户 ID, 角色)。ms：耗时，开始时间按它倒推；不知道时为空，按刚刚开始计。同一编号只记一次。"""
    conn.execute(
        "INSERT INTO run (id, kind, activity_id, actor, actor_id, via, request, outcome, detail, model_version, parent_run_id,"
        " duration_ms, initiated_by, started_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " clock_timestamp() - %s * interval '1 ms') ON CONFLICT (id) DO NOTHING",
        (run_id, kind, activity, actor[1], actor[0], via, _json(request), outcome, _json(detail), version, parent, ms, initiator, ms or 0))


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)
