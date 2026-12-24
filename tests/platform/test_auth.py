"""登录与会话（工单 05 测试边界 1）：登录、退出、令牌过期、伪造角色、未登录 401。"""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth
from server.db.migrate import migrate
from server.main import create_app

ORIGIN = {"origin": "http://testserver"}


class Clock:
    def __init__(self):
        self.now = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def env(empty_db):
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        auth.create_user(c, "gu", "consultant", "correct horse")
        auth.create_user(c, "yun", "operator", "battery staple")
    clock = Clock()
    return TestClient(create_app(empty_db, clock=clock)), clock


def login(client, name, password):
    return client.post("/api/session", json={"login": name, "password": password}, headers=ORIGIN)


def test_login_sets_an_httponly_cookie_and_me_reports_user_and_role(env):
    client, _ = env
    r = login(client, "gu", "correct horse")
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
    me = client.get("/api/me").json()
    assert me["login"] == "gu" and me["roles"] == ["consultant"]


def test_wrong_password_and_unknown_user_look_the_same(env):
    client, _ = env
    a, b = login(client, "gu", "wrong"), login(client, "nobody", "wrong")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_unauthenticated_requests_get_401(env):
    client, _ = env
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/projection/labels").status_code == 401


def test_logout_revokes_the_token(env):
    client, _ = env
    login(client, "gu", "correct horse")
    token = client.cookies.get("session")
    assert client.delete("/api/session", headers=ORIGIN).status_code == 204
    client.cookies.set("session", token)
    assert client.get("/api/me").status_code == 401


@pytest.mark.parametrize("steps", [
    [timedelta(hours=2, minutes=1)],  # 无操作超过 2 小时
    [timedelta(hours=1, minutes=50)] * 7,  # 一直在用，但超过 12 小时绝对有效期
])
def test_sessions_expire(env, steps):
    client, clock = env
    login(client, "gu", "correct horse")
    for i, step in enumerate(steps):
        clock.now += step
        r = client.get("/api/me")
        if i < len(steps) - 1:
            assert r.status_code == 200
    assert r.status_code == 401


def test_role_cannot_be_forged_by_the_client(env):
    client, _ = env
    login(client, "yun", "battery staple")
    r = client.get("/api/me", headers={"x-role": "consultant"}, params={"role": "consultant"})
    assert r.json()["roles"] == ["operator"]


def test_labels_come_from_the_projection_after_login(env):
    client, _ = env
    login(client, "gu", "correct horse")
    body = client.get("/api/projection/labels").json()
    assert body["version"].startswith("model-v")
    assert body["members"] and all("name" in v for v in body["members"].values())
