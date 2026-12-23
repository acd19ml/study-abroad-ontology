"""变化通知（模块设计 notify.md）：提交后才发、回滚不发、只收到自己范围内的、登录失效后断开；真实的长连接。"""
import json
import queue
import threading
import time

import httpx
import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient

from server import auth, notify, worker
from server.db.migrate import migrate
from server.main import create_app
from server.notify import api as notify_api
from server.redis import Store


class Browser:
    """一个登录的浏览器：发请求，并在后台收通知。"""

    def __init__(self, base, name):
        self.http = httpx.Client(base_url=base, headers={"origin": "http://testserver"}, timeout=10)
        self.http.post("/api/session", json={"login": name, "password": "pw-local-1"}).raise_for_status()
        self.got, self.ended, ready = queue.Queue(), threading.Event(), threading.Event()

        def listen():
            with self.http.stream("GET", "/api/changes", timeout=None) as r:
                for line in r.iter_lines():
                    ready.set()
                    if line.startswith("data: "):
                        self.got.put(json.loads(line[6:]))
            self.ended.set()
        threading.Thread(target=listen, daemon=True).start()
        assert ready.wait(5)

    def changes(self, wait=1.5):
        """wait 秒内收到的全部变化。"""
        out, end = [], time.monotonic() + wait
        while (left := end - time.monotonic()) > 0:
            try:
                out += self.got.get(timeout=left)
            except queue.Empty:
                break
        return out


@pytest.fixture
def site(empty_db, store, monkeypatch):
    monkeypatch.setattr(notify_api, "HEARTBEAT", 0.3)
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        for name, role in (("a", "consultant"), ("b", "consultant"), ("op", "operator")):
            auth.create_user(c, name, role, "pw-local-1")
    app = create_app(empty_db, store=store, llm_client=None)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    app.state.base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    yield app
    server.should_exit = server.force_exit = True


def test_a_change_reaches_the_windows_of_the_one_who_may_see_it_and_nobody_else(site):
    a, a2, b = Browser(site.state.base, "a"), Browser(site.state.base, "a"), Browser(site.state.base, "b")
    time.sleep(0.3)  # 接收线程连上 Redis
    r = a.http.post("/api/students", json={"name": "虚构学生", "study_status": "undergraduate"})
    sid = r.json()["written"]["student"][0]
    assert ["student", sid] in a.changes() and ["student", sid] in a2.changes()
    assert b.changes() == []


def test_a_task_that_finishes_in_the_worker_tells_the_page_waiting_for_it(site):
    a = Browser(site.state.base, "a")
    time.sleep(0.3)
    fid = a.http.post("/api/files?name=a.txt", content="一段文字".encode(), headers={"content-type": "text/plain"}).json()["id"]
    worker.drain(site.state.db_url, site.state.projection, site.state.registry, site.state.clock, extra=site.state.task_kinds,
                 notifier=notify.Notifier(site.state.redis))  # 后台进程有自己的发布者
    assert ["stored_file", fid] in a.changes()


def test_a_refused_command_sends_nothing(site):
    a = Browser(site.state.base, "a")
    time.sleep(0.3)
    assert a.http.post("/api/students", json={"name": "虚构学生", "study_status": "undergraduate"}).status_code == 200
    a.changes()
    assert a.http.post("/api/students", json={"name": "虚构学生", "study_status": "undergraduate"}).status_code == 409
    assert a.changes() == []


def test_the_connection_ends_after_logging_out(site):
    a = Browser(site.state.base, "a")
    httpx.delete(f"{site.state.base}/api/session", cookies=dict(a.http.cookies), headers={"origin": "http://testserver"})
    assert a.ended.wait(5)


def test_only_a_consultant_who_logged_in_may_listen(site):
    c = TestClient(site, headers={"origin": "http://testserver"})
    assert c.get("/api/changes").status_code == 401
    c.post("/api/session", json={"login": "op", "password": "pw-local-1"})
    assert c.get("/api/changes").status_code == 403


def test_what_was_rolled_back_is_not_announced(empty_db, store):
    sent = []
    n = notify.Notifier(store)
    n.store = type("S", (), {"call": lambda self, fn: fn(type("R", (), {"publish": lambda self, ch, m: sent.append(json.loads(m))})())})()
    with psycopg.connect(empty_db) as c:
        notify.note(c, [("box", "1")])
        notify.discard(c)
        n.publish(c)
        notify.note(c, [("box", "2"), ("box", "2")])
        n.publish(c)
        n.publish(c)
    assert sent == [[["box", "2"]]]


def test_writing_works_the_same_without_redis(empty_db):
    migrate(empty_db)
    from server.main import login
    c = login(TestClient(create_app(empty_db, store=Store("redis://127.0.0.1:1/0", "x"), llm_client=None)), "consultant")
    assert c.post("/api/students", json={"name": "虚构学生", "study_status": "undergraduate"}).status_code == 200
    assert len(c.get("/api/students").json()["students"]) == 1
