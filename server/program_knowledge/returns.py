"""查询接口的返回结构：项目列表、项目详情（server/shapes.py）。"""
from typing import Any

from server import shapes as s

PROGRAM, REQ = "申请项目", "项目要求"


def program_list(p) -> dict:
    x = s.Shapes(p)
    program = x.of(PROGRAM, "id", "program_name", "program_name_en", college=x.member(PROGRAM, "offering_unit"),
                   season=s.maybe(s.text("最新申请季")), next_deadline=s.maybe(s.text("最新一季最早一个还没截止的截止日期")),
                   has_rounds=s.flag("最新一季有没有批次"), all_closed=s.flag("最新一季各批次都已截止"), pending=s.number("待核对项数"))
    school = x.of("学校", "school_name", programs=s.rows("项目", program))
    region = s.fields("一个国家或地区", region=x.member("学校", "region"), schools=s.rows("学校", school))
    return s.fields("项目列表", groups=s.rows("按国家或地区、学校分组", region), actions=s.ACTIONS)


def program_detail(p, columns: tuple, children: dict) -> dict:
    """columns、children：查询取的列（queries.REQ_COLS、CHILDREN），说明随查询变化。"""
    x = s.Shapes(p)
    objects = {o.table: o.name for o in p.objects().values()}
    more: dict[str, Any] = {"pending": {"actions": s.ACTIONS}, "conflicts": {"actions": s.ACTIONS}}
    parts: dict[str, Any] = {}
    for key, (table, cols, _) in children.items():
        obj = objects[table]
        parts[key] = s.rows(obj, x.of(obj, *cols, **more.get(key, {})))
    req = x.of(REQ, *columns, **parts, actions=s.ACTIONS)
    school: dict[str, Any] = {c: x.member("学校", c) for c in ("school_name", "school_en", "region")}
    return x.of(PROGRAM, "id", "program_name", "program_name_en", "program_page", "programme_code", "offering_unit", school_id=s.text("学校 id"),
                **school, streams=s.rows("分支", {"type": "string"}),
                requirements=s.rows("各申请季、分支的要求，新的在前", req))
