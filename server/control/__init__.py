"""控制层（模块设计 control.md）。B 类：按投影中业务活动的执行等级处理 AI 产出的写入，代码中不出现元素 ID 和业务名称。

发布 1 只有执行前确认经本模块：AI 产出存为草稿，人在页面上逐条执行对应业务活动自己的接口（Q-142、Q-238），
本模块记下每条怎么了结（确认时的最终值与回执，或丢弃）。每条都了结后草稿状态为 confirmed，整份丢弃为 discarded。
"""
from __future__ import annotations

import json

from server import keep

PRE_CONFIRM, MANUAL = "执行前确认", "仅人工"


class ManualOnly(Exception):
    """执行等级为“仅人工”的业务活动不接受 AI 提交（程序错误）。"""


class AlreadyHandled(Exception):
    """草稿或条目已处理过。"""


class NotFound(Exception):
    pass


def submit(p, conn, activity_id: str, target, content: dict, run_id) -> str:
    """content：items 为条目列表，其余键（如待追问）原样保存。返回草稿 ID。"""
    level = p.activity(activity_id).raw.get("execution_level")
    if level == MANUAL:
        raise ManualOnly(activity_id)
    if level != PRE_CONFIRM:
        raise NotImplementedError(f"发布 1 只有执行前确认经控制层，{activity_id} 为 {level}")
    body = {**content, "items": [{**i, "status": "pending"} for i in content.get("items", [])]}
    table = p.object(target[0]).table if target else None
    return str(conn.execute("INSERT INTO control_draft (activity_id, object_table, object_pk, content, run_id)"
                            " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                            (activity_id, table, target and str(target[1]), json.dumps(body, ensure_ascii=False, default=str),
                             run_id)).fetchone()[0])


def _row(conn, draft_id, lock=False):
    row = conn.execute("SELECT id, activity_id, object_table, object_pk, content, status, confirmed_by, confirmed_at, run_id, created_at"
                       " FROM control_draft WHERE id = %s" + (" FOR UPDATE" if lock else ""), (str(draft_id),)).fetchone()
    if row is None:
        raise NotFound(draft_id)
    return row


def get(p, conn, draft_id, lock=False) -> dict:
    r = _row(conn, draft_id, lock)
    return {"id": str(r[0]), "activity_id": r[1], "target": _target(p, r[2], r[3]), "content": r[4], "status": r[5],
            "confirmed_by": str(r[6]) if r[6] else None, "confirmed_at": r[7].isoformat() if r[7] else None,
            "run_id": str(r[8]) if r[8] else None, "created_at": r[9].isoformat()}


def record_of(conn, draft_id) -> tuple[str | None, str | None]:
    """草稿所属的记录：(表, 主键)。"""
    r = _row(conn, draft_id)
    return r[2], r[3]


def _target(p, table, pk):
    if table is None:
        return None
    return [next(n for n in p.objects() if p.object(n).table == table), pk]


def _save(conn, draft_id, content, actor):
    items = content["items"]
    done = all(i["status"] != "pending" for i in items)
    status = ("discarded" if all(i["status"] == "discarded" for i in items) and items else "confirmed") if done else "pending"
    conn.execute("UPDATE control_draft SET content = %s, status = %s, confirmed_by = CASE WHEN %s <> 'pending' THEN %s::uuid END,"
                 " confirmed_at = CASE WHEN %s <> 'pending' THEN now() END WHERE id = %s",
                 (json.dumps(content, ensure_ascii=False, default=str), status, status, actor, status, str(draft_id)))


def settle(conn, draft_id, index: int, outcome: str, actor, final, receipt) -> None:
    """记一条怎么了结：outcome 为 confirmed（final 为确认时的值，receipt 为业务活动入口的回执）或 discarded。"""
    with conn.transaction():
        r = _row(conn, draft_id, lock=True)
        content = r[4]
        if r[5] != "pending" or content["items"][index]["status"] != "pending":
            raise AlreadyHandled(f"{draft_id}#{index}")
        content["items"][index] |= {"status": outcome} | ({"final": final, "receipt": receipt} if outcome == "confirmed" else {})
        _save(conn, draft_id, content, actor)


def discard(conn, draft_id, actor, item: int | None = None) -> None:
    """丢弃一条（item），或整份（item 为空：剩下未了结的都丢弃，草稿状态为 discarded）。"""
    if item is not None:
        return settle(conn, draft_id, item, "discarded", actor, None, None)
    with conn.transaction():
        r = _row(conn, draft_id, lock=True)
        if r[5] != "pending":
            raise AlreadyHandled(str(draft_id))
        content = r[4]
        for i in content["items"]:
            if i["status"] == "pending":
                i["status"] = "discarded"
        conn.execute("UPDATE control_draft SET content = %s, status = 'discarded', confirmed_by = %s, confirmed_at = now() WHERE id = %s",
                     (json.dumps(content, ensure_ascii=False, default=str), actor, str(draft_id)))


def pending(conn, activity_id: str) -> list[dict]:
    """状态为 pending 的草稿（工作台事项：草稿不过期，一直列着，student_profile 第 6 节）。"""
    return [{"id": str(r[0]), "object_table": r[1], "object_pk": r[2], "created_at": r[3].isoformat()} for r in conn.execute(
        "SELECT id, object_table, object_pk, created_at FROM control_draft WHERE activity_id = %s AND status = 'pending'"
        " ORDER BY created_at", (activity_id,))]


EXPIRE = "expire_drafts"
EMPTY = json.dumps({"items": []})


def expirer(clock):
    """每日任务：处理完满保存期的草稿，删除内容，保留活动、对象、状态、确认人和时间（数据保护设计第 5 节）。"""
    def run(conn, params, gathered=None):
        now = clock()
        return {"expired": conn.execute("UPDATE control_draft SET content = %s, expired_at = %s WHERE expired_at IS NULL AND status <> 'pending'"
                                        " AND confirmed_at < %s", (EMPTY, now, keep.before(now))).rowcount}
    return run


def forgetter(clock):
    """删除归属对象时：它的草稿不论处理完没有，内容都删除，没有处理完的不再列出。"""
    def forget(conn, owned):
        for table, pks in owned.items():
            conn.execute("UPDATE control_draft SET content = %s, expired_at = %s, status = CASE status WHEN 'pending' THEN 'discarded' ELSE status END"
                         " WHERE expired_at IS NULL AND object_table = %s AND object_pk = ANY(%s)", (EMPTY, clock(), table, [str(x) for x in pks]))
    return forget
