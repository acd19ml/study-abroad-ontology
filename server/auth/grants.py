"""授权表（模块设计 auth.md 第 3、5、7 节）：角色拥有哪些权限，接口、查询、对象和业务活动各需要哪个权限。

内容写在 config/permissions.yaml。接口层、业务活动入口、查询入口都用这一份；没有写明的一律不允许。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config" / "permissions.yaml"
log = logging.getLogger("server.access")


class GrantsError(Exception):
    """授权表自相矛盾，或有接口、查询、对象、活动没有写明权限。"""


class Forbidden(Exception):
    """缺少权限。permission 为空：这一项没有授权给任何人。"""

    def __init__(self, permission: str | None = None):
        super().__init__(permission or "没有授权")
        self.permission = permission


def _index(raw: dict, key: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for code, p in raw["permissions"].items():
        for x in p.get(key) or []:
            if x in out:
                raise GrantsError(f"{x} 对应了两个权限：{out[x]}、{code}")
            out[x] = code
    return out


@dataclass(frozen=True)
class Grants:
    names: dict[str, str]  # 权限编号 -> 名称
    roles: dict[str, frozenset[str]]
    interfaces: dict[str, str]  # 接口的 operationId -> 权限编号，下同
    queries: dict[str, str]
    objects: dict[str, str]
    open: frozenset[str] = field(default_factory=frozenset)  # 不需要权限的接口
    system: frozenset[str] = field(default_factory=frozenset)  # 后台进程可以执行的业务活动
    everything: frozenset[str] = field(default_factory=frozenset)  # 有其中一项的，查看时不按归属过滤
    closed: frozenset[str] = field(default_factory=frozenset)  # 有其中一项的，可以查看停用的
    anyone: dict[str, str] = field(default_factory=dict)  # 接口的 operationId -> 不按归属也能执行它所需的权限

    @classmethod
    def load(cls, path: Path = CONFIG) -> "Grants":
        return cls.of(yaml.safe_load(path.read_text(encoding="utf-8")))

    @classmethod
    def of(cls, raw: dict) -> "Grants":
        names = {code: p["name"] for code, p in raw["permissions"].items()}
        roles = {r: frozenset(x["permissions"]) for r, x in raw["roles"].items()}
        given = frozenset().union(*roles.values())
        if unknown := sorted(given - names.keys()):
            raise GrantsError(f"角色拥有不存在的权限：{unknown}")
        if unused := sorted(names.keys() - given):
            raise GrantsError(f"没有角色拥有的权限：{unused}")
        g = cls(names, roles, _index(raw, "interfaces"), _index(raw, "queries"), _index(raw, "objects"),
                frozenset(raw["public"]) | frozenset(raw["signed_in"]), frozenset(raw["system"]),
                frozenset(code for code, p in raw["permissions"].items() if p.get("all_data")),
                frozenset(code for code, p in raw["permissions"].items() if p.get("closed_data")), _index(raw, "any_owner"))
        if lost := sorted(g.anyone.keys() - g.interfaces.keys()):
            raise GrantsError(f"any_owner 中的接口没有写明权限：{lost}")
        if both := sorted(g.open & g.interfaces.keys()):
            raise GrantsError(f"接口既写了权限，又列为不需要权限：{both}")
        return g

    def allows(self, roles: Iterable[str], permission: str | None) -> bool:
        return permission is not None and any(permission in self.roles.get(r, ()) for r in roles)

    def sees_all(self, roles: Iterable[str]) -> bool:
        """查看时是否不按归属过滤（auth.md 第 4 节）。只用于读，写入始终按归属。"""
        roles = tuple(roles)
        return any(self.allows(roles, p) for p in self.everything)

    def sees_closed(self, roles: Iterable[str]) -> bool:
        """能否查看停用的归属对象和归它所有的数据（auth.md 第 4 节）。"""
        roles = tuple(roles)
        return any(self.allows(roles, p) for p in self.closed)

    def any_owner(self, roles: Iterable[str], activity_id: str) -> bool:
        """执行这个业务活动是否不限于自己负责的（auth.md 第 4 节）。"""
        return self.allows(roles, self.anyone.get(activity_id.rpartition(".")[2]))

    def permissions(self, roles: Iterable[str]) -> list[str]:
        """按授权表中的次序。"""
        roles = tuple(roles)
        return [p for p in self.names if self.allows(roles, p)]

    def role_for(self, roles: Iterable[str], permission: str | None) -> str:
        """凭哪个角色做这件事，记入运行记录；都没有这个权限时抛 Forbidden。"""
        for r in roles:
            if self.allows((r,), permission):
                return r
        raise Forbidden(permission)

    def require(self, subject, permission: str | None, where: str) -> None:
        """没有权限时写一条日志再抛 Forbidden；日志不含业务数据。"""
        if not self.allows(subject.roles, permission):
            log.warning("缺少权限 user=%s permission=%s where=%s", subject.user_id, permission, where, extra={"permission": permission})
            raise Forbidden(permission)

    def activity(self, activity_id: str) -> str | None:
        """人执行这个业务活动所需的权限；只由后台执行的为空。接口的 operationId 是活动编号的最后一段。"""
        return self.interfaces.get(activity_id.rpartition(".")[2])

    def check(self, interfaces: Iterable[str] = (), queries: Iterable[str] = (), objects: Iterable[str] = (), activities: Iterable[str] = ()) -> None:
        """启动核对：没有写明权限的，拒绝启动。"""
        gaps = {"接口": set(interfaces) - self.interfaces.keys() - self.open, "查询": set(queries) - self.queries.keys(),
                "业务对象": set(objects) - self.objects.keys(),
                "业务活动": {a for a in activities if self.activity(a) is None and a not in self.system}}
        if said := [f"{k} {sorted(v)}" for k, v in gaps.items() if v]:
            raise GrantsError("没有写明权限：" + "；".join(said))

    def unused(self, interfaces: Iterable[str], queries: Iterable[str], objects: Iterable[str], activities: Iterable[str]) -> list[str]:
        """授权表中写了、系统中已没有的（合入检查）。"""
        return sorted((self.interfaces.keys() | self.open) - set(interfaces)) + sorted(self.queries.keys() - set(queries)) \
            + sorted(self.objects.keys() - set(objects)) + sorted(self.system - set(activities))
