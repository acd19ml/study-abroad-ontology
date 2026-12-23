"""查询接口的返回结构（OpenAPI 的一部分）：字段的业务名称、类型和取值从投影取，模型改名后随之改变。B 类。

只用于说明接口，不过滤返回；测试用 mismatches 核对实际返回与说明一致。
"""
from __future__ import annotations

from server.projection import Projection

TYPES = {"数值": "number", "日期": "string"}
COMMON = {"id": "id", "row_version": "行版本，提交修改时带上", "created_at": "建立时间"}
PYTHON = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "null": type(None)}


def text(title: str) -> dict:
    return {"type": "string", "title": title}


def number(title: str) -> dict:
    return {"type": "number", "title": title}


def flag(title: str) -> dict:
    return {"type": "boolean", "title": title}


def rows(title: str, item: dict) -> dict:
    return {"type": "array", "title": title, "items": item}


def mapping(title: str) -> dict:
    """键不固定的内容，如判断依据。"""
    return {"type": "object", "title": title, "additionalProperties": True}


def maybe(shape: dict) -> dict:
    """可能为空。"""
    return {**shape, "type": [shape["type"], "null"]}


def fields(title: str = "", /, **more) -> dict:
    return {"type": "object", **({"title": title} if title else {}), "properties": more, "required": list(more)}


ACTIONS = {"type": "object", "title": "可以做的操作：元素编号 -> 现在能不能做", "additionalProperties": fields(ok=flag("能不能做"))}
NEXT = maybe(fields("下一步（只是建议）", text=text("要做什么"), object=text("到哪个对象的页面"), id=text("该对象的 id"), part=maybe(text("页面中的部分"))))


class Shapes:
    def __init__(self, p: Projection):
        self.p = p

    def member(self, obj: str, column: str) -> dict:
        """对象的一列：没有填写的为空。"""
        if column in COMMON:
            return number(COMMON[column]) if column == "row_version" else text(COMMON[column])
        m = next(m for m in self.p.object(obj).members.values() if (m.list["column"] if m.list else m.column) == column)
        kind = [TYPES.get(m.type, "string"), "null"]
        out: dict = {"type": kind, "title": m.name}
        if m.values:
            out |= {"enum": [*m.values, None], "description": "；".join(f"{k}：{n}" for k, n in m.values.items())}
        elif m.type == "日期":
            out["description"] = "YYYY-MM-DD"
        return rows(m.name, {"type": "string"}) if m.list or m.type == "列表" else out

    def fact(self, fact_id: str) -> dict:
        """业务事实的结果。"""
        return text(self.p.fact_by_id(fact_id).ref.partition(".")[2])

    def of(self, obj: str, *columns: str, title: str = "", **more) -> dict:
        """一个对象的几列，加上 more 中另外给出的字段。"""
        return fields(title or obj, **{c: self.member(obj, c) for c in columns}, **more)


def returns(shape: dict) -> dict:
    """接口声明 responses= 用。"""
    return {200: {"description": shape.get("title") or "查询结果", "content": {"application/json": {"schema": shape}}}}


def mismatches(shape: dict, value, at: str = "") -> list[str]:
    """实际返回与说明不一致的地方：类型、取值、多出或缺少的字段。"""
    kinds = shape.get("type") or []
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(isinstance(value, PYTHON[k]) and (k == "boolean" or not isinstance(value, bool)) for k in kinds):
        return [f"{at}：应为{'或'.join(kinds)}，实际是 {type(value).__name__}"]
    if "enum" in shape and value not in shape["enum"]:
        return [f"{at}：说明中没有取值 {value}"]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in mismatches(shape.get("items", {}), v, f"{at}[{i}]")]
    if not isinstance(value, dict):
        return []
    props, rest = shape.get("properties", {}), shape.get("additionalProperties")
    out = [f"{at}.{k}：说明中有，实际没有" for k in shape.get("required", []) if k not in value]
    for k, v in value.items():
        if k in props:
            out += mismatches(props[k], v, f"{at}.{k}")
        elif isinstance(rest, dict):
            out += mismatches({**rest, "additionalProperties": True}, v, f"{at}.{k}")
        elif not rest:
            out.append(f"{at}.{k}：说明中没有")
    return out
