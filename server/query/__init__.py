"""查询入口（模块设计 query.md）：业务数据只经这里读取，页面接口和问 AI 的工具共用。B 类。

各模块登记查询的名称、数据范围和读取的表；执行时先确定范围，再调用。没有登记数据范围的，服务拒绝启动。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from server import auth, files, rules
from server.projection import Projection
from server.registration import OPERATOR, OWN, SHARED, By, Of, Registry, RegistryError, Within
from server.scope import NotVisible, Scope

__all__ = ["Context", "NotVisible", "Queries", "Query"]


class ScopeNotApplied(Exception):
    """登记为列表的查询没有把范围加入 SQL：程序错误。"""


@dataclass(frozen=True)
class Query:
    name: str
    scope: Any  # Of、Within、By、SHARED、OWN、OPERATOR
    fn: Callable
    workbench: str | None = None  # 工作台事项的来源名称


class Context:
    """一次查询：连接、当前用户和他的数据范围。"""

    def __init__(self, entry: "Queries", subject, conn, scope: Scope):
        self.entry, self.subject, self.conn, self.scope = entry, subject, conn, scope
        self.p, self.applied = entry.p, False

    def now(self):
        return self.entry.clock()

    def within(self, obj: str, alias: str) -> tuple[str, list]:
        """加入 SQL 的范围条件与参数。"""
        self.applied = True
        return self.scope.where(obj, alias)

    def fact(self, fact_id: str, target, given: dict | None = None) -> str | None:
        """业务事实的取值；口径读到的关联实例也只取范围内的。given：另给的“对象.成员”取值，此时按口径现算。"""
        if given is not None:
            return rules.compute(self.p, fact_id, target, self.conn, given, self.scope)[0].value
        return rules.fact(self.p, fact_id, target, self.conn, scope=self.scope).value

    def visible(self, table: str | None, pk) -> bool:
        """平台记录（任务、草稿）所属的那一行能否看到；没有所属的（如同步官网）是共用的。"""
        if table is None:
            return True
        if table == "stored_file":
            return files.visible(self.conn, self.scope, pk)
        obj = self.p.object_of_table(table)
        return obj is not None and self.scope.visible(self.conn, obj.name, pk)

    def query(self, name: str, **params):
        """执行另一个已登记的查询（可以在别的模块），范围照样检查。"""
        self.applied = True
        return self.entry.run(name, self.subject, self.conn, **params)


class Queries:
    def __init__(self, p: Projection, registry: Registry, clock):
        self.p, self.registry, self.clock = p, registry, clock
        self._queries: dict[str, Query] = {}

    def query(self, name: str, scope=None, workbench: str | None = None):
        """装饰器：登记查询 fn(ctx, **参数)。workbench：它给出工作台事项，值为来源名称。"""
        if scope not in (SHARED, OWN, OPERATOR) and not isinstance(scope, (Of, Within, By)):
            raise RegistryError(f"查询 {name} 没有登记数据范围")
        if name in self._queries:
            raise RegistryError(f"查询 {name} 重复登记")

        def deco(fn):
            self._queries[name] = Query(name, scope, fn, workbench)
            return fn
        return deco

    def all(self) -> dict[str, Query]:
        return dict(self._queries)

    def scope(self, subject) -> Scope:
        return Scope(self.p, self.registry.anchor, subject.user_id)

    def context(self, subject, conn) -> Context:
        return Context(self, subject, conn, self.scope(subject))

    def visible(self, subject, conn, obj: str, pk) -> None:
        """不在范围内（或不存在）时抛 NotVisible；写入平台记录的接口用它。"""
        if not self.scope(subject).visible(conn, obj, pk):
            raise NotVisible()

    def run(self, name: str, subject, conn, **params):
        q = self._queries[name]
        ctx = self.context(subject, conn)
        if q.scope == OPERATOR and subject.role != auth.OPERATOR:
            raise NotVisible()
        if isinstance(q.scope, Of) and not ctx.scope.visible(conn, q.scope.obj, params[q.scope.param]):
            raise NotVisible()
        if isinstance(q.scope, By) and not q.scope.check(ctx, **params):
            raise NotVisible()
        out = q.fn(ctx, **params)
        if isinstance(q.scope, Within) and not ctx.applied:
            raise ScopeNotApplied(name)
        return out

    def workbench(self, subject, conn) -> dict:
        """依次执行各模块登记的事项查询；某一来源失败时标明未取到，不显示成零（web.md 第 3 节）。"""
        items, missing = [], []
        for q in self._queries.values():
            if q.workbench is None:
                continue
            try:
                items += self.run(q.name, subject, conn)
            except Exception:
                missing.append(q.workbench)
        return {"items": items, "missing_sources": missing}
