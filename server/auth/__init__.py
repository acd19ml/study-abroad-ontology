"""登录与会话（模块设计 auth.md）。B 类。会话以 PostgreSQL 为准，Redis 缓存 5 分钟。

密码用 argon2 哈希；会话令牌随机生成，库中只存令牌哈希。绝对有效期 12 小时，无操作 2 小时失效（工单 05，用户确认）。
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from server.auth.grants import Forbidden, Grants, GrantsError  # noqa: F401
from server.redis import Store
from server.redis.limits import Counters

ABSOLUTE = timedelta(hours=12)
IDLE = timedelta(hours=2)
CACHED = timedelta(minutes=5)  # 会话缓存多久；最后访问时间也最多这么久写一次
WRONG_LIMIT, LOCKED = 5, timedelta(minutes=15)  # 15 分钟内输错 5 次，锁 15 分钟（Q-290）
ROLES = ("consultant", "operator")
_hasher = PasswordHasher()
_DUMMY = _hasher.hash("no-such-user")  # 账号不存在时也做一次校验，失败耗时一致


@dataclass(frozen=True)
class Subject:
    user_id: str
    login: str
    roles: tuple[str, ...]


def _key(store: Store, h: str) -> str:
    return store.key("session", "roles", h)  # 内容的格式变了就换键，升级前缓存的不再读


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _roles(roles: str | tuple[str, ...]) -> list[str]:
    asked = {roles} if isinstance(roles, str) else set(roles)
    if not asked or not asked <= set(ROLES):
        raise ValueError(f"角色只能是 {ROLES}")
    return [r for r in ROLES if r in asked]


def set_roles(conn, login: str, roles: str | tuple[str, ...], by: str, now: datetime, store: Store) -> None:
    """变更角色：留记录，并撤销这个账号的全部会话，重新登录后按新的角色。by：操作人。"""
    asked = _roles(roles)
    with conn.transaction():
        row = conn.execute("SELECT id, roles FROM app_user WHERE login = %s FOR UPDATE", (login,)).fetchone()
        if row is None:
            raise ValueError(f"没有账号 {login}")
        conn.execute("UPDATE app_user SET roles = %s WHERE id = %s", (asked, row[0]))
        conn.execute("INSERT INTO role_change (user_id, before, after, changed_by, changed_at) VALUES (%s, %s, %s, %s, %s)",
                     (row[0], row[1], asked, by, now))
        ended = conn.execute("UPDATE user_session SET revoked_at = %s WHERE user_id = %s AND revoked_at IS NULL RETURNING token_hash",
                             (now, row[0])).fetchall()
    for (h,) in ended:
        store.delete(_key(store, h))


def create_user(conn, login: str, roles: str | tuple[str, ...], password: str) -> str:
    """roles：一个角色，或几个角色（权限为各角色之和，Q-297）。"""
    asked = _roles(roles)
    return str(conn.execute("INSERT INTO app_user (login, password_hash, roles) VALUES (%s, %s, %s) RETURNING id",
                            (login, _hasher.hash(password), asked)).fetchone()[0])


class Locked(Exception):
    """输错次数过多，暂时不能登录。账号存在与否都一样锁，不透露账号是否存在。"""


def login(conn, name: str, password: str, now: datetime, limits: Counters) -> str | None:
    who = _h(name)
    if limits.count("login-locked", who):
        raise Locked()
    row = conn.execute("SELECT id, password_hash FROM app_user WHERE login = %s", (name,)).fetchone()
    try:
        _hasher.verify(row[1] if row else _DUMMY, password)
        ok = row is not None
    except VerificationError:
        ok = False
    seconds = int(LOCKED.total_seconds())
    if not ok or row is None:
        if limits.add("login", who, seconds) >= WRONG_LIMIT:
            limits.add("login-locked", who, seconds)
            limits.clear("login", who)
        return None
    limits.clear("login", who)
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO user_session (user_id, token_hash, expires_at, last_seen_at) VALUES (%s, %s, %s, %s)",
                 (row[0], _h(token), now + ABSOLUTE, now))
    return token


def resolve(conn, token: str | None, now: datetime, store: Store) -> Subject | None:
    """有效会话的主体。先查缓存，没有再查数据库；顺带更新 last_seen_at，最多每 5 分钟写一次。"""
    if not token:
        return None
    h = _h(token)
    key = _key(store, h)
    hit = store.get(key)
    if hit and hit["at"] <= now.timestamp() < min(hit["at"] + CACHED.total_seconds(), hit["expires_at"]):
        return Subject(**{**hit["subject"], "roles": tuple(hit["subject"]["roles"])})
    row = conn.execute(
        "SELECT u.id, u.login, u.roles, s.expires_at, s.last_seen_at FROM user_session s JOIN app_user u ON u.id = s.user_id"
        " WHERE s.token_hash = %s AND s.revoked_at IS NULL AND s.expires_at > %s AND s.last_seen_at > %s", (h, now, now - IDLE)).fetchone()
    if row is None:
        return None
    if row[4] <= now - CACHED:
        conn.execute("UPDATE user_session SET last_seen_at = %s WHERE token_hash = %s", (now, h))
    s = Subject(str(row[0]), row[1], tuple(row[2]))
    store.set(key, {"subject": asdict(s), "at": now.timestamp(), "expires_at": row[3].timestamp()}, int(CACHED.total_seconds()))
    return s


def logout(conn, token: str | None, now: datetime, store: Store) -> None:
    """先在数据库标记失效，再删缓存；缓存没删掉的，最多再有效 5 分钟。"""
    if token:
        conn.execute("UPDATE user_session SET revoked_at = %s WHERE token_hash = %s", (now, _h(token)))
        store.delete(_key(store, _h(token)))
