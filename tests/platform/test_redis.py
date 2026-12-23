"""Redis 的用途与降级（工单 29、ADR 0008）：会话缓存、登录锁定、提问频率、大模型名额，以及 Redis 停机、变慢时照常可用。"""
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth
from server.db.migrate import migrate
from server.main import create_app
from server.redis import FAILURES, PAUSE, Store, Unavailable
from server.redis.limits import Counters, Slots


class Clock:
    def __init__(self):
        self.now = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def slow():
    """接受连接但从不回应的服务。"""
    s = socket.create_server(("127.0.0.1", 0))
    yield Store(f"redis://127.0.0.1:{s.getsockname()[1]}/0", "x")
    s.close()


def stopped():
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    return Store(f"redis://127.0.0.1:{port}/0", "x")


def test_a_slow_redis_costs_a_tenth_of_a_second_and_is_left_alone_after_three_failures(slow):
    now = [0.0]
    slow.clock = lambda: now[0]
    for _ in range(FAILURES):
        t = time.monotonic()
        assert slow.get("k") is None
        assert time.monotonic() - t < 1
    t = time.monotonic()
    for _ in range(100):
        slow.get("k")
    assert time.monotonic() - t < 0.05  # 停用期间不再等待
    now[0] = PAUSE + 1
    with pytest.raises(Unavailable) as ex:
        slow.call(lambda r: r.ping())
    assert ex.value.__cause__ is not None  # 停用期满，又真的去连


@pytest.fixture(params=["redis", "stopped"])
def either(request):
    return request.getfixturevalue("store") if request.param == "redis" else stopped()


def app_with(db, store, clock):
    migrate(db)
    with psycopg.connect(db, autocommit=True) as c:
        auth.create_user(c, "gu", "consultant", "correct horse")
    return TestClient(create_app(db, clock=clock, store=store), headers={"origin": "http://testserver"})


def enter(c, password="correct horse", name="gu"):
    return c.post("/api/session", json={"login": name, "password": password}).status_code


def test_five_wrong_passwords_lock_the_account_whether_it_exists_or_not(empty_db, either):
    c = app_with(empty_db, either, Clock())
    for name in ("gu", "nobody"):
        assert [enter(c, "wrong", name) for _ in range(6)] == [401] * 5 + [429]
        assert enter(c, "correct horse", name) == 429


def test_a_right_password_clears_the_count(empty_db, either):
    c = app_with(empty_db, either, Clock())
    assert [enter(c, "wrong") for _ in range(4)] + [enter(c)] + [enter(c, "wrong") for _ in range(4)] + [enter(c)] == [401] * 4 + [200] + [401] * 4 + [200]


def test_logging_out_ends_the_session_at_once_even_when_it_was_cached(empty_db, either):
    c = app_with(empty_db, either, Clock())
    enter(c)
    assert c.get("/api/me").status_code == 200
    token = c.cookies.get("session")
    c.delete("/api/session")
    c.cookies.set("session", token)
    assert c.get("/api/me").status_code == 401


def test_a_session_is_read_from_the_cache_and_its_last_use_written_at_most_every_five_minutes(empty_db, store):
    clock = Clock()
    c = app_with(empty_db, store, clock)
    enter(c)

    def last_seen():
        with psycopg.connect(empty_db) as db:
            return db.execute("SELECT last_seen_at FROM user_session").fetchone()[0]
    start = last_seen()
    for minutes, seen in ((1, 0), (4, 0), (6, 6), (9, 6), (12, 12)):
        clock.now = start + timedelta(minutes=minutes)
        assert c.get("/api/me").status_code == 200 and last_seen() == start + timedelta(minutes=seen)
    clock.now += timedelta(minutes=1)
    with psycopg.connect(empty_db, autocommit=True) as db:
        db.execute("UPDATE user_session SET revoked_at = now()")  # 缓存没删掉的情况：最多再有效 5 分钟
    assert c.get("/api/me").status_code == 200
    clock.now += timedelta(minutes=5)
    assert c.get("/api/me").status_code == 401


def test_counts_start_over_when_the_period_ends(either):
    n = Counters(either)
    assert [n.add("a", "x", 1) for _ in range(3)] == [1, 2, 3] and n.count("a", "x") == 3 and n.count("a", "y") == 0
    time.sleep(1.1)
    assert n.count("a", "x") == 0 and n.add("a", "x", 1) == 1


def test_processes_share_one_limit_on_simultaneous_calls(store):
    a, b = Slots(store, "llm", 2), Slots(store, "llm", 2)  # 两个进程
    active, peak, lock = [0], [0], threading.Lock()

    def work(slots):
        with slots.hold():
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.1)
            with lock:
                active[0] -= 1
    threads = [threading.Thread(target=work, args=(s,)) for s in (a, b, a, b)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert peak[0] == 2 and active[0] == 0


def test_slots_still_limit_one_process_without_redis():
    s = Slots(stopped(), "llm", 1)
    with s.hold():
        assert not s._local.acquire(blocking=False)
    assert s._local.acquire(blocking=False)


def test_a_person_may_ask_five_questions_a_minute(empty_db, either):
    from server.ask_ai.runtime import Ask
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        for name in ("gu", "li"):
            auth.create_user(c, name, "consultant", "correct horse")
    app = create_app(empty_db, clock=Clock(), store=either, ask=Ask(model=None, tools=[]))

    def ask(name, times):
        c = TestClient(app, headers={"origin": "http://testserver"})
        enter(c, name=name)
        cid = c.post("/api/conversations", json={}).json()["id"]
        return [c.post(f"/api/conversations/{cid}/messages", json={"question": "问", "idempotency_key": f"{name}{i}"}).status_code for i in range(times)]
    got = ask("gu", 6)
    assert got[-1] == 429 and 429 not in got[:5]
    assert ask("li", 1) != [429]  # 各人分开计
