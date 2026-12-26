"""登录与会话（模块设计 auth.md）。B 类。会话以 PostgreSQL 为准，Redis 缓存 5 分钟。

密码用 argon2 哈希；会话令牌随机生成，库中只存令牌哈希。绝对有效期 12 小时，无操作 2 小时失效（工单 05，用户确认）。
"""
from __future__ import annotations

import hashlib
import secrets
from contextlib import contextmanager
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


def _roles(roles: str | tuple[str, ...], grants: Grants | None) -> list[str]:
    """按授权表核对，并取它的次序。"""
    known = list((grants or Grants.load()).roles)
    asked = {roles} if isinstance(roles, str) else set(roles)
    if not asked or not asked <= set(known):
        raise ValueError(f"没有角色 {'、'.join(sorted(asked - set(known))) or '（空）'}；可用的角色：{'、'.join(known)}")
    return [r for r in known if r in asked]


@contextmanager
def _changing(conn, login: str, action: str, by: str, now: datetime, store: Store | None):
    """一次账号变更：锁住账号，由调用方修改，留记录；给了 store 的，撤销它的全部会话。同一事务，提交后再删会话缓存。
    给调用方 (账号 id, 现有角色, 是否停用, 变更后的角色列表)，最后一项由变更角色的填写。"""
    ended = []
    with conn.transaction():
        row = conn.execute("SELECT id, roles, disabled_at IS NOT NULL FROM app_user WHERE login = %s FOR UPDATE", (login,)).fetchone()
        if row is None:
            raise ValueError(f"没有账号 {login}")
        after: list[str] = []
        yield (*row, after)
        conn.execute("INSERT INTO account_change (user_id, action, before, after, changed_by, changed_at) VALUES (%s, %s, %s, %s, %s, %s)",
                     (row[0], action, row[1] if after else None, after or None, by, now))
        if store is not None:
            ended = conn.execute("UPDATE user_session SET revoked_at = %s WHERE user_id = %s AND revoked_at IS NULL RETURNING token_hash",
                                 (now, row[0])).fetchall()
    for (h,) in ended:
        store.delete(_key(store, h))  # type: ignore[union-attr]


def set_roles(conn, login: str, roles: str | tuple[str, ...], by: str, now: datetime, store: Store, grants: Grants | None = None) -> None:
    """变更角色：重新登录后按新的角色。by：操作人，下同。"""
    asked = _roles(roles, grants)
    with _changing(conn, login, "roles", by, now, store) as (uid, _, _, after):
        conn.execute("UPDATE app_user SET roles = %s WHERE id = %s", (asked, uid))
        after += asked


def disable(conn, login: str, by: str, now: datetime, store: Store) -> None:
    """停用：不能登录，发起的后台任务不再执行；账号、数据和负责关系都保留。"""
    with _changing(conn, login, "disable", by, now, store) as (uid, _, off, _):
        if off:
            raise ValueError(f"账号 {login} 已经停用")
        conn.execute("UPDATE app_user SET disabled_at = %s WHERE id = %s", (now, uid))


def enable(conn, login: str, by: str, now: datetime) -> None:
    with _changing(conn, login, "enable", by, now, None) as (uid, _, off, _):
        if not off:
            raise ValueError(f"账号 {login} 没有停用")
        conn.execute("UPDATE app_user SET disabled_at = NULL WHERE id = %s", (uid,))


def reset_password(conn, login: str, password: str, by: str, now: datetime, store: Store) -> None:
    with _changing(conn, login, "reset_password", by, now, store) as (uid, _, _, _):
        conn.execute("UPDATE app_user SET password_hash = %s WHERE id = %s", (_hasher.hash(password), uid))


def create_user(conn, login: str, roles: str | tuple[str, ...], password: str, grants: Grants | None = None) -> str:
    """roles：一个角色，或几个角色（权限为各角色之和，Q-297）。grants：缺省取配置中的授权表。"""
    asked = _roles(roles, grants)
    return str(conn.execute("INSERT INTO app_user (login, password_hash, roles) VALUES (%s, %s, %s) RETURNING id",
                            (login, _hasher.hash(password), asked)).fetchone()[0])


def provide_user(conn, login: str, role: str, password: str) -> None:
    """测试与门禁用：没有这个账号就建立，有就换密码。"""
    if conn.execute("UPDATE app_user SET password_hash = %s WHERE login = %s", (_hasher.hash(password), login)).rowcount == 0:
        create_user(conn, login, role, password)


class Locked(Exception):
    """输错次数过多，暂时不能登录。账号存在与否都一样锁，不透露账号是否存在。"""


def login(conn, name: str, password: str, now: datetime, limits: Counters) -> str | None:
    who = _h(name)
    if limits.count("login-locked", who):
        raise Locked()
    row = conn.execute("SELECT id, password_hash, disabled_at IS NULL FROM app_user WHERE login = %s", (name,)).fetchone()
    try:
        _hasher.verify(row[1] if row else _DUMMY, password)
        ok = row is not None and row[2]  # 停用的与密码错误结果相同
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
        " WHERE s.token_hash = %s AND u.disabled_at IS NULL AND s.revoked_at IS NULL AND s.expires_at > %s AND s.last_seen_at > %s", (h, now, now - IDLE)).fetchone()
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
