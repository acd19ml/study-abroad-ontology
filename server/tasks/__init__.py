"""任务（模块设计 tasks.md、ADR 0005）。B 类。

登记在调用方的事务内；同一幂等键已存在时返回已有任务。
"""
from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg

from server import keep, notify

log = logging.getLogger(__name__)


def enqueue(conn, kind: str, params: dict, idempotency_key: str, after=(), obj: tuple[str, object] | None = None,
            initiator: tuple[str, str | None] | None = None) -> str:
    """initiator：用户发起的任务给（用户 ID, 所用的权限），执行时按他检查；策略和定时登记的不给。"""
    row = conn.execute(
        "INSERT INTO task (kind, params, idempotency_key, after_tasks, object_table, object_pk, initiated_by, permission)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
        (kind, json.dumps(params, ensure_ascii=False, default=str), idempotency_key, list(after),
         obj and obj[0], obj and str(obj[1]), *(initiator or (None, None)))).fetchone()
    if row is None:
        row = conn.execute("SELECT id FROM task WHERE idempotency_key = %s", (idempotency_key,)).fetchone()
    return str(row[0])


INITIATOR = "initiator"  # 执行时放进参数，供业务活动入口取发起人
LEASE = timedelta(minutes=5)
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5))  # 第 1、2 次重试前的等待；之后为“失败待处理”


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    params: dict
    attempts: int
    initiator: str | None = None  # 发起的用户
    permission: str | None = None
    obj: tuple | None = None  # 所属的（表, 主键）


class Blocked(Exception):
    """被业务规则拦截（入口的前置条件或约束不满足）：任务不重试，记 blocked_by。"""
    rule_id = None

    @property
    def blocked_by(self):
        return self.rule_id


class Revoked(Blocked):
    """发起人已没有权限，或看不到目标对象：任务停止，记缺少的权限。"""

    def __init__(self, permission: str | None):
        super().__init__(f"缺少权限 {permission}")
        self.rule_id = permission


class NeedsInput(Exception):
    """要人输入才能继续（如解析兜底的最后一步）：任务进入“等待输入”，result 记已做的情况；输入经 provide_input 续办。"""
    def __init__(self, result: dict | None = None):
        super().__init__("等待输入")
        self.result = result or {}


class Explained(Exception):
    """说明写给人看、不含业务数据的失败（如页面打不开）：任务的错误照录说明；其他异常只记类型，详情在运行记录里。"""


class NotWaiting(Exception):
    """任务不在“等待输入”状态。"""


def provide_input(conn, task_id: str, text: str, resumers: dict) -> dict:
    """收到人的输入：按任务类别的续办函数 resumer(conn, params, text, waiting) 完成任务，与之同一事务；
    waiting 为进入等待时记下的情况（NeedsInput.result）。"""
    with conn.transaction():
        row = conn.execute("SELECT kind, params, result FROM task WHERE id = %s AND status = 'waiting_input' FOR UPDATE",
                           (task_id,)).fetchone()
        if row is None:
            raise NotWaiting(task_id)
        result = resumers[row[0]](conn, row[1], text, row[2] or {})
        conn.execute("UPDATE task SET status = 'done', result = %s, updated_at = now() WHERE id = %s",
                     (json.dumps(result, ensure_ascii=False, default=str), task_id))
    return result


class LeaseLost(Exception):
    """租约过期后任务已由别的执行者领走。"""


@contextmanager
def keep_lease(db_url: str, t: Task, clock, every: float = 60):
    """执行期间定时续约，自己用一个连接；任务已不归本执行者的不续。"""
    stop = threading.Event()

    def beat():
        while not stop.wait(every):
            try:
                with psycopg.connect(db_url, autocommit=True) as c:
                    c.execute("UPDATE task SET lease_until = %s WHERE id = %s AND status = 'running' AND attempts = %s",
                              (clock() + LEASE, t.id, t.attempts))
            except psycopg.Error:
                log.warning("任务 %s 续约失败，下次再试", t.id)
    th = threading.Thread(target=beat, daemon=True)
    th.start()
    try:
        yield
    finally:
        stop.set()
        th.join()


def claim(conn, now: datetime, lease: timedelta = LEASE, batch_limit: int | None = None) -> Task | None:
    """领取一个可执行的任务：待执行且已到点、依赖都已完成；或执行中而租约已过期（执行者卡住或重启）。
    成批拆分出的子任务（params 带 split）排在单个任务之后，几批之间轮流；batch_limit：它们同时执行的上限，其余名额留给单个任务。
    次数用完仍没有结论的（每次都让执行者中断）记为失败，不再领取。"""
    with conn.transaction():
        conn.execute("UPDATE task SET status = 'failed', error = '执行中断', lease_until = NULL, updated_at = now()"
                     " WHERE status = 'running' AND lease_until < %s AND attempts > %s", (now, len(BACKOFF)))
        row = conn.execute(
            """UPDATE task SET status = 'running', lease_until = %(lease)s, attempts = attempts + 1, updated_at = now()
               WHERE id = (
                 SELECT t.id FROM task t
                 WHERE ((t.status = 'pending' AND t.run_after <= %(now)s) OR (t.status = 'running' AND t.lease_until < %(now)s))
                   AND NOT EXISTS (SELECT 1 FROM task d WHERE d.id = ANY (t.after_tasks) AND d.status <> 'done')
                   AND (%(limit)s::int IS NULL OR NOT t.params ? 'split' OR %(limit)s::int >
                        (SELECT count(*) FROM task r WHERE r.status = 'running' AND r.lease_until >= %(now)s AND r.params ? 'split'))
                 ORDER BY t.params ? 'split',
                          (SELECT count(*) FROM task r WHERE r.status = 'running' AND r.params->>'split' = t.params->>'split'),
                          t.run_after, t.created_at
                 LIMIT 1 FOR UPDATE SKIP LOCKED)
               RETURNING id, kind, params, attempts, initiated_by, permission, object_table, object_pk""",
            {"now": now, "lease": now + lease, "limit": batch_limit}).fetchone()
    return None if row is None else Task(str(row[0]), row[1], row[2], row[3], row[4] and str(row[4]), row[5], (row[6], row[7]) if row[6] else None)


def run_one(conn, handlers: dict, now: datetime, lease=lambda t: nullcontext(), limit: timedelta | None = None, connect=None,
            notifier: notify.Notifier | None = None, batch_limit: int | None = None, authorize=None) -> str | None:
    """领取并执行一个任务，返回任务 ID；没有可执行的返回 None。lease(任务)：执行期间续约的上下文（keep_lease）。
    notifier：给出时，任务了结后发布它写入的变化和它自己的状态变化。
    limit：执行时限，到时记为失败并返回，不再等它；此时须给 connect()，任务在另一个线程中用自己的连接执行。

    authorize(连接, 任务) -> bool：用户发起的任务，执行前和写入前各查一次发起人的权限和数据范围；不给时这类任务不执行。

    处理函数带 gather(conn, params) 的先在事务外取数，再以 handler(conn, params, 取到的结果) 在事务内写入。"""
    t = claim(conn, now, batch_limit=batch_limit)
    if t is None:
        return None
    with lease(t):
        if limit is None:
            _run(conn, handlers[t.kind], t, now, notifier, authorize)
        else:
            _run_within(conn, connect, handlers[t.kind], t, now, limit, notifier, authorize)
    return t.id


def _run_within(conn, connect, handler, t: Task, now: datetime, limit: timedelta, notifier, authorize=None) -> None:
    """线程不能强制结束：超时后断开它的数据库连接（未提交的回滚、锁释放），任务记为失败，执行名额让给下一个任务。"""
    own = connect()
    pid = own.info.backend_pid

    def work():
        try:
            with own:
                _run(own, handler, t, now, notifier, authorize)
        except psycopg.Error:
            log.warning("任务 %s 的数据库连接已断开", t.id)
    th = threading.Thread(target=work, daemon=True, name=f"task-{t.id}")
    th.start()
    th.join(limit.total_seconds())
    if th.is_alive():
        conn.execute("SELECT pg_terminate_backend(%s)", (pid,))
        _fail(conn, t, now + limit, Explained(f"执行超过 {limit.total_seconds() / 60:g} 分钟"))
        _announce(conn, t, notifier)


def _close(conn, t: Task, sets: str, *args) -> bool:
    """了结任务：只在它仍归本次领取时有效。"""
    return conn.execute(f"UPDATE task SET {sets}, lease_until = NULL, updated_at = now()"
                        " WHERE id = %s AND status = 'running' AND attempts = %s", (*args, t.id, t.attempts)).rowcount == 1


def _fail(conn, t: Task, now: datetime, ex: Exception) -> None:
    """执行失败：还有次数的退避后重试，次数用完的等人重试。"""
    retry = t.attempts <= len(BACKOFF)
    _close(conn, t, "status = %s, run_after = %s, error = %s", "pending" if retry else "failed",
           now + BACKOFF[t.attempts - 1] if retry else now, str(ex)[:500] if isinstance(ex, Explained) else type(ex).__name__)


def _announce(conn, t: Task, notifier) -> None:
    """任务了结：发布它写入的变化，以及它所属的对象有变化（页面在等它的状态）。"""
    if notifier is not None:
        notify.note(conn, conn.execute("SELECT object_table, object_pk FROM task WHERE id = %s", (t.id,)).fetchall())
        notifier.publish(conn)
    notify.discard(conn)


def _run(conn, handler, t: Task, now: datetime, notifier=None, authorize=None) -> None:
    if not _execute(conn, handler, t, now, authorize):
        notify.discard(conn)  # 回滚了，写入的不算
    _announce(conn, t, notifier)


def _authorized(conn, t: Task, authorize) -> None:
    if t.initiator and not (authorize and authorize(conn, t)):
        log.warning("任务 %s 的发起人已没有权限 user=%s permission=%s", t.id, t.initiator, t.permission)
        raise Revoked(t.permission)


def _execute(conn, handler, t: Task, now: datetime, authorize=None) -> bool:
    """返回处理函数的写入是否提交。"""
    params = {**t.params, INITIATOR: t.initiator} if t.initiator else t.params
    try:
        _authorized(conn, t, authorize)
        gather = getattr(handler, "gather", None)
        extra = (gather(conn, params),) if gather else ()
        with conn.transaction():
            _authorized(conn, t, authorize)
            result = handler(conn, params, *extra)
            if not _close(conn, t, "status = 'done', result = %s", json.dumps(result, ensure_ascii=False, default=str)):
                raise LeaseLost(t.id)
        return True
    except LeaseLost:
        log.warning("任务 %s 的租约已过期并由别的执行者领走，本次结果作废", t.id)
    except NeedsInput as ex:
        _close(conn, t, "status = 'waiting_input', result = %s", json.dumps(ex.result, ensure_ascii=False, default=str))
    except Blocked as ex:
        _close(conn, t, "status = 'blocked', rule_id = %s", ex.blocked_by)
        _keep_record(conn, ex)
    except Exception as ex:
        _fail(conn, t, now, ex)
        _keep_record(conn, ex)
    return False


def retry(conn, task_id: str) -> bool:
    """人工重试一个重试次数用完而失败的任务：重新计次、立即可领取。不在失败状态、参数已到期删除的返回 False。"""
    return conn.execute("UPDATE task SET status = 'pending', attempts = 0, error = NULL, run_after = now(), updated_at = now()"
                        " WHERE id = %s AND status = 'failed' AND expired_at IS NULL RETURNING id", (task_id,)).fetchone() is not None


def permission(conn, task_id: str) -> str | None:
    """用户发起的任务所用的权限；策略和定时登记的为空。"""
    row = conn.execute("SELECT permission FROM task WHERE id = %s", (task_id,)).fetchone()
    return row and row[0]


def hand_to(conn, task_id: str, user_id: str) -> None:
    """换发起人；策略和定时登记的任务没有发起人，不变。"""
    conn.execute("UPDATE task SET initiated_by = %s, updated_at = now() WHERE id = %s AND initiated_by IS NOT NULL", (user_id, task_id))


def _keep_record(conn, ex):
    """处理函数留下的运行记录随事务回滚了：回滚后补记（异常带 record(conn) 的，见 server.activity.invoke）。"""
    record = getattr(ex, "record", None)
    if record is not None:
        record(conn)


BATCH = """WITH RECURSIVE batch AS (
             SELECT * FROM task WHERE id = %s
             UNION
             SELECT t.* FROM batch b
             CROSS JOIN LATERAL jsonb_array_elements_text(coalesce(b.result->'split', '[]') || coalesce(b.result->'tasks', '[]')) k
             JOIN task t ON t.id = k::uuid)"""


def batch(conn, task_id: str) -> list[dict]:
    """一个任务和它带出的全部子任务（再拆分的、由事件登记的都算），不含只做拆分的。"""
    cols = ("id", "status", "attempts", "params", "error", "updated_at")
    return [dict(zip(cols, r)) for r in conn.execute(
        BATCH + " SELECT id::text, status, attempts, params, coalesce(error, rule_id), updated_at FROM batch"
                " WHERE NOT coalesce(result ? 'split', false) ORDER BY created_at, id", (task_id,)).fetchall()]


def subtasks(conn, task_id: str) -> dict | None:
    """拆分出子任务的任务，整批的进展：{status, total, done, failed}；没有拆分的返回 None。
    子任务再拆分的、完成后由事件登记的任务都算在内；只统计实际执行的，不数中间的拆分任务。"""
    if conn.execute("SELECT 1 FROM task WHERE id = %s AND result ? 'split'", (task_id,)).fetchone() is None:
        return None
    n = Counter(x["status"] for x in batch(conn, task_id))
    done, failed, total = n.get("done", 0), n.get("failed", 0) + n.get("blocked", 0), sum(n.values())
    return {"status": "running" if done + failed < total else "failed" if failed else "done",
            "total": total, "done": done, "failed": failed}


EXPIRE = "expire_tasks"
KEPT = ({"activity_id", "target", "event", "policy", "batch", "split", "file"}, {"run_id", "split", "tasks", "file", "step"})  # 到期后参数、结果中留下的


def _strip(conn, rows, now) -> int:
    for tid, params, result in rows:
        params, result = ({k: v for k, v in (d or {}).items() if k in kept} for d, kept in zip((params, result), KEPT))
        conn.execute("UPDATE task SET params = %s, result = %s, expired_at = %s WHERE id = %s", (json.dumps(params), json.dumps(result), now, tid))
    return len(rows)


def expirer(clock):
    """每日任务：结束满保存期的任务，删除参数和结果中的内容，只留编号。留什么写成清单，以后新增的默认删除（数据保护设计第 5 节）。"""
    def run(conn, params, gathered=None):
        now = clock()
        return {"expired": _strip(conn, conn.execute("SELECT id, params, result FROM task WHERE expired_at IS NULL AND status IN ('done', 'blocked', 'failed')"
                                                     " AND updated_at < %s FOR UPDATE", (keep.before(now),)).fetchall(), now)}
    return run


def forgetter(clock):
    """删除归属对象时：所属对象是它的任务，没有结束的取消，内容与到期一样删除。"""
    def forget(conn, owned):
        rows = [r for table, pks in owned.items() for r in conn.execute(
            "SELECT id, params, result FROM task WHERE expired_at IS NULL AND object_table = %s AND object_pk = ANY(%s) FOR UPDATE", (table, [str(x) for x in pks]))]
        conn.execute("UPDATE task SET status = 'blocked', lease_until = NULL, updated_at = now()"
                     " WHERE id = ANY(%s) AND status IN ('pending', 'running', 'waiting_input')", ([r[0] for r in rows],))
        _strip(conn, rows, clock())
    return forget


# 具体时刻来自配置，此为默认（模块设计 tasks.md 第 4 节）；没有 day 的每天执行
SCHEDULE_AT: dict = {"monthly": {"day": 1, "hour": 3, "minute": 0}, "daily": {"hour": 3, "minute": 30}}


def installed_at(conn) -> datetime:
    """这个库建立的时间。"""
    return conn.execute("SELECT min(applied_at) FROM schema_migrations").fetchone()[0]


def schedule_daily(conn, kinds, now: datetime) -> list[str]:
    """登记平台的每日任务；幂等键为“类别 + 日期”，当天重复调用返回同一任务。停过的那几天不补：下一次执行会一并处理。"""
    return [enqueue(conn, kind, {}, f"{kind}:{now:%Y-%m-%d}") for kind in kinds]


def schedule_due(conn, projection, now: datetime, at: dict = SCHEDULE_AT, since: datetime | None = None) -> list[str]:
    """登记已到点的定时策略的本周期任务；幂等键为“策略 + 周期”，重复调用返回同一任务。
    后台进程停过的，本周期内到点没登记的补上；since：在它之前到点的不补（新装的系统不补做装好以前的）。"""
    out = []
    for pol in projection.scheduled_policies():
        when = at[pol["schedule"]]
        due = now.replace(day=when.get("day", now.day), hour=when["hour"], minute=when["minute"], second=0, microsecond=0)
        period = f"{now:%Y-%m}" if "day" in when else f"{now:%Y-%m-%d}"
        if now < due or (since is not None and due < since):
            continue
        out.append(enqueue(conn, "activity", {"activity_id": pol["then"], "target": None, "policy": pol["id"],
                                             "batch": period}, f"{pol['id']}:{period}"))
    return out
