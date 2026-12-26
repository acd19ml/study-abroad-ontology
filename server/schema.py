"""按参数结构（JSON Schema 的一部分）校验大模型给的参数。B 类。

同一份结构既交给大模型，也用来校验（agent-tools.md 第 3 节）。只支持用到的写法：type、properties、required、
additionalProperties、items、enum、minItems、minimum。不符合的逐条返回参数、原因和可选值，不抛异常。
"""
from __future__ import annotations

TYPES = {"object": (dict, "对象"), "array": (list, "列表"), "string": (str, "文字"), "boolean": (bool, "true 或 false"),
         "integer": (int, "整数")}


def error(param: str, why: str, options=None) -> dict:
    return {"参数": param, "原因": why, **({"可选值": [str(x) for x in options]} if options else {})}


def errors(schema: dict, value, at: str = "") -> list[dict]:
    kind = schema.get("type")
    if kind:
        cls, name = TYPES[kind]
        if not isinstance(value, cls) or kind == "integer" and isinstance(value, bool):
            return [error(at or "参数", f"应为{name}")]
    if "enum" in schema and value not in schema["enum"]:
        return [error(at or "参数", f"没有取值“{value}”", schema["enum"])]
    if kind == "integer" and value < schema.get("minimum", value):
        return [error(at or "参数", f"不能小于 {schema['minimum']}")]
    out: list[dict] = []
    if kind == "object":
        props = schema.get("properties", {})
        out += [error(_join(at, k), "没有填写") for k in schema.get("required", []) if k not in value]
        for k, v in value.items():
            if k in props:
                out += errors(props[k], v, _join(at, k))
            elif schema.get("additionalProperties") is False:
                out.append(error(_join(at, k), "没有这个参数", props))
    if kind == "array":
        if len(value) < schema.get("minItems", 0):
            out.append(error(at, f"至少 {schema['minItems']} 项"))
        for i, v in enumerate(value, 1):
            out += errors(schema.get("items", {}), v, _join(at, str(i)))
    return out


def _join(at: str, key: str) -> str:
    return f"{at}.{key}" if at else key


def drop_empty(value: dict) -> dict:
    """大模型常把没用到的可选参数填成 null 或空字符串：当作没填，列表中的各项也这样处理。"""
    def clean(v):
        return drop_empty(v) if isinstance(v, dict) else [clean(x) for x in v] if isinstance(v, list) else v
    return {k: clean(v) for k, v in value.items() if v not in (None, "")}
