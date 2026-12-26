"""运行环境（architecture.md 第 8 节）：测试环境、生产环境，都没写的是本地开发和自动测试。B 类。

环境名写在两处：配置的 APP_ENV，和数据库自己的设置。启动时核对，不一致就不启动，
避免用测试的配置连上生产的数据，或反过来。启动时还要核对迁移已全部执行（deployment.md 第 4 节）。
"""
from __future__ import annotations

import os

import psycopg
from psycopg import sql

from server.db.migrate import missing

TEST, PRODUCTION = NAMES = ("test", "production")
SETTING = "app.environment"
REQUIRED = ("DATABASE_URL", "DATA_DIR", "APP_ORIGINS")  # 有环境名时须写明，不用本地开发的默认值
DEFAULT_DB = "postgresql://apply:apply-local@127.0.0.1:54329/apply"


class WrongEnvironment(RuntimeError):
    """配置与数据库不是同一个环境，或配置不全。"""


def marked(conn) -> str | None:
    """这个数据库标明的环境。"""
    return conn.execute("SELECT current_setting(%s, true)", (SETTING,)).fetchone()[0] or None


def mark(conn, name: str) -> None:
    """标明数据库属于哪个环境，只能标一次。对之后新建的连接生效。"""
    if name not in NAMES:
        raise WrongEnvironment(f"没有这个环境：{name}")
    if (now := marked(conn)) not in (None, name):
        raise WrongEnvironment(f"数据库已标明是 {now} 环境，不能改成 {name}")
    conn.execute(sql.SQL("ALTER DATABASE {} SET {} = {}").format(sql.Identifier(conn.info.dbname), sql.Identifier(*SETTING.split(".")),
                                                                sql.Literal(name)))


def check(env=os.environ) -> str | None:
    """返回环境名；配置与数据库对不上时报错。"""
    name = env.get("APP_ENV") or None
    if name is not None:
        if name not in NAMES:
            raise WrongEnvironment(f"APP_ENV 只能是 {' 或 '.join(NAMES)}：{name}")
        if missing := [k for k in REQUIRED if not env.get(k)]:
            raise WrongEnvironment(f"{name} 环境须写明 {'、'.join(missing)}")
    with psycopg.connect(env.get("DATABASE_URL") or DEFAULT_DB) as c:
        found = marked(c)
    if found != name:
        raise WrongEnvironment(f"数据库{'标明是 ' + found + ' 环境' if found else '没有标明环境'}，配置的 APP_ENV 是 {name or '空'}")
    return name


def ready(env=os.environ) -> str | None:
    """服务和后台进程启动时调用：环境对得上，迁移已全部执行。返回环境名。"""
    name = check(env)
    with psycopg.connect(env.get("DATABASE_URL") or DEFAULT_DB) as c:
        if undone := missing(c):
            raise WrongEnvironment(f"数据库还有 {len(undone)} 个迁移没有执行：{undone[0]} 起")
    return name


def runs_schedules(name: str | None) -> bool:
    """测试环境不自动执行定时任务：免得与生产环境重复访问外部网站、重复付费。页面上手动发起的照常。"""
    return name != TEST
