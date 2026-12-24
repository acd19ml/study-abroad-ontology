"""账号管理（auth.md 第 7 节，Q-299）：停用、恢复、重置密码，角色以授权表为准，都留变更记录。"""
import dataclasses
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth, worker
from server.auth.grants import Grants
from server.db.migrate import migrate
from server.main import create_app

PASSWORD = "a long password"


def now():
    return datetime.now(timezone.utc)


@pytest.fixture
def site(empty_db, store, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, llm_client=None, data_dir=tmp_path, store=store)
    with psycopg.connect(empty_db, autocommit=True) as c:
        app.state.uid = auth.create_user(c, "x", "consultant", PASSWORD)
        yield app, c, store


def enter(app, login="x", password=PASSWORD):
    t = TestClient(app, headers={"origin": "http://testserver"})
    return t, t.post("/api/session", json={"login": login, "password": password})


def test_a_disabled_account_is_out_at_once_and_looks_like_a_wrong_password_until_it_is_enabled(site):
    app, c, store = site
    t, r = enter(app)
    assert r.status_code == 200 and t.get("/api/me").status_code == 200  # 已进缓存
    auth.disable(c, "x", "root", now(), store)
    assert t.get("/api/me").status_code == 401
    refused, wrong = enter(app)[1], enter(app, password="not the password")[1]
    assert refused.status_code == wrong.status_code == 401 and refused.json() == wrong.json()

    auth.enable(c, "x", "root", now())
    assert t.get("/api/me").status_code == 401  # 旧会话不恢复
    t, r = enter(app)
    assert r.status_code == 200 and t.get("/api/me").json()["roles"] == ["consultant"]
    assert c.execute("SELECT user_id::text, action, before, after, changed_by FROM account_change ORDER BY changed_at").fetchall() == [
        (app.state.uid, "disable", None, None, "root"), (app.state.uid, "enable", None, None, "root")]


def test_the_background_tasks_of_a_disabled_account_do_not_run(site):
    app, c, store = site
    t, _ = enter(app)
    tid = t.post("/api/files?name=a.txt", content="你好".encode(), headers={"content-type": "text/plain"}).json()["task"]
    auth.disable(c, "x", "root", now(), store)
    worker.drain(app.state.db_url, app.state.projection, app.state.registry, now, extra=app.state.task_kinds)
    assert c.execute("SELECT status, rule_id FROM task WHERE id = %s", (tid,)).fetchone() == ("blocked", "file:upload")


def test_a_new_password_ends_the_sessions_and_replaces_the_old_one(site):
    app, c, store = site
    t, _ = enter(app)
    assert t.get("/api/me").status_code == 200
    auth.reset_password(c, "x", "another long password", "root", now(), store)
    assert t.get("/api/me").status_code == 401 and enter(app)[1].status_code == 401
    assert enter(app, password="another long password")[1].status_code == 200
    assert c.execute("SELECT action, before, after FROM account_change").fetchall() == [("reset_password", None, None)]


def test_changing_an_account_that_is_not_there_or_already_so_is_refused(site):
    app, c, store = site
    with pytest.raises(ValueError):
        auth.disable(c, "nobody", "root", now(), store)
    with pytest.raises(ValueError):
        auth.enable(c, "x", "root", now())
    auth.disable(c, "x", "root", now(), store)
    with pytest.raises(ValueError):
        auth.disable(c, "x", "root", now(), store)
    assert c.execute("SELECT count(*) FROM account_change").fetchone() == (1,)


def test_the_roles_an_account_may_have_are_those_of_the_grants(site):
    """新增角色只改授权表：代码和数据库都不另列角色名称。"""
    app, c, _ = site
    g = Grants.load()
    more = dataclasses.replace(g, roles={**g.roles, "reader": frozenset({"student:read"})})
    auth.create_user(c, "r", "reader", PASSWORD, more)
    app.state.registry.grants = more
    assert c.execute("SELECT roles FROM app_user WHERE login = 'r'").fetchone() == (["reader"],)
    with pytest.raises(ValueError, match="reader"):
        auth.create_user(c, "r2", "reader", PASSWORD)  # 授权表里没有这个角色
