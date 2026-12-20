"""服务入口：加载投影、注册各模块的处理函数和路由（模块设计 web.md 第 1 节）。

运行：uv run uvicorn server.main:app --factory（DATABASE_URL 指向数据库）。
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from server import web
from server.activity import Registry
from server.projection import Projection

PROJECTION = Path(__file__).with_name("projection") / "data" / "projection.json"


def create_app(db_url: str | None = None, clock=None, projection: Projection | None = None, registry: Registry | None = None,
               fetch=None):
    import json
    db_url = db_url or os.environ.get("DATABASE_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    if projection is None:
        projection = Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
    from server import program_knowledge, student_profile
    from server.activity import check_registry
    from server.program_knowledge import api as program_api
    from server.student_profile import api as student_api
    if registry is None:
        registry = Registry()
        program_knowledge.register(registry, projection, fetch=fetch, clock=clock)
        student_profile.register(registry, projection, clock=clock)
    app = web.build(db_url, projection, registry, clock)
    program_api.mount(app)
    student_api.mount(app)
    check_registry(projection, registry, program_knowledge.ACTIVITIES + student_profile.ACTIVITIES)
    return web.finish(app)


def app():
    return create_app()


def login(client, role: str):
    """测试与门禁用：以某角色登录，返回带会话的客户端（账号不存在时新建，密码随机）。"""
    import psycopg
    from fastapi.testclient import TestClient

    from server import auth
    cache = client.app.state.__dict__.setdefault("_test_clients", {})
    if role not in cache:
        name, password = f"gate-{role}", secrets.token_urlsafe(16)
        with psycopg.connect(client.app.state.db_url, autocommit=True) as c:
            c.execute("DELETE FROM app_user WHERE login = %s", (name,))
            auth.create_user(c, name, role, password)
        t = TestClient(client.app, headers={"origin": "http://testserver"})
        t.post("/api/session", json={"login": name, "password": password}).raise_for_status()
        cache[role] = t
    return cache[role]
