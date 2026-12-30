"""运营账号的范围（Q-256、US-1906-AC1、auth.md 第 3 节）：除观测台和登录信息外，所有接口都拒绝。
从应用实际挂载的路由逐个取，新加的接口没有明确开放的也在内。"""
import re

from fastapi.testclient import TestClient

from server.db.migrate import migrate
from server.main import create_app, login

OPEN = {("GET", "/api/health"), ("GET", "/api/me"), ("GET", "/api/projection/labels"), ("GET", "/api/runs"), ("GET", "/api/runs/{id}"), ("GET", "/api/runs/{id}/thread"),
        ("GET", "/api/questions"), ("GET", "/api/attributions"), ("GET", "/api/notices"), ("GET", "/api/pending-causes"),
        ("GET", "/api/definitions"), ("GET", "/api/runs/{id}/lookup"), ("POST", "/api/runs/{id}/evaluation"), ("PUT", "/api/runs/{id}/repeat"), ("PUT", "/api/runs/{id}/attribution"),
        ("PUT", "/api/runs/{id}/exam"), ("POST", "/api/runs/{id}/recheck"), ("POST", "/api/runs/{id}/fix"),
        ("POST", "/api/runs/{id}/reveal-advisor"), ("POST", "/api/session"), ("DELETE", "/api/session")}
ANY_ID = "00000000-0000-0000-0000-000000000009"


def test_an_operator_reaches_the_observatory_and_nothing_else(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, data_dir=tmp_path)
    op = login(TestClient(app), "operator")
    routes = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops}
    assert OPEN <= routes and len(routes) > 40
    let_in = {(m, path) for m, path in routes - OPEN
              if (r := op.request(m, re.sub(r"{[^}]+}", ANY_ID, path), json={})).status_code != 403 or r.json()["kind"] != "permission"}
    assert let_in == set()
    assert op.get("/api/me").status_code == op.get("/api/runs").status_code == op.get("/api/projection/labels").status_code == 200


def test_without_logging_in_every_route_but_the_login_asks_to_log_in(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, data_dir=tmp_path)
    c = TestClient(app, headers={"origin": "http://testserver"})
    routes = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops if path not in ("/api/session", "/api/health")}
    assert {c.request(m, re.sub(r"{[^}]+}", ANY_ID, path), json={}).status_code for m, path in routes} == {401}
