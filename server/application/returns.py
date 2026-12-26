"""查询接口的返回结构：申请列表、申请详情（server/shapes.py）。"""
from server import shapes as s
from server.application.queries import FACTS

APP, ROUND, VERSION = "申请", "申请批次", "PS 版本"


def _card(x: s.Shapes) -> dict:
    """申请在各处都有的字段（queries.card）。"""
    facts = {k: x.fact(f) for k, f in FACTS.items()}
    return {
        **{c: x.member(APP, c) for c in ("id", "season", "selected_stream", "status", "other_materials_final", "row_version")},
        "student_id": s.text("学生 id"), "student_name": s.text("学生姓名"), "program_id": s.text("项目 id"),
        "program_name": x.member("申请项目", "program_name"), "school_name": x.member("学校", "school_name"),
        "target_round": s.maybe(x.of(ROUND, "id", "round_name", "opens_on", "closes_on", "rolling", title="目标批次", suits=s.flag("是否适用于该学生"))),
        "title": s.text("学生和项目"), "link": s.text("页面地址"), **facts,
        "draft": s.maybe(x.of(VERSION, "id", "version_no", "origin", "status", "word_count", "char_count", "created_at", title="当前稿件",
                              reviewed=s.flag("学生是否已核对"), basis=s.maybe(s.mapping("超长判断的依据")), voided_at=s.maybe(s.text("最终确认因重新检查而作废的时间")))),
        "next": s.NEXT, "days_left": s.maybe(s.number("离目标批次截止还有几天")),
        "next_round": s.maybe(x.of(ROUND, "id", "round_name", "closes_on", title="目标批次已截止时可以改选的下一批")),
    }


def application_list(p) -> dict:
    return s.fields("申请列表", applications=s.rows(APP, s.fields(APP, **_card(s.Shapes(p)))))


def application_detail(p) -> dict:
    x = s.Shapes(p)
    item = x.of("清单项", "id", "kind", "material", "confirmed_on", "row_version", final_version=s.maybe(s.text("最终版本 id")),
                final_version_no=s.maybe(s.number("最终版本是第几稿")), actions=s.ACTIONS)
    offered = x.of("材料要求", "material", "necessity", "note", school_wide=s.flag("全校统一要求"))
    return s.fields(APP, **_card(x), ineligible_reason=x.member(APP, "ineligible_reason"), rounds=s.rows("可选批次", x.of(ROUND, "id", "round_name", "opens_on", "closes_on", "rolling", suits=s.flag("是否适用于该学生"))),
                    checklist=s.rows("清单各项", item), checklist_sent=s.flag("清单是否已发出"),
                    submit_corrections=s.rows("递交改正记录", x.of("递交记录改正", "corrected_at", "reason")),
                    materials=s.rows("发出清单前可以选的材料", offered),
                    requirement_changes=s.rows("还没知悉的要求变化", x.of("差异记录", "item", "old_value", "new_value", "synced_at")),
                    editable=s.flag("由当前用户负责，可以修改"), actions=s.ACTIONS)


def applicant_type_impact(p) -> dict:
    x = s.Shapes(p)
    return s.fields("学生身份改变的影响", applications=s.rows("准备中的申请", s.fields(APP, id=s.text("id"), title=s.text("学生和项目"), link=s.text("页面地址"),
        target_round=s.maybe(x.of(ROUND, "id", "round_name", "opens_on", "closes_on", "rolling", title="目标批次")),
        target_suits=s.maybe(s.flag("改后目标批次是否适用")),
        suggested_round=s.maybe(x.of(ROUND, "id", "round_name", "closes_on", title="按新身份的默认批次，与目标批次相同时为空")),
        rounds_distinguished=s.flag("批次是否写明适用申请人"))))
