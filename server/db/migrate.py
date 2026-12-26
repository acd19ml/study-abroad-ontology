"""按文件名顺序执行 migrations/ 下的 SQL，已执行的记在 schema_migrations 中，重复执行无副作用。

迁移手写（实现设计第 3 节、ADR 0002）：初始迁移按 docs/design/implementation/generated/data-tables.md 转写，
此后的变更按 model/migrations/ 的迁移声明编写。不比对数据库自动生成迁移。
"""
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


def missing(conn) -> list[str]:
    """程序带有而数据库还没执行的迁移。数据库比程序新时为空：退回上一版本后仍能启动。"""
    if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0] is None:
        return [f.name for f in sorted(MIGRATIONS.glob("*.sql"))]
    done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    return [f.name for f in sorted(MIGRATIONS.glob("*.sql")) if f.name not in done]


def migrate(url: str) -> list[str]:
    applied = []
    with psycopg.connect(url) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in done:
                continue
            with conn.transaction():
                conn.execute(f.read_text())  # pyright: ignore[reportArgumentType, reportCallIssue]
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            applied.append(f.name)
    return applied


if __name__ == "__main__":
    import os
    import sys

    url = sys.argv[1] if len(sys.argv) > 1 else os.environ["DATABASE_URL"]
    for name in migrate(url):
        print("applied", name)
