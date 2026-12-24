"""测试环境与生产环境分开（architecture.md 第 8 节、Q-296）：配置和数据库说的必须是同一个环境。"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from server import environment
from server.db.migrate import migrate
from server.environment import WrongEnvironment, check, mark
from server.main import create_app, login

SET = {"DATA_DIR": "/data", "APP_ORIGINS": "http://localhost:1"}


def marked(url, name):
    with psycopg.connect(url, autocommit=True) as c:
        mark(c, name)


def test_configuration_and_database_must_name_the_same_environment(empty_db):
    env = {**SET, "DATABASE_URL": empty_db}
    assert check({"DATABASE_URL": empty_db}) is None  # 本地开发：两边都没写
    with pytest.raises(WrongEnvironment, match="没有标明"):
        check({**env, "APP_ENV": "production"})
    marked(empty_db, "production")
    assert check({**env, "APP_ENV": "production"}) == "production"
    for wrong in ({**env, "APP_ENV": "test"}, env):  # 用测试环境或本地开发的配置连生产库
        with pytest.raises(WrongEnvironment, match="production"):
            check(wrong)


def test_a_database_is_marked_once(empty_db):
    marked(empty_db, "production")
    marked(empty_db, "production")
    with pytest.raises(WrongEnvironment):
        marked(empty_db, "test")
    assert check({**SET, "DATABASE_URL": empty_db, "APP_ENV": "production"}) == "production"


def test_a_named_environment_does_not_fall_back_to_development_defaults(empty_db):
    marked(empty_db, "test")
    full = {**SET, "DATABASE_URL": empty_db, "APP_ENV": "test"}
    for k in ("DATABASE_URL", "DATA_DIR", "APP_ORIGINS"):
        with pytest.raises(WrongEnvironment, match=k):
            check({n: v for n, v in full.items() if n != k})
    with pytest.raises(WrongEnvironment, match="prod"):
        check({**full, "APP_ENV": "prod"})


def test_only_the_test_environment_skips_scheduled_tasks():
    assert [environment.runs_schedules(x) for x in ("test", "production", None)] == [False, True, True]


def test_the_page_can_tell_the_environment_and_sessions_do_not_mix(empty_db):
    """浏览器的 Cookie 不分端口：同一台机器上开两个环境，各用各的 Cookie 名。"""
    migrate(empty_db)
    names = {}
    for env in ("test", "production", None):
        c = login(TestClient(create_app(empty_db, llm_client=None, environment=env)), "consultant")
        assert c.get("/api/me").json()["environment"] == env
        names[env] = next(iter(c.cookies.keys()))
    assert len(set(names.values())) == 3


def test_made_up_students_only_go_into_the_test_environment(empty_db, tmp_path):
    from scripts.test_students import run
    marked(empty_db, "production")
    with pytest.raises(SystemExit, match="只能录入测试环境"):
        run({**SET, "DATABASE_URL": empty_db, "APP_ENV": "production", "API_PORT": "1"}, tmp_path / "none")
