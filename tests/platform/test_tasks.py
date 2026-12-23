"""任务（工单 03 测试边界 3）：领取、租约、重试、拦截不重试、依赖、定时不重复登记。
真实策略配得对不对归工单 04。"""
import threading
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from server import tasks
from server.db.migrate import migrate

T0 = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def db(empty_db):
    migrate(empty_db)
    return empty_db


@pytest.fixture
def conn(db):
    with psycopg.connect(db, autocommit=True) as c:
        yield c


def status(conn, tid):
    return conn.execute("SELECT status, attempts FROM task WHERE id = %s", (tid,)).fetchone()


def test_concurrent_workers_never_claim_the_same_task(db, conn):
    ids = {tasks.enqueue(conn, "k", {}, f"key{i}") for i in range(2)}
    claimed, lock = [], threading.Lock()

    def worker():
        with psycopg.connect(db, autocommit=True) as c:
            t = tasks.claim(c, T0)
            if t:
                with lock:
                    claimed.append(t.id)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(claimed) == sorted(ids)


def test_runs_handler_and_waits_for_dependencies(conn):
    seen = []
    handlers = {"k": lambda c, params: seen.append(params["n"]) or {"ok": True}}
    first = tasks.enqueue(conn, "k", {"n": 1}, "a")
    second = tasks.enqueue(conn, "k", {"n": 2}, "b", after=[first])
    assert tasks.enqueue(conn, "k", {"n": 9}, "a") == first  # 同一幂等键返回已有任务
    assert tasks.run_one(conn, handlers, T0) == first
    assert tasks.run_one(conn, handlers, T0) == second
    assert tasks.run_one(conn, handlers, T0) is None
    assert seen == [1, 2] and status(conn, second) == ("done", 1)


def boom(c, params):
    raise tasks.Explained("外部服务不可用")


def test_failure_retries_with_backoff_then_waits_for_a_person(conn):
    tid = tasks.enqueue(conn, "k", {}, "a")
    h = {"k": boom}
    assert tasks.run_one(conn, h, T0) == tid
    assert status(conn, tid) == ("pending", 1)
    assert tasks.run_one(conn, h, T0 + timedelta(seconds=59)) is None
    assert tasks.run_one(conn, h, T0 + timedelta(minutes=1)) == tid
    assert tasks.run_one(conn, h, T0 + timedelta(minutes=5)) is None
    assert tasks.run_one(conn, h, T0 + timedelta(minutes=6)) == tid
    assert status(conn, tid) == ("failed", 3)
    assert "外部服务不可用" in conn.execute("SELECT error FROM task").fetchone()[0]


def test_blocked_by_a_rule_is_not_retried(conn):
    class Rejected(tasks.Blocked):
        rule_id = "rule.t.x"

    def blocked(c, params):
        c.execute("INSERT INTO event (event_id, object_table, object_pk, model_version) VALUES ('e', 't', '1', 'v')")
        raise Rejected()

    tid = tasks.enqueue(conn, "k", {}, "a")
    tasks.run_one(conn, {"k": blocked}, T0)
    assert conn.execute("SELECT status, rule_id FROM task").fetchone() == ("blocked", "rule.t.x")
    assert conn.execute("SELECT count(*) FROM event").fetchone() == (0,)  # 处理函数的写入已回滚
    assert tasks.run_one(conn, {"k": blocked}, T0 + timedelta(hours=1)) is None


def test_expired_lease_is_claimed_again(conn):
    tid = tasks.enqueue(conn, "k", {}, "a")
    assert tasks.claim(conn, T0).id == tid  # 执行者领取后卡住
    assert tasks.claim(conn, T0 + timedelta(minutes=4)) is None
    assert tasks.claim(conn, T0 + timedelta(minutes=6)).id == tid


def test_monthly_schedule_registers_once_per_period(conn):
    from pathlib import Path
    from server.projection import Projection
    p = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
    feb_1 = datetime(2027, 2, 1, 3, 0, tzinfo=timezone.utc)  # 默认每月 1 日 03:00
    jan = tasks.schedule_due(conn, p, feb_1 - timedelta(days=1))
    assert len(jan) == 1
    assert tasks.schedule_due(conn, p, feb_1 - timedelta(minutes=1)) == []  # 1 月已登记过，2 月未到点
    feb = tasks.schedule_due(conn, p, feb_1)
    assert len(feb) == 1 and feb != jan
    assert tasks.schedule_due(conn, p, feb_1 + timedelta(hours=5)) == feb  # 进程重启后再查：不重复登记
    keys = [k for (k,) in conn.execute("SELECT idempotency_key FROM task ORDER BY created_at")]
    assert keys == ["pol.t.monthly:2027-01", "pol.t.monthly:2027-02"]


def test_a_new_installation_does_not_make_up_for_a_period_before_it_existed(conn):
    from pathlib import Path
    from server.projection import Projection
    p = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
    built = datetime(2027, 1, 20, tzinfo=timezone.utc)
    assert tasks.schedule_due(conn, p, built + timedelta(days=1), since=built) == []
    assert len(tasks.schedule_due(conn, p, datetime(2027, 2, 3, tzinfo=timezone.utc), since=built)) == 1  # 装好以后错过的照补


def test_a_single_task_goes_before_batches_and_batches_take_turns(conn):
    for n in range(3):
        tasks.enqueue(conn, "k", {"split": "甲"}, f"a{n}")
    b = tasks.enqueue(conn, "k", {"split": "乙"}, "b")
    one = tasks.enqueue(conn, "k", {}, "one")
    assert tasks.claim(conn, T0).id == one
    assert tasks.claim(conn, T0).params == {"split": "甲"} and tasks.claim(conn, T0).id == b


def test_batches_leave_room_for_single_tasks(conn):
    for n in range(3):
        tasks.enqueue(conn, "k", {"split": "甲"}, f"a{n}")
    assert tasks.claim(conn, T0, batch_limit=2) and tasks.claim(conn, T0, batch_limit=2)
    assert tasks.claim(conn, T0, batch_limit=2) is None
    one = tasks.enqueue(conn, "k", {}, "one")
    assert tasks.claim(conn, T0, batch_limit=2).id == one


def test_waiting_for_input_resumes_with_the_pasted_text_and_releases_dependents(conn):
    """解析兜底的最后一步（模块设计 tasks.md 第 2 节）：等人输入，不重领；输入后由续办函数完成，依赖它的任务再执行。"""
    def ask(c, params):
        raise tasks.NeedsInput({"tried": ["text_layer"]})

    def resume(c, params, text, waiting):
        return {"text": text, "file": params["file"], "tried": waiting["tried"]}

    tid = tasks.enqueue(conn, "parse", {"file": "f1"}, "p")
    after = tasks.enqueue(conn, "use", {}, "u", after=[tid])
    ran = []
    h = {"parse": ask, "use": lambda c, p: ran.append("use") or {}}
    assert tasks.run_one(conn, h, T0) == tid
    assert conn.execute("SELECT status, result FROM task WHERE id = %s", (tid,)).fetchone() == (
        "waiting_input", {"tried": ["text_layer"]})
    assert tasks.run_one(conn, h, T0 + timedelta(hours=1)) is None  # 不重领，依赖它的也不执行
    with pytest.raises(tasks.NotWaiting):
        tasks.provide_input(conn, after, "x", {"parse": resume})
    tasks.provide_input(conn, tid, "顾问粘贴的正文", {"parse": resume})
    assert conn.execute("SELECT status, result FROM task WHERE id = %s", (tid,)).fetchone() == (
        "done", {"text": "顾问粘贴的正文", "file": "f1", "tried": ["text_layer"]})
    assert tasks.run_one(conn, h, T0 + timedelta(hours=1)) == after and ran == ["use"]


def test_the_error_kept_on_a_task_does_not_repeat_the_data_in_the_message(conn):
    """任务错误会显示在页面上：只留错误类型；写明可以给人看的说明才照录。"""
    def broken(c, params):
        raise ValueError("学生甲的电话 13812345678")

    def explained(c, params):
        raise tasks.Explained("官网列表页打不开")

    a, b = tasks.enqueue(conn, "a", {}, "a"), tasks.enqueue(conn, "b", {}, "b")
    for _ in range(2):
        tasks.run_one(conn, {"a": broken, "b": explained}, T0)
    errors = dict(conn.execute("SELECT id::text, error FROM task").fetchall())
    assert errors == {a: "ValueError", b: "官网列表页打不开"}


def test_a_task_gathers_outside_the_transaction_then_writes_in_one(conn):
    from psycopg.pq import TransactionStatus
    seen = []

    def work(c, params, gathered):
        seen.append(("write", c.info.transaction_status == TransactionStatus.IDLE, gathered))
        return {}
    work.gather = lambda c, params: seen.append(("gather", c.info.transaction_status == TransactionStatus.IDLE)) or "网页"
    tasks.enqueue(conn, "k", {}, "a")
    tasks.run_one(conn, {"k": work}, T0)
    assert seen == [("gather", True), ("write", False, "网页")]


def test_a_task_that_keeps_killing_its_worker_is_given_up_after_three_attempts(conn):
    tid = tasks.enqueue(conn, "k", {}, "a")
    for i in range(3):
        assert tasks.claim(conn, T0 + timedelta(hours=i)).id == tid
    assert tasks.claim(conn, T0 + timedelta(hours=3)) is None
    assert status(conn, tid) == ("failed", 3)


def test_a_worker_that_lost_its_lease_writes_nothing(conn):
    """租约过期后任务被别人领走：原来的执行者写不进去，避免同一任务写两次。"""
    tid = tasks.enqueue(conn, "k", {}, "a")

    def slow(c, params, gathered):
        c.execute("INSERT INTO task (kind, params, idempotency_key) VALUES ('trace', '{}', 'trace')")
        return {}
    slow.gather = lambda c, params: tasks.claim(c, T0 + timedelta(hours=1))
    tasks.run_one(conn, {"k": slow}, T0)
    assert conn.execute("SELECT count(*) FROM task WHERE kind = 'trace'").fetchone() == (0,)
    assert status(conn, tid) == ("running", 2)


def test_a_long_task_keeps_its_lease(db, conn):
    import time
    tid = tasks.enqueue(conn, "k", {}, "a")
    t = tasks.claim(conn, T0)
    before = conn.execute("SELECT lease_until FROM task").fetchone()[0]
    with tasks.keep_lease(db, t, clock=lambda: T0 + timedelta(minutes=3), every=0.05):
        time.sleep(0.3)
    assert conn.execute("SELECT lease_until FROM task WHERE id = %s", (tid,)).fetchone()[0] > before


def test_a_stuck_task_is_given_up_at_its_time_limit_and_the_worker_moves_on(db, conn):
    release, done = threading.Event(), threading.Event()

    def stuck(c, params):
        c.execute("UPDATE task SET error = 'half' WHERE id = %s", (other,))  # 事务中持有锁
        release.wait(10)
        try:
            c.execute("SELECT 1")
        finally:
            done.set()
    tid = tasks.enqueue(conn, "stuck", {}, "a")
    other = tasks.enqueue(conn, "k", {}, "b")
    h = {"stuck": stuck, "k": lambda c, params: {}}

    def go(now):
        return tasks.run_one(conn, h, now, limit=timedelta(seconds=0.3), connect=lambda: psycopg.connect(db, autocommit=True))
    assert go(T0) == tid
    assert status(conn, tid) == ("pending", 1)  # 按退避重试
    assert conn.execute("SELECT error FROM task WHERE id = %s", (tid,)).fetchone()[0].startswith("执行超过")
    assert go(T0) == other and status(conn, other) == ("done", 1)  # 名额和锁都已释放
    release.set()
    assert done.wait(5)
    assert status(conn, tid) == ("pending", 1)  # 迟到的结果不算


def test_a_task_within_its_limit_runs_on_its_own_connection(db, conn):
    tid = tasks.enqueue(conn, "k", {}, "a")
    assert tasks.run_one(conn, {"k": lambda c, params: {"n": 1}}, T0, limit=timedelta(seconds=5),
                         connect=lambda: psycopg.connect(db, autocommit=True)) == tid
    assert status(conn, tid) == ("done", 1)
