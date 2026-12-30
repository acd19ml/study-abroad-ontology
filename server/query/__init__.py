"""查询入口（模块设计 query.md）：业务数据只经这里读取，页面接口和问 AI 的工具共用。B 类。

各模块登记查询的名称、数据范围和读取的表；执行时先确定范围，再调用。没有登记数据范围的，服务拒绝启动。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from server import auth, files, rules, views
from server.projection import Projection
from server.query.instances import Instances
from server.registration import OWN, SHARED, By, Of, Registry, RegistryError, Within
from server.scope import WITH, WITHOUT, Closed, NotVisible, NotYours, Scope

__all__ = ["Closed", "Context", "NotVisible", "Queries", "Query"]


WORKBENCH = "workbench_items"  # 汇总工作台事项的接口


def _workbench(ctx, args):
    """同一类别的排在一起。"""
    out = ctx.entry.workbench(ctx.subject, ctx.conn)
    items = sorted(out["items"], key=lambda x: x["name"])
    return views.Listing(items, lambda x: {
        "类别": x["name"], "对象": x["about"] and ctx.at.ref_or_none(*x["about"]),
        "说明": x["note"] if x["about"] else f"{x['title']}：{x['note']}", "发生时间": x["at"]},
        {"没有取到的来源": out["missing_sources"]} if out["missing_sources"] else {})


class ScopeNotApplied(Exception):
    """登记为列表的查询没有把范围加入 SQL：程序错误。"""


@dataclass(frozen=True)
class Query:
    name: str
    scope: Any  # Of、Within、By、SHARED、OWN
    fn: Callable
    workbench: str | None = None  # 工作台事项的来源名称


class Context:
    """一次查询：连接、当前用户和他的数据范围。own：只看自己负责的，由它执行的其他查询也一样。
    closed：含不含停用的（query.md 2.1）；page：由页面发起，有权限的可以打开停用的单个对象。"""

    def __init__(self, entry: "Queries", subject, conn, own: bool = False, closed: str = WITHOUT, page: bool = False):
        scope = entry.scope(subject, own, closed)
        self.own, self.closed, self.page = own, closed, page
        self.entry, self.subject, self.conn, self.scope = entry, subject, conn, scope
        self.p, self.applied = entry.p, False
        self.at = Instances(entry.p, scope, conn, entry.registry.naming)

    def now(self):
        return self.entry.clock()

    def within(self, obj: str, alias: str, mine: bool = False) -> tuple[str, list]:
        """加入 SQL 的范围条件与参数。mine：只取自己负责的。"""
        self.applied = True
        return (self.entry.scope(self.subject, own=True) if mine else self.scope).where(obj, alias)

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
            return self.file(pk)
        obj = self.p.object_of_table(table)
        return obj is not None and self.reads(obj.name) and self.scope.visible(self.conn, obj.name, pk)

    def reads(self, obj: str) -> bool:
        """当前用户有没有这类对象的查看权限。"""
        return self.entry.grants.allows(self.subject.roles, self.entry.grants.objects.get(obj))

    def require(self, obj: str) -> None:
        self.entry.grants.require(self.subject, self.entry.grants.objects.get(obj), obj)

    def mine(self, obj: str, pk) -> bool:
        """这个实例归不归当前用户负责；归他负责、没有停用的才能修改。共用的都算。"""
        return self.entry.scope(self.subject, own=True).visible(self.conn, obj, pk)

    def may(self, activity_id: str) -> bool:
        """当前用户有没有执行这个业务活动的权限。"""
        return self.entry.grants.allows(self.subject.roles, self.entry.grants.activity(activity_id))

    def can(self, name: str) -> bool:
        """当前用户能不能用这个已登记的查询。汇总几种资源时先问它：没有权限的部分省去，不拒绝整个查询（auth.md 3.4）。"""
        return self.entry.grants.allows(self.subject.roles, self.entry.grants.queries.get(name))

    def file(self, pk) -> bool:
        """能否看到这个文件：关联了业务数据的，还要有该数据的查看权限。"""
        return files.visible(self.conn, self.scope, pk, self.reads)

    def one(self, obj: str, text: str) -> str:
        """按 id 或名称找到唯一的一个；没有的、有几个的结束本次查询，给出原因。"""
        found = self.at.find(obj, text)
        if not found:
            self.tell_closed(obj, text)
        return self.only(obj, found, {obj: text})

    def tell_closed(self, obj: str, text: str) -> None:
        """按 id 或名称没有找到时：是自己负责而停用的，抛 Closed 如实说明。"""
        if self.closed == WITHOUT and (mine := self.entry.context(self.subject, self.conn, own=True, closed=WITH).at.find(obj, text)):
            self.entry.stop_closed(self.subject, self.conn, obj, mine[0])

    def only(self, obj: str, pks: list, conditions: dict) -> str:
        if not pks:
            raise views.absent(conditions)
        if len(pks) > 1:
            raise views.several([self.at.ref(obj, pk) for pk in pks])
        return str(pks[0])

    def released(self, activity_id: str) -> bool:
        return activity_id in self.entry.registry.ids()

    def query(self, name: str, /, **params):
        """执行另一个已登记的查询（可以在别的模块），权限和范围照样检查。"""
        self.applied = True
        return self.entry._run(name, self.subject, self.conn, self.own, params, self.page, self.closed)


class Queries:
    def __init__(self, p: Projection, registry: Registry, clock):
        self.p, self.registry, self.clock = p, registry, clock
        self.grants: auth.Grants = registry.grants
        self._queries: dict[str, Query] = {}
        self._views: dict[str, views.View] = {}
        self._components: dict[str, views.Component] = {}
        self._tools = {t["id"].rpartition(".")[2]: t for t in p.tools()}
        if WORKBENCH in self._tools:  # 事项由各模块登记，汇总在这里，所以视图也在这里
            self.view(WORKBENCH, views.params(), ("类别", "对象", "说明", "发生时间", "没有取到的来源"))(_workbench)

    def query(self, name: str, scope=None, workbench: str | None = None):
        """装饰器：登记查询 fn(ctx, **参数)。workbench：它给出工作台事项，值为来源名称。"""
        if scope not in (SHARED, OWN) and not isinstance(scope, (Of, Within, By)):
            raise RegistryError(f"查询 {name} 没有登记数据范围")
        if name in self._queries:
            raise RegistryError(f"查询 {name} 重复登记")

        def deco(fn):
            self._queries[name] = Query(name, scope, fn, workbench)
            return fn
        return deco

    def view(self, operation: str, schema: dict, returns: tuple, *, maps: dict | None = None, own: tuple = (), parts=None):
        """装饰器：登记预定义查询给大模型的一面 fn(ctx, 参数)。operation：同名的查询接口，也是逻辑工具编号的最后一段。"""
        if operation not in self._tools:
            raise RegistryError(f"模型中没有查询 {operation} 对应的逻辑工具")

        def deco(fn):
            v = views.View(self._tools[operation], operation, schema, returns, maps or {}, own, fn, parts)
            self._views[v.name] = v
            return fn
        return deco

    def choices(self, operation: str, need: str) -> list[str]:
        """模型中这项所需信息的取值，按模型的次序。"""
        return next(n["values"] for n in self._tools[operation]["needs"] if n["name"] == need)

    def component(self, name: str, key: str, takes: dict, objects: tuple, required: tuple = (), filters: dict | None = None):
        """装饰器：登记对话中能显示的业务组件 fn(ctx, 参数) -> (组件的数据, 摘要)。"""
        def deco(fn):
            self._components[name] = views.Component(name, key, takes, required, objects, fn, filters or {})
            return fn
        return deco

    def catalogue(self) -> dict[str, views.View]:
        return dict(self._views)

    def components(self) -> dict[str, views.Component]:
        return dict(self._components)

    def answer(self, name: str, args: dict, subject, conn) -> dict:
        """以业务名称执行一个预定义查询（agent-tools.md 第 5 节的统一结构）。范围由它用到的查询检查。"""
        return views.answer(self._views[name], self.context(subject, conn), args)

    def all(self) -> dict[str, Query]:
        return dict(self._queries)

    def scope(self, subject, own: bool = False, closed: str = WITHOUT) -> Scope:
        """查看的范围；own：修改时和只列自己负责的查询用它，始终按归属。closed：缺省不含停用的。"""
        return Scope(self.p, self.registry.anchor, subject.user_id, everything=not own and self.grants.sees_all(subject.roles),
                     closing=self.registry.closing, closed=closed)

    def context(self, subject, conn, own: bool = False, closed: str = WITHOUT, page: bool = False) -> Context:
        return Context(self, subject, conn, own, closed, page)

    def writable(self, subject, conn, obj: str, pk) -> None:
        """写入平台记录的接口用它：不存在或看不到的抛 NotVisible，看得到而归别人负责的抛 NotYours。停用的照常通过，由业务规则拦下并说明。"""
        if not self.scope(subject, own=True, closed=WITH).visible(conn, obj, pk):
            raise NotYours() if self.scope(subject, closed=self._opens(subject)).visible(conn, obj, pk) else NotVisible()

    def _opens(self, subject) -> str:
        return WITH if self.grants.sees_closed(subject.roles) else WITHOUT

    def stop_closed(self, subject, conn, obj: str, pk) -> None:
        """这个实例因为停用才看不到，而且归当前用户负责：抛 Closed，带归属对象的名称。"""
        mine = self.scope(subject, own=True, closed=WITH)
        if self.registry.closing is None or not mine.visible(conn, obj, pk) or self.scope(subject, own=True).visible(conn, obj, pk):
            return
        at, anchor = Instances(self.p, mine, conn, self.registry.naming), mine.owner_of(conn, obj, pk)
        raise Closed(at.ref(*anchor).get("名称"), self.registry.closing)

    def run(self, name: str, subject, conn, /, **params):
        """页面的查询。"""
        return self._run(name, subject, conn, False, params, page=True)

    def own(self, name: str, subject, conn, /, **params):
        """为修改而读：只在自己负责的范围内；看得到而归别人负责的抛 NotYours。"""
        try:
            return self._run(name, subject, conn, True, params, page=True)
        except NotVisible:
            self.run(name, subject, conn, **params)
            raise NotYours() from None

    def _run(self, name: str, subject, conn, own: bool, params: dict, page: bool = False, closed: str = WITHOUT):
        q = self._queries[name]
        single = isinstance(q.scope, (Of, By)) or isinstance(q.scope, Within) and q.scope.of is not None and params.get(q.scope.of) is not None
        if page and single:  # 打开单个对象，或列出一个归属对象名下的：有权限的可以看停用的
            closed = self._opens(subject)
        ctx = self.context(subject, conn, own or q.workbench is not None or (isinstance(q.scope, Within) and q.scope.own), closed, page)
        self.grants.require(subject, self.grants.queries.get(name), name)
        if isinstance(q.scope, Of) and not ctx.scope.visible(conn, q.scope.obj, params[q.scope.param]):
            self.stop_closed(subject, conn, q.scope.obj, params[q.scope.param])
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
            if q.workbench is None or not self.grants.allows(subject.roles, self.grants.queries.get(q.name)):
                continue
            try:
                items += self.run(q.name, subject, conn)
            except auth.Forbidden:  # 要用到的另一种资源没有权限：没有这类事项，不算没取到
                continue
            except Exception:
                missing.append(q.workbench)
        return {"items": items, "missing_sources": missing}
