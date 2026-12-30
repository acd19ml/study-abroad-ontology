"""数据范围（auth.md 第 4 节、Q-278）：一个用户能看到哪些对象。B 类。

数据归属由业务模块登记（Registry.belongs）：某对象的一列是负责它的用户。其他对象沿投影中的到一关系归到它；
走不到的须由业务模块声明为共用（Registry.shares），否则应用不能启动。查询入口、业务活动入口、规则取数、文件和任务都用这一份。
"""
from __future__ import annotations

from dataclasses import dataclass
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


class Closed(Exception):
    """归自己负责，但归属对象已停用（Registry.closes），不给内容。"""

    def __init__(self, name: str | None, how: "Closing"):
        super().__init__(how.state)
        self.name, self.how = name, how


@dataclass(frozen=True)
class Closing:
    """归属对象的 column 列为 value 时，它和归它所有的数据不再日常显示。state、said：告诉负责人的状态和说明。"""
    column: str
    value: str
    state: str
    said: str


WITH, WITHOUT, ONLY = "含停用的", "不含停用的", "只有停用的"


class Scope:
    """everything：不按归属过滤，只在查看时用；修改用缺省的，按归属。
    closing、closed：停用的归属对象怎样限定；不给 closing 的不区分（业务活动入口、后台任务，由业务规则说明原因）。"""
    def __init__(self, p: Projection, anchor: tuple[str, str] | None, user_id: str | None, everything: bool = False,
                 closing: Closing | None = None, closed: str = WITHOUT):
        self.p, self.anchor, self.user_id, self.everything = p, anchor, user_id, everything
        self.closing = closing if closed != WITH else None
        self.only_closed = closed == ONLY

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
        if self.anchor is None or self.shared(obj) or (self.everything and self.closing is None):
            return "true", []
        if obj == self.anchor[0]:
            conds = [] if self.everything else [(f'{alias}."{self.anchor[1]}" = %s', self.user_id)]
            if self.closing:
                conds.append((f'{alias}."{self.closing.column}" {"=" if self.only_closed else "<>"} %s', self.closing.value))
            return " AND ".join(x for x, _ in conds), [v for _, v in conds]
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

    def under(self, conn, pk) -> dict[str, list]:
        """归属对象的一个实例，和归它所有的全部数据：{表: [主键]}。"""
        assert self.anchor is not None
        out: dict[str, list] = {self.anchor[0]: [pk]}
        todo = dict(self._next)
        while todo:
            for obj in [o for o, (parent, _) in todo.items() if parent in out]:
                parent, column = todo.pop(obj)
                out[obj] = [r[0] for r in conn.execute(f'SELECT id FROM "{self.p.object(obj).table}" WHERE "{column}" = ANY(%s)', (out[parent],))]
        return {self.p.object(o).table: pks for o, pks in out.items()}

    def owner_of(self, conn, obj: str, pk) -> tuple[str, object]:
        """这个实例归哪个归属对象所有；须已确认存在。"""
        assert self.anchor is not None
        while obj != self.anchor[0]:
            parent, column = self._next[obj]
            pk = conn.execute(f'SELECT "{column}" FROM "{self.p.object(obj).table}" WHERE id = %s', (pk,)).fetchone()[0]
            obj = parent
        return obj, pk
