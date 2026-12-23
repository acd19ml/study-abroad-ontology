"""行内引用的解析（回答协议第 3 节）：只做确定性检查——引用能否解析到本问的工具返回、焦点对象或模型元素。

写法：[[tN.键.键…]]（本问第 N 次工具返回，从“数据”内开始，按键名或从 1 起的位置逐级取值；“共”等说明字段也可引用）、[[fN]]（焦点对象）、[[元素编号]]。
解析不到的原位标“无依据”，计入越界。Markdown 中的引用换成 [[n]]（n 为本段第几个引用），页面按 refs 渲染。
"""
from __future__ import annotations

import re

MARK = re.compile(r"\[\[([^\[\]]+?)\]\]")
TOOL = re.compile(r"t\d+")
FOCUS = re.compile(r"f\d+")


def _walk(value, path: list[str]):
    """按键名或从 1 起的位置逐级取值；取不到返回 (False, None)。漏写了一层时，这个键只在一处出现才取。"""
    for step in path:
        if isinstance(value, dict) and step in value:
            value = value[step]
        elif isinstance(value, list) and step.isdigit() and 1 <= int(step) <= len(value):
            value = value[int(step) - 1]
        elif isinstance(value, dict) and len(inside := [v for v in value.values() if isinstance(v, dict) and step in v]) == 1:
            value = inside[0][step]
        else:
            return False, None
    return True, value


def resolve(text: str, returns: dict, focus: dict, describe) -> dict:
    """returns：tN -> 工具返回；focus：fN -> 焦点对象；describe(ids) -> {编号: 名称}（只返回能解析的）。"""
    refs = []
    marks = [m.group(1).strip() for m in MARK.finditer(text)]
    names = describe([r for r in marks if not TOOL.fullmatch(r.split(".")[0]) and not FOCUS.fullmatch(r)])

    def sub(m):
        ref = m.group(1).strip()
        head, *path = ref.split(".")
        item = {"n": len(refs) + 1, "ref": ref}
        if TOOL.fullmatch(head):
            whole = returns.get(head)
            ok, value = _walk(whole.get("数据"), path) if isinstance(whole, dict) and path else (False, None)
            if not ok and whole is not None:
                ok, value = _walk(whole, path)
            item.update(ok=ok, source="tool", **{"return": head}, value=value if ok else None)
        elif FOCUS.fullmatch(ref):
            ok = ref in focus
            item.update(ok=ok, source="focus", value=focus.get(ref))
        else:
            ok = ref in names
            item.update(ok=ok, source="element", value=names.get(ref))
        refs.append(item)
        return f"[[{item['n']}]]"

    markdown = MARK.sub(sub, text)
    return {"markdown": markdown, "refs": refs, "unsupported": sum(not r["ok"] for r in refs)}
