"""一个账号可以有多个角色，权限是各角色之和，数据范围不变（US-1906-AC1、Q-297）。"""
import re

import psycopg
from fastapi.testclient import TestClient

from server import auth
from server.db.migrate import migrate
from server.main import create_app, login

ANY_ID = "00000000-0000-0000-0000-000000000009"
SUPERVISOR = {("POST", "/api/students/{id}/restore"), ("POST", "/api/students/{id}/delete"), ("GET", "/api/students/{id}/deletion-impact")}  # 只给主管（US-0608-AC3、AC5）


def sign_in(app, name, roles):
    with psycopg.connect(app.state.db_url, autocommit=True) as c:
        auth.create_user(c, name, roles, "a long password")
    t = TestClient(app, headers={"origin": "http://testserver"})
    t.post("/api/session", json={"login": name, "password": "a long password"}).raise_for_status()
    return t


def test_an_account_with_both_roles_can_use_everything_either_role_can(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, llm_client=None, data_dir=tmp_path)
    both = sign_in(app, "both", ("operator", "consultant"))
    assert both.get("/api/me").json()["roles"] == ["consultant", "operator"]
    routes = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops if path not in ("/api/session", "/api/changes")}
    refused = {(m, path) for m, path in routes if both.request(m, re.sub(r"{[^}]+}", ANY_ID, path), json={}).status_code == 403}
    assert refused == SUPERVISOR


def test_both_roles_do_not_widen_which_students_are_visible(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, llm_client=None, data_dir=tmp_path)
    other, both = login(TestClient(app), "consultant"), sign_in(app, "both", ("consultant", "operator"))
    r = other.post("/api/students", json={"name": "林一", "study_status": "graduated"})
    theirs = r.json()["written"]["student"][0]
    assert both.get("/api/students").json()["students"] == [] and both.get(f"/api/students/{theirs}").status_code == 404
    assert both.post("/api/students", json={"name": "林二", "study_status": "graduated"}).status_code == 200
    assert [s["name"] for s in both.get("/api/students").json()["students"]] == ["林二"]
    assert len(both.get("/api/runs").json()["runs"]) == 2  # 观测台看全部运行


def test_accounts_keep_their_role_after_the_migration(empty_db):
    from server.db import migrate as m
    files = [f for f in sorted(m.MIGRATIONS.glob("*.sql")) if f.name <= "0020_account_roles.sql"]
    with psycopg.connect(empty_db, autocommit=True) as c:
        for f in files[:-1]:
            c.execute(f.read_text(encoding="utf-8"))
        c.execute("INSERT INTO app_user (login, password_hash, role) VALUES ('a', 'x', 'consultant'), ('b', 'x', 'operator')")
        c.execute(files[-1].read_text(encoding="utf-8"))
        assert c.execute("SELECT login, roles FROM app_user ORDER BY login").fetchall() == [("a", ["consultant"]), ("b", ["operator"])]
