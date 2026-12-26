"""发布时对数据库做的事（deployment.md 第 3、4 节）：标明环境、迁移、建立程序账号并授权。用所有者账号执行，可以重复执行。

运行：python -m server.db.release（OWNER_DATABASE_URL、APP_ENV、APP_DB_USER、APP_DB_PASSWORD）。
"""
from __future__ import annotations

import os

import psycopg
from psycopg import sql

from server import environment
from server.db.migrate import migrate

GRANTS = (
    "GRANT USAGE ON SCHEMA public TO {0}",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {0}",
    "GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {0}",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {0}",  # 以后新建的表
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE ON SEQUENCES TO {0}",
    "REVOKE INSERT, UPDATE, DELETE ON schema_migrations FROM {0}",
)


def run(url: str, name: str, role: str, password: str) -> list[str]:
    """返回这次执行了哪些迁移。"""
    with psycopg.connect(url, autocommit=True) as c:
        environment.mark(c, name)
    applied = migrate(url)
    with psycopg.connect(url) as c:
        verb = "ALTER" if c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() else "CREATE"
        c.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
        for x in GRANTS:
            c.execute(sql.SQL(x).format(sql.Identifier(role)))
    return applied


if __name__ == "__main__":
    for x in run(os.environ["OWNER_DATABASE_URL"], os.environ["APP_ENV"], os.environ["APP_DB_USER"],
                 os.environ["APP_DB_PASSWORD"]):
        print("已迁移", x)
