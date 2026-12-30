"""业务模块向应用层登记时用的类型：业务活动的处理函数与写入、扩展点、查询的数据范围。B 类。

业务模块只引用这里，不引用业务活动入口和查询入口；两个入口按登记的编号调用业务模块。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from server.projection import Projection
from server.scope import Closing

Actor = tuple[str | None, str]  # (用户 ID, 角色)；系统执行时为 (None, "system")


@dataclass(frozen=True)
class ActivityRequest:
    activity_id: str
    target: tuple[str, object] | None  # (对象名称, 主键)：前置条件所指的实例；新建类为所属实例，没有前置条件的可为 None
    inputs: dict
    actor: Actor
    via: str  # page / control / policy / schedule
    run_id: str | None = None
    initiator: str | None = None  # 用户发起、后台执行的：发起的用户，数据范围按他


@dataclass(frozen=True)
class Row:
    table: str
    pk: object | None  # None 表示插入
    values: dict  # 列 -> 值
    item: tuple | None = None  # ((对象名称, 主键), 项)：这一行写的是该实例的哪一项，逐项约束据此判断（Q-232）


@dataclass
class Writes:
    rows: list[Row] = field(default_factory=list)
    removes: list[tuple] = field(default_factory=list)  # (表, 主键)：逐个移除的组合成员；不提供按集合清空（Q-215）
    events: list[str] | None = None  # 实际发生的事件，缺省为活动产生的全部事件
    payload: dict = field(default_factory=dict)  # 事件内容；事件没有所属实例时作为策略任务的输入（Q-233）


@dataclass(frozen=True)
class HandlerContext:
    request: ActivityRequest
    conn: object
    projection: Projection
    registry: "Registry | None" = None
    gathered: object = None  # 取数步骤的结果（Registry.gathers）；没有登记取数的为空

    def extension(self, ext_id: str) -> Callable[[dict], dict]:
        """取扩展点的实现（Q-236）：只能取服务本活动的扩展点；输入输出用模型的对象和成员名称。"""
        spec = self.projection.extension(ext_id)
        if self.request.activity_id not in spec.serves:
            raise ScopeError(f"{ext_id} 不服务 {self.request.activity_id}")
        fn = self.registry.extension(ext_id) if self.registry else None
        if fn is None:
            raise RegistryError(f"扩展点 {ext_id} 没有登记实现")
        return fn


class InputError(Exception):
    """输入不完整或格式不对（表单校验，不是业务规则）：接口返回 422，运行记录记为拦下。"""


class RegistryError(Exception):
    """启动核对不通过：程序错误。"""


class ScopeError(Exception):
    """处理函数写了活动后置结果以外的列：程序错误，不是业务拦截。"""


COMPUTE, ADAPTER, MODEL = "计算", "外部适配", "大模型调用"  # 扩展点的实现方式


class Registry:
    def __init__(self):
        self._handlers: dict[str, Callable] = {}
        self._splitters: dict[str, Callable] = {}
        self._extensions: dict[str, Callable] = {}
        self._gatherers: dict[str, Callable] = {}
        self.anchor: tuple[str, str] | None = None  # (对象名称, 列)：数据归谁
        self.closing: Closing | None = None  # 归属对象怎样算停用
        self.shared: set[str] = set()  # 声明为共用的对象
        self.forgotten: list[Callable] = []  # 删除归属对象时各模块的清理函数
        self.grants: Any = None  # 授权表（server.auth.grants.Grants）
        self.naming: dict[str, Callable] = {}  # 对象名称 -> fn(连接, 行, 是否查看全部) -> 显示的名称
        self.hidden: list[tuple[Callable, Callable]] = []  # 用代号代替的名称（server/mask.py）

    def belongs(self, obj: str, column: str) -> None:
        """登记数据归属：obj 的 column 列是负责它的用户；能沿到一关系走到 obj 的对象随它归属（Q-278），其余的须用 shares 声明。"""
        self.anchor = (obj, column)

    def closes(self, column: str, value: str, state: str, said: str) -> None:
        """登记归属对象的 column 列为 value 时算停用（query.md 2.1）：缺省查不到；负责人问起时答 state 和 said。"""
        self.closing = Closing(column, value, state, said)

    def forgets(self, fn: Callable) -> None:
        """登记删除归属对象时的清理 fn(连接, {表: [主键]})：在删除业务数据之前、同一事务内调用，参数是将删除的全部对象。
        要等业务数据删掉才能做的，返回一个函数，删除后调用。"""
        self.forgotten.append(fn)

    def shares(self, *objs: str) -> None:
        """声明共用的对象：不属于某个用户，有权限就能看。没有归属又没有声明的，应用不能启动（Q-298）。"""
        self.shared |= set(objs)

    def names(self, obj: str, fn: Callable) -> None:
        """登记 obj 的实例怎样显示名称 fn(连接, 行, 是否查看全部)；没有登记的按模型中的标识起名称。"""
        self.naming[obj] = fn

    def hides(self, fn: Callable, seen: Callable) -> None:
        """登记发给大模型前和观测台显示时用代号代替的名称（数据保护设计第 3、4 节）：fn(连接) -> {名称: 代号}，名称可以是（姓，名）两部分；
        seen(连接, 数据范围) -> {代号: 名称}，只含范围内的，回答显示给提问人时用。"""
        self.hidden.append((fn, seen))

    def hidden_names(self, conn) -> dict:
        """全部登记的 名称 -> 代号。"""
        return {name: code for fn, _ in self.hidden for name, code in fn(conn).items()}

    def provides(self, ext_id, way: str):
        """装饰器：登记扩展点的实现 fn(输入) -> 输出（Q-236）。way：实现方式，决定怎样测试（implementation.md 第 5 节）。"""
        if way not in (COMPUTE, ADAPTER, MODEL):
            raise RegistryError(f"{ext_id} 的实现方式不合法：{way}")

        def deco(fn):
            self._extensions[ext_id] = fn
            return fn
        return deco

    def extension(self, ext_id):
        return self._extensions.get(ext_id)

    def implementations(self) -> dict[str, Callable]:
        """业务活动编号 -> 处理函数。"""
        return dict(self._handlers)

    def extension_ids(self) -> list[str]:
        return sorted(self._extensions)

    def with_extensions(self, fakes: dict) -> "Registry":
        """同一套处理函数、换掉部分扩展点实现的副本（基于模型的测试用假实现）。"""
        r = Registry()
        r._handlers, r._splitters = dict(self._handlers), dict(self._splitters)
        r._extensions, r._gatherers = {**self._extensions, **fakes}, dict(self._gatherers)
        r.anchor, r.naming, r.shared, r.grants = self.anchor, dict(self.naming), set(self.shared), self.grants
        r.hidden, r.closing, r.forgotten = list(self.hidden), self.closing, list(self.forgotten)
        return r

    def splits(self, activity_id):
        """装饰器：不带目标的任务的拆分函数 fn(conn, projection, inputs) -> [(目标或 None, 输入[, 业务活动])] 或 None（照常执行）。
        子任务缺省执行同一业务活动；给出业务活动的转由它执行。
        拆分只登记子任务，不写业务表（Q-233）。"""
        def deco(fn):
            self._splitters[activity_id] = fn
            return fn
        return deco

    def splitter(self, activity_id):
        return self._splitters.get(activity_id)

    def gathers(self, activity_id):
        """装饰器：登记活动的取数步骤 fn(ctx) -> 任意结果，经 ctx.gathered 交给处理函数。
        抓网页、调大模型等耗时的事放在这里：在数据库事务之外执行，不锁数据，只读不写；
        处理函数在事务内按当时的数据写入，不能依赖取数时读到的数据仍然没变。"""
        def deco(fn):
            self._gatherers[activity_id] = fn
            return fn
        return deco

    def gatherer(self, activity_id):
        return self._gatherers.get(activity_id)

    def handles(self, activity_id):
        def deco(fn):
            self._handlers[activity_id] = fn
            return fn
        return deco

    def get(self, activity_id):
        return self._handlers.get(activity_id)

    def __contains__(self, activity_id):
        return activity_id in self._handlers

    def ids(self) -> list[str]:
        return sorted(self._handlers)


# ---------- 查询的数据范围 ----------

SHARED = "共用"  # 有权限就可以读全部
OWN = "仅本人"  # 只给当前用户自己的，由查询按用户过滤


@dataclass(frozen=True)
class Of:
    """单个对象：执行前确认参数 param 所指的实例在范围内。"""
    obj: str
    param: str = "id"


@dataclass(frozen=True)
class By:
    """不是业务对象的（文件、任务、草稿）：由 check(ctx, **参数) 判断能否看到。"""
    check: Callable


@dataclass(frozen=True)
class Within:
    """列表和计数：查询须把范围条件（ctx.within）加入 SQL。own：只列自己负责的，能查看全部的人也一样（待办类）。
    of：给出这个参数时只列一个归属对象名下的，与打开单个对象一样可以看停用的。"""
    obj: str
    own: bool = False
    of: str | None = None


def reads(*tables: str):
    """装饰器：登记查询函数读取的其他模块的表，修改表结构时据此查找受影响的查询；合入检查核对与 SQL 一致。"""
    def deco(fn):
        fn.reads = tables
        return fn
    return deco
