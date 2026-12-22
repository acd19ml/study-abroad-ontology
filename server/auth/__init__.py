"""登录与会话（模块设计 auth.md）。B 类。

密码用 argon2 哈希；会话令牌随机生成，库中只存令牌哈希。绝对有效期 12 小时，无操作 2 小时失效（工单 05，用户确认）。
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

ABSOLUTE = timedelta(hours=12)
IDLE = timedelta(hours=2)
OPERATOR = "operator"
ROLES = ("consultant", OPERATOR)
_hasher = PasswordHasher()
_DUMMY = _hasher.hash("no-such-user")  # 账号不存在时也做一次校验，失败耗时一致


@dataclass(frozen=True)
class Subject:
    user_id: str
    login: str
    role: str


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(conn, login: str, role: str, password: str) -> str:
    if role not in ROLES:
        raise ValueError(f"角色只能是 {ROLES}")
    return str(conn.execute("INSERT INTO app_user (login, password_hash, role) VALUES (%s, %s, %s) RETURNING id",
                            (login, _hasher.hash(password), role)).fetchone()[0])


def login(conn, name: str, password: str, now: datetime) -> str | None:
    row = conn.execute("SELECT id, password_hash FROM app_user WHERE login = %s", (name,)).fetchone()
    try:
        _hasher.verify(row[1] if row else _DUMMY, password)
    except VerificationError:
        return None
    if row is None:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO user_session (user_id, token_hash, expires_at, last_seen_at) VALUES (%s, %s, %s, %s)",
                 (row[0], _h(token), now + ABSOLUTE, now))
    return token


def resolve(conn, token: str | None, now: datetime) -> Subject | None:
    """有效会话的主体；同时刷新 last_seen_at。"""
    if not token:
        return None
    row = conn.execute(
        "UPDATE user_session s SET last_seen_at = %(now)s FROM app_user u"
        " WHERE s.user_id = u.id AND s.token_hash = %(h)s AND s.revoked_at IS NULL"
        "   AND s.expires_at > %(now)s AND s.last_seen_at > %(idle)s"
        " RETURNING u.id, u.login, u.role",
        {"h": _h(token), "now": now, "idle": now - IDLE}).fetchone()
    return Subject(str(row[0]), row[1], row[2]) if row else None


def logout(conn, token: str | None, now: datetime) -> None:
    if token:
        conn.execute("UPDATE user_session SET revoked_at = %s WHERE token_hash = %s", (now, _h(token)))
