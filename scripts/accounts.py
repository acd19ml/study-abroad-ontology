"""账号管理（auth.md 第 7 节）：建账号、变更角色、停用、恢复、重置密码。除建账号外都留变更记录。

密码在终端输入，不落进仓库或命令历史。变更角色、停用、重置密码后，这个账号须重新登录。
"""
from __future__ import annotations

import getpass
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import auth  # noqa: E402
from server.db.migrate import migrate, missing  # noqa: E402
from server.redis import Store  # noqa: E402

LOCAL = "postgresql://apply:apply-local@127.0.0.1:54329/apply"
USAGE = """用法：
  create <登录名> <角色[,角色]>
  roles <登录名> <角色[,角色]>
  disable|enable|reset-password <登录名>"""


def _password() -> str:
    pw = getpass.getpass("密码：")
    if len(pw) < 12 or pw != getpass.getpass("再输一次："):
        raise ValueError("两次不一致，或少于 12 位")
    return pw


def run(args: list[str], env: dict) -> None:
    """env：DATABASE_URL、REDIS_URL 所在的环境变量。"""
    if len(args) != (3 if args[:1] in (["create"], ["roles"]) else 2) or args[0] not in ("create", "roles", "disable", "enable", "reset-password"):
        sys.exit(USAGE)
    action, login, *roles = args
    asked = tuple(roles[0].split(",")) if roles else ()
    os.environ.update({k: v for k, v in env.items() if k == "REDIS_URL"})
    url, by, now = env.get("DATABASE_URL", LOCAL), getpass.getuser(), datetime.now(timezone.utc)
    store = Store.from_env(url)
    with psycopg.connect(url) as c:
        behind = missing(c)
    if behind:  # 生产环境的程序账号不能改表，迁移由发布完成
        migrate(url)
    try:
        with psycopg.connect(url, autocommit=True) as c:
            if action == "create":
                auth.create_user(c, login, asked, _password())
                said = f"已建账号，角色为 {roles[0]}"
            elif action == "roles":
                auth.set_roles(c, login, asked, by, now, store)
                said = f"角色改为 {roles[0]}，须重新登录"
            elif action == "disable":
                auth.disable(c, login, by, now, store)
                said = "已停用，数据和负责关系保留"
            elif action == "enable":
                auth.enable(c, login, by, now)
                said = "已恢复"
            else:
                auth.reset_password(c, login, _password(), by, now, store)
                said = "密码已重置，须重新登录"
    except psycopg.errors.UniqueViolation:
        sys.exit(f"账号 {login} 已经存在")
    except ValueError as e:
        sys.exit(str(e))
    print(f"{login}：{said}")
    if action in ("roles", "disable", "reset-password") and not os.environ.get("REDIS_URL"):
        print("没有设置 REDIS_URL，会话缓存没有清除：已登录的页面最多 5 分钟后失效")


if __name__ == "__main__":
    run(sys.argv[1:], dict(os.environ))
