"""数据范围（auth.md 第 4 节、Q-278）：一个用户能看到哪些对象。B 类。

数据归属由业务模块登记（Registry.belongs）：某对象的一列是负责它的用户。其他对象沿投影中的到一关系归到它；
走不到的须由业务模块声明为共用（Registry.shares），否则应用不能启动。查询入口、业务活动入口、规则取数、文件和任务都用这一份。
"""
from __future__ import annotations

from functools import cached_property

import psycopg

from server.projection import Projection


def undeclared(p: Projection, anchor: tuple[str, str], shared: set[str]) -> list[str]:
    """归属不明的对象：没有归属又没有声明共用，或两者都有；以及声明了不存在的对象。"""
    free = {o for o in p.objects() if Scope(p, anchor, None).shared(o)}
    return sorted(free ^ shared)


class NotVisible(Exception):
    """不在数据范围内的对象与不存在的对象，对外给出相同结果。"""


class NotYours(Exception):
    """看得到，但归别人负责，不能修改。"""


class Scope:
    """everything：不按归属过滤，只在查看时用；修改用缺省的，按归属。"""
    def __init__(self, p: Projection, anchor: tuple[str, str] | None, user_id: str | None, everything: bool = False):
        self.p, self.anchor, self.user_id, self.everything = p, anchor, user_id, everything

    @cached_property
    def _next(self) -> dict[str, tuple[str, str]]:
        """对象 -> (下一个对象, 本表外键列)：到归属对象最短的一条，长度相同时先走组合关系。"""
        out: dict[str, tuple[str, str]] = {}
        level = {self.anchor[0]} if self.anchor else set()
        seen = set(level)
        while level:
            found = {}
            for name, o in self.p.objects().items():
                if name in seen:
                    continue
                ways = [(r.object, r.column) for r in o.relations.values() if not r.many and not r.inverse and r.object in level]
                if ways:
                    found[name] = o.owner if o.owner in ways else ways[0]
            out |= found
            level = set(found)
            seen |= level
        return out

    def shared(self, obj: str) -> bool:
        return self.anchor is None or (obj != self.anchor[0] and obj not in self._next)

    def where(self, obj: str, alias: str) -> tuple[str, list]:
        """限定 obj 的行的 SQL 条件与参数；alias 是它的表在查询中的别名。共用的对象不限定。"""
        if self.anchor is None or self.everything or self.shared(obj):
            return "true", []
        if obj == self.anchor[0]:
            return f'{alias}."{self.anchor[1]}" = %s', [self.user_id]
        other, column = self._next[obj]
        inner, args = self.where(other, f"{alias}_")
        return f'{alias}."{column}" IN (SELECT {alias}_.id FROM "{self.p.object(other).table}" {alias}_ WHERE {inner})', args

    def visible(self, conn, obj: str, pk) -> bool:
        """这个实例存在且在范围内。"""
        cond, args = self.where(obj, "x")
        try:
            with conn.transaction():
                return conn.execute(f'SELECT 1 FROM "{self.p.object(obj).table}" x WHERE x.id = %s AND {cond}', [pk, *args]).fetchone() is not None
        except psycopg.errors.InvalidTextRepresentation:  # 不是编号
            return False
