"""本机的测试环境与生产环境：各有自己的数据库、文件目录、账号、端口和进程，配置在 var/env/<环境>/（不入库）。

两个环境都从同一份项目知识库 var/env/library.dump 建立，里面没有学生。它由人导出，不从生产环境现取：
生产环境有了真实学生以后，不能有一条路把它们带进测试环境。
"""
from __future__ import annotations

import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server import auth, environment  # noqa: E402
from server.db.migrate import migrate  # noqa: E402

VAR = ROOT / "var/env"
LIBRARY = VAR / "library.dump"
LIBRARY_FILES = VAR / "library-files"  # 官网快照和抽取缓存
SERVER = "postgresql://apply:apply-local@127.0.0.1:54329"
CONTAINER = "semantic-db-1"
# 环境 -> 数据库、Redis 库号、前端端口、后端端口、账号
ENVS = {
    "test": ("semantic_test", 2, 5175, 8031, [("trial", "consultant"), ("trial2", "consultant"), ("owner", "operator"),
                                                  ("admin", "consultant,operator")]),
    "production": ("semantic_production", 3, 5176, 8032, [("consultant", "consultant"), ("owner", "operator")]),
}


def settings(name: str) -> dict:
    """这个环境的进程用的环境变量。大模型的配置在 var/env/llm.env，两个环境共用。"""
    db, redis, web, api, _ = ENVS[name]
    llm = dict(x.split("=", 1) for x in (VAR / "llm.env").read_text().splitlines() if "=" in x and not x.startswith("#"))
    return {**os.environ, **{k.removeprefix("export ").strip(): v.strip().strip("'\"") for k, v in llm.items()},
            "APP_ENV": name, "DATABASE_URL": f"{SERVER}/{db}", "REDIS_URL": f"redis://127.0.0.1:63790/{redis}",
            "DATA_DIR": str(VAR / name / "data"), "APP_ORIGINS": f"http://localhost:{web},http://127.0.0.1:{web}",
            "WEB_PORT": str(web), "API_PORT": str(api), "EMBED_MODEL": str(ROOT / "var/models/bge-small-zh-v1.5")}


def init(name: str) -> None:
    db, _, _, _, users = ENVS[name]
    home = VAR / name
    with psycopg.connect(f"{SERVER}/postgres", autocommit=True) as c:
        if c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,)).fetchone():
            sys.exit(f"{name} 环境已经建立（{db}）")
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
    with LIBRARY.open("rb") as f:
        subprocess.run(["docker", "exec", "-i", CONTAINER, "pg_restore", "-U", "apply", "--no-owner", "-d", db], stdin=f, check=True)
    migrate(f"{SERVER}/{db}")
    home.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "-R", f"{LIBRARY_FILES}/", str(home / "data")], check=True)
    accounts = home / "accounts.txt"
    if not accounts.exists():  # 重建测试环境时沿用原来的密码
        accounts.touch(mode=0o600)
        accounts.write_text("".join(f"{u} {secrets.token_urlsafe(12)} {r}\n" for u, r in users))
    with psycopg.connect(f"{SERVER}/{db}", autocommit=True) as c:
        environment.mark(c, name)
        for line in accounts.read_text().splitlines():
            login, password, role = line.split()
            auth.create_user(c, login, tuple(role.split(",")), password)
    print(f"{name} 环境已建立，账号和密码在 {accounts}")


def processes(name: str) -> dict:
    api = ENVS[name][3]
    return {"api": ([sys.executable, "-m", "uvicorn", "server.main:app", "--factory", "--port", str(api), "--log-level", "warning"], ROOT),
            "worker": ([sys.executable, "-m", "server.worker"], ROOT), "web": (["node", "serve.mjs"], ROOT / "web")}


def running(name: str, part: str) -> int | None:
    """进程编号：编号文件记的进程还在，并且确实是它（编号会被系统重新分配）。"""
    f = VAR / name / f"{part}.pid"
    if not f.exists():
        return None
    said = subprocess.run(["ps", "-o", "command=", "-p", f.read_text()], capture_output=True, text=True).stdout
    return int(f.read_text()) if {"api": "server.main:app", "worker": "server.worker", "web": "serve.mjs"}[part] in said else None


def start(name: str) -> None:
    env = settings(name)
    environment.check(env)
    migrate(env["DATABASE_URL"])
    for part, (cmd, cwd) in processes(name).items():
        if running(name, part):
            continue
        with (VAR / name / f"{part}.log").open("ab") as log:
            p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        (VAR / name / f"{part}.pid").write_text(str(p.pid))
    time.sleep(4)
    status(name)


def stop(name: str) -> None:
    for part in processes(name):
        if pid := running(name, part):
            os.kill(pid, signal.SIGTERM)
        (VAR / name / f"{part}.pid").unlink(missing_ok=True)


def status(name: str) -> None:
    print(f"{name}  http://localhost:{ENVS[name][2]}  " + "  ".join(f"{p}：{'运行中' if running(name, p) else '没有运行'}" for p in processes(name)))


def reset(name: str) -> None:
    if name != environment.TEST:
        sys.exit("只能重建测试环境")
    db = ENVS[name][0]
    with psycopg.connect(f"{SERVER}/{db}") as c:
        if environment.marked(c) != environment.TEST:
            sys.exit(f"{db} 没有标明是测试环境，不删除")
    stop(name)
    with psycopg.connect(f"{SERVER}/postgres", autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(db)))
    subprocess.run(["rm", "-rf", str(VAR / name / "data")], check=True)
    init(name)
    start(name)


def students(name: str) -> None:
    from scripts import test_students
    test_students.run(settings(name), VAR / name / "accounts.txt")


def answers(name: str) -> None:
    from scripts import test_answers
    test_answers.run(settings(name), VAR / name / "accounts.txt")


def account(name: str) -> None:
    from scripts import accounts
    accounts.run(sys.argv[3:], settings(name))


COMMANDS = {f.__name__: f for f in (init, start, stop, status, reset, students, answers, account)}

if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ENVS or sys.argv[2] not in COMMANDS or (len(sys.argv) > 3 and sys.argv[2] != "account"):
        sys.exit(f"用法：scripts/env <{'|'.join(ENVS)}> <{'|'.join(COMMANDS)}>")
    COMMANDS[sys.argv[2]](sys.argv[1])
