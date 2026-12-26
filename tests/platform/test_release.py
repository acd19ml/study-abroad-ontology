"""发布时的核对和数据库账号（deployment.md 第 2～4 节）。"""
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import environment
from server.db import migrate as m
from server.db import release
from server.main import create_app
from server.projection import ProjectionError



@pytest.fixture
def app_url(empty_db):
    """发布到一个空库，返回程序账号的连接地址。"""
    name = "app_" + uuid.uuid4().hex[:12]
    release.run(empty_db, "production", name, "local-only")
    try:
        yield empty_db.replace("apply:apply-local", f"{name}:local-only")
    finally:
        with psycopg.connect(empty_db, autocommit=True) as c:
            c.execute(f"DROP OWNED BY {name}")
            c.execute(f"DROP ROLE {name}")


def test_the_program_account_works_but_cannot_change_tables(app_url, empty_db):
    client = TestClient(create_app(app_url, llm_client=None), headers={"origin": "http://testserver"})
    assert client.get("/api/health").json() == {"ok": True}
    from server.main import login
    login(client, "consultant").post("/api/students", json={"name": "甲", "study_status": "graduated"}).raise_for_status()
    with psycopg.connect(app_url, autocommit=True) as c:
        for sql in ("CREATE TABLE t (id int)", "ALTER TABLE student ADD COLUMN x int", "DROP TABLE student", "DELETE FROM schema_migrations",
                    "COPY student TO '/tmp/x'"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql)  # pyright: ignore[reportArgumentType]
    with psycopg.connect(empty_db, autocommit=True) as c:  # 以后新建的表同样可以读写
        c.execute("CREATE TABLE later (id int)")
    with psycopg.connect(app_url, autocommit=True) as c:
        c.execute("INSERT INTO later VALUES (1)")


def test_a_release_can_be_repeated_and_names_the_environment(app_url, empty_db):
    with psycopg.connect(app_url) as c:
        assert environment.marked(c) == "production"
        role = c.info.user
    assert release.run(empty_db, "production", role, "local-only") == []


def test_the_program_does_not_start_before_every_migration_is_done(empty_db):
    m.migrate(empty_db)
    env = {"DATABASE_URL": empty_db}
    environment.ready(env)
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("DELETE FROM schema_migrations WHERE name = (SELECT max(name) FROM schema_migrations)")
    with pytest.raises(environment.WrongEnvironment, match="迁移"):
        environment.ready(env)
    with psycopg.connect(empty_db, autocommit=True) as c:  # 数据库比程序新：退回上一版本时仍能启动
        c.execute("INSERT INTO schema_migrations (name) SELECT unnest(%s::text[]) ON CONFLICT DO NOTHING", ([f.name for f in m.MIGRATIONS.glob("*.sql")] + ["9999_later.sql"],))
    environment.ready(env)


def test_the_projection_must_be_the_one_the_image_was_built_with(empty_db, monkeypatch):
    m.migrate(empty_db)
    monkeypatch.setenv("MODEL_VERSION", "model-v0+0000000")
    with pytest.raises(ProjectionError, match="不一致"):
        create_app(empty_db, llm_client=None)


def test_health_says_so_when_the_database_is_out_of_reach():
    client = TestClient(create_app("postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=1", llm_client=None), raise_server_exceptions=False)
    r = client.get("/api/health")
    assert (r.status_code, r.json()) == (503, {"ok": False})
