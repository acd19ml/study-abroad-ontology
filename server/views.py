"""预定义查询给大模型的一面：用业务名称的参数和返回（agent-tools.md 第 4、5 节）。B 类。

业务模块登记视图：把页面共用的查询结果换成业务名称、去掉只给页面用的内容。名称、用途、所需信息来自模型中的逻辑工具，
参数结构和换算由登记给出，合入检查核对两边一致（server/gate/queries.py）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

from server import schema
from server.answer_text import UNFILLED
from server.calendar_day import local
from server.rules import judge
from server.schema import error
from server.scope import Closed, NotVisible

__all__ = ["DENIED", "UNFILLED", "Component", "Listing", "Stop", "View", "absent", "answer", "choose", "error", "flag", "invalid", "params", "several", "shown", "text"]

LIST_LIMIT = 20  # 列表一次给大模型的条数
SIZE_LIMIT = 12000  # 一次返回的字数，超过时只给目录

OK, NOT_FOUND, INVALID, SEVERAL, TOO_LONG = "正常", "没有找到", "参数错误", "多个候选", "内容过长"
UNDEFINED, NOT_RELEASED, FAILED = "模型未定义", "功能未上线", "查询失败"
DENIED = "没有权限"
REPEATED, PAUSED, LIMITED = "重复调用", "暂停使用", "已达到上限"  # 没有执行的调用


class Stop(Exception):
    """查不下去：带着要返回的结果结束。"""

    def __init__(self, state: str, **fields):
        self.result = {"状态": state, **{k: v for k, v in fields.items() if v}}


def absent(conditions: dict | None = None, note: str | None = None) -> Stop:
    return Stop(NOT_FOUND, 使用的条件=conditions, 说明=note)


def closed(ex: Closed) -> Stop:
    """归提问人负责、已停用：如实说明，不给内容。"""
    return Stop(ex.how.state, 对象=ex.name, 说明=ex.how.said)


def denied() -> Stop:
    return Stop(DENIED, 说明="提问人没有查看这类数据的权限，未执行查询")


def invalid(errors: list[dict]) -> Stop:
    return Stop(INVALID, 错误=errors, 说明="未执行查询")


def several(refs: list[dict]) -> Stop:
    more = len(refs) - LIST_LIMIT
    return Stop(SEVERAL, 候选=refs[:LIST_LIMIT], 说明=f"另有 {more} 个没有列出，请缩小条件" if more > 0 else None)


@dataclass
class Listing:
    """列表：rows 是全部结果，只有要列出的才经 make 换算。more：列表以外的字段。"""
    rows: list
    make: Callable[[Any], dict] = lambda r: r
    more: dict = field(default_factory=dict)


def text(description: str, options=None) -> dict:
    return {"type": "string", "description": description, **({"enum": list(options)} if options else {})}


def choose(description: str, options) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": list(options)}, "description": description}


def flag(description: str) -> dict:
    return {"type": "boolean", "description": description}


def params(properties: dict | None = None, required: tuple = ()) -> dict:
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


@dataclass(frozen=True)
class View:
    tool: dict  # 模型中的逻辑工具
    operation: str  # 同名的查询接口
    schema: dict
    returns: tuple  # 返回的顶层字段；列表为每一条的字段
    maps: dict  # 所需信息 -> 接口的参数名
    own: tuple  # 接口没有、由这里处理的所需信息
    fn: Callable
    parts: Callable | None  # 内容过长时的目录：数据 -> {可以指定的内容: 数据}

    @property
    def name(self) -> str:
        return self.tool["name"]


@dataclass(frozen=True)
class Component:
    """对话中显示的业务组件。fn(ctx, 参数) -> (组件的数据, 摘要)。takes 是它用到的参数。"""
    name: str
    key: str  # 前端组件的代号
    takes: dict  # 参数 -> 结构；id、内容、筛选
    required: tuple
    objects: tuple  # 显示的业务对象
    fn: Callable
    filters: dict = field(default_factory=dict)  # “筛选”的参数名称 -> 页面用的名称；空的不能在对话中改


def size(v) -> int:
    return len(json.dumps(v, ensure_ascii=False, default=str))


INSTANT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)")


def shown(v) -> Any:
    """值的统一写法：是否写“是、否”，时间写使用者所在时区的年月日和时分；不适用的项（None）不返回，还没填写的由取值时写明。"""
    if isinstance(v, dict):
        return {k: shown(x) for k, x in v.items() if x is not None}
    if isinstance(v, (list, tuple)):
        return [shown(x) for x in v]
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, str) and INSTANT.fullmatch(v):
        v = datetime.fromisoformat(v)
    if isinstance(v, datetime):
        return f"{local(v) if v.tzinfo else v:%Y-%m-%d %H:%M}"
    return v.isoformat() if isinstance(v, date) else v


def answer(view: View, ctx, args: dict) -> dict:
    """执行一个视图，按统一结构返回。NotVisible 与没有找到的结果相同，不透露对象存在。"""
    args = schema.drop_empty(args)
    if bad := schema.errors(view.schema, args):
        return invalid(bad).result
    try:
        out = view.fn(ctx, args)
    except Stop as s:
        return s.result
    except NotVisible:
        return absent(args).result
    except Closed as ex:
        return closed(ex).result
    if isinstance(out, Listing):
        return listed(out, args, [k for k in view.schema["properties"] if k not in args])
    out = shown(out)
    if size(out) > SIZE_LIMIT and view.parts:
        parts = {k: size(v) for k, v in view.parts(out).items()}
        if len(parts) > 1:
            return Stop(TOO_LONG, 目录=[{"内容": k, "字数": n} for k, n in parts.items()], 说明="指定需要的内容再查").result
    return {"状态": OK, "数据": out}


def judgements(ctx, obj: str, pk) -> list[dict]:
    """每个已上线、作用于这个对象、当前用户有权限做的活动，现在能不能执行、还要注意什么（agent-tools.md 第 5.4 节）。"""
    if not ctx.mine(obj, pk):
        return []  # 归别人负责，只能查看
    names = ctx.p.labels()["elements"]
    return [{"编号": a.id, "名称": names[a.id]["name"], **{k: x for k, x in said.items() if x}} for a in ctx.p.activities().values()
            if a.target == obj and (a.targeted or a.object != obj) and ctx.released(a.id) and ctx.may(a.id)
            and (said := judge.available(ctx.p, a.id, lambda: judge.real(ctx.p, (obj, pk), ctx.conn, scope=ctx.scope)))]


def fitting(rows: list, more: dict | None = None) -> list:
    """放得下的前几条：条数和字数都不超过上限，至少一条，每条都完整。"""
    used, some = size(more or {}), []
    for r in rows[:LIST_LIMIT]:
        used += size(r)
        if some and used > SIZE_LIMIT:
            break
        some.append(r)
    return some


def listed(out: Listing, conditions: dict, filters: list[str]) -> dict:
    if not out.rows:
        return absent(conditions).result
    more = shown(out.more)
    some = fitting([shown(out.make(r)) for r in out.rows[:LIST_LIMIT]], more)
    r = {"状态": OK, "数据": {**more, "列表": some}, "共": len(out.rows), "已列出": len(some)}
    return r | (partial(conditions, filters) if len(some) < len(out.rows) else {})


def partial(conditions: dict, filters: list[str]) -> dict:
    """没有全部列出时附上的内容。"""
    return {"使用的条件": conditions, "可用的筛选": filters, "说明": "没有全部列出，请缩小条件或说明只列出一部分"}
