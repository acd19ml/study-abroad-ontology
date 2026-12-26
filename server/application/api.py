# pyright: reportInvalidTypeForm=false
# 取值范围从投影读出，类型检查器不认运行时构造的 Literal
"""申请的接口（实现设计 2.5、模块设计 application.md 第 1、3 节）。路径参数的 title 写所指实例的对象名称，请求字段的 title 用
BA-L1 的成员或参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""
from datetime import date, datetime
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Body, Depends, Path, Query, Request
from fastapi.responses import JSONResponse

from server import shapes, web
from server.activity import available
from server.application import (ABANDON, ACK_CHANGES, APP, CHANGE_ROUND, CONFIRM, CORRECT, INTENTION, LEFT_OUT, MARK_FINAL, NO_MATERIALS_HINT, REPLACE,
                                RESTORE, SEND, SUBMITTED, UNDO_CONFIRM, UNMARK_FINAL, queries, returns, views)

ITEM = "清单项"
APP_ACTIONS = (CHANGE_ROUND, MARK_FINAL, UNMARK_FINAL, SEND, CONFIRM, SUBMITTED, CORRECT, ABANDON, RESTORE)
ITEM_ACTIONS = (UNDO_CONFIRM, REPLACE)


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn

    queries.register(app.state.query)
    views.register(app.state.query)
    Who = Literal[tuple(p.object("学生").members["学生身份"].values)]
    run, query = web.command, app.state.query.run

    @api.post("/applications/{id}/acknowledge-requirement-changes", operation_id="acknowledge_requirement_changes")
    def acknowledge_requirement_changes(request: Request, id: UUID = Path(title=APP),
                                        seen_until: datetime = Body(embed=True, title="看到的最近一条变化")):
        return run(request, ACK_CHANGES, (APP, str(id)), {"看到的最近一条变化": seen_until.isoformat()})

    @api.get("/applications", operation_id="application_list", responses=shapes.returns(returns.application_list(p)))
    def application_list(student: UUID | None = Query(None, title="学生"), status: str | None = Query(None, title="状态"),
                         unsubmitted: bool = False, mine: bool = False, order: Literal["closing"] | None = None, s=Depends(subject), c=Depends(conn)):
        """unsubmitted：只取还没递交的；mine：只取自己负责的；order=closing：按目标批次的截止日期排，没有截止日期的在后。"""
        return query("application_list", s, c, student=student, status=status, unsubmitted=unsubmitted, mine=mine, order=order)

    @api.get("/applications/{id}", operation_id="application_detail", responses=shapes.returns(returns.application_detail(p)))
    def application_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        d = query("application_detail", s, c, id=id)
        reg = app.state.registry
        d["actions"] = {aid: available(p, reg, c, aid, (APP, str(id)), s) for aid in APP_ACTIONS}
        for x in d["checklist"]:
            x["actions"] = {aid: available(p, reg, c, aid, (ITEM, x["id"]), s) for aid in ITEM_ACTIONS}
        return d

    @api.get("/students/{id}/applicant-type-impact", operation_id="applicant_type_impact", responses=shapes.returns(returns.applicant_type_impact(p)))
    def applicant_type_impact(id: UUID, applicant_type: Who = Query(title="学生身份"), s=Depends(subject), c=Depends(conn)):
        return query("applicant_type_impact", s, c, id=id, applicant_type=applicant_type)

    # 新建类活动：路径参数指项目（前置条件读“申请项目.分支选项”）；所选分支数由是否选了分支得出（一个项目只选一个分支）
    @api.post("/programs/{id}/applications", operation_id="record_intention")
    def record_intention(request: Request, id: UUID = Path(title="申请项目"), student: UUID = Body(embed=True, title="学生"),
                         season: str = Body(embed=True, title="申请季", min_length=1),
                         selected_stream: str | None = Body(None, embed=True, title="所选分支"),
                         target_round: UUID | None = Body(None, embed=True, title="目标批次")):
        inputs = {"学生": str(student), "申请季": season, "所选分支": selected_stream or None,
                  "目标批次": str(target_round) if target_round else None, "所选分支数": 1 if selected_stream else 0}
        try:
            return run(request, INTENTION, ("申请项目", str(id)), inputs)
        except psycopg.errors.UniqueViolation:  # 同一学生、同一项目、同一申请季已有申请（rule.apply.one_stream）
            return JSONResponse({"kind": "duplicate", "detail": "这个学生已有该项目该申请季的申请"}, status_code=409)

    @api.post("/applications/{id}/change-target-round", operation_id="change_target_round")
    def change_target_round(request: Request, id: UUID = Path(title=APP), target_round: UUID = Body(embed=True, title="目标批次")):
        return run(request, CHANGE_ROUND, (APP, str(id)), {"目标批次": str(target_round)})

    @api.post("/applications/{id}/mark-other-materials-final", operation_id="mark_other_materials_final")
    def mark_other_materials_final(request: Request, id: UUID = Path(title=APP)):
        return run(request, MARK_FINAL, (APP, str(id)), {})

    @api.post("/applications/{id}/unmark-other-materials-final", operation_id="unmark_other_materials_final")
    def unmark_other_materials_final(request: Request, id: UUID = Path(title=APP)):
        return run(request, UNMARK_FINAL, (APP, str(id)), {})

    @api.post("/applications/{id}/send-checklist", operation_id="send_checklist")
    def send_checklist(request: Request, id: UUID = Path(title=APP), left_out: list[str] = Body([], embed=True, title=LEFT_OUT), c=Depends(conn)):
        r = run(request, SEND, (APP, str(id)), {LEFT_OUT: left_out})
        if isinstance(r, dict) and not queries.has_materials(c, id):
            r["hint"] = NO_MATERIALS_HINT  # Q-241
        return r

    @api.post("/applications/{id}/checklist-confirmations", operation_id="record_checklist_confirmation")
    def record_checklist_confirmation(request: Request, id: UUID = Path(title=APP),
                                      items: list[UUID] = Body([], embed=True, title=ITEM),
                                      confirmed_on: date | None = Body(None, embed=True, title="确认日期")):
        return run(request, CONFIRM, (APP, str(id)), {ITEM: [str(x) for x in items], "确认日期": confirmed_on})

    @api.post("/checklist-items/{id}/undo-confirmation", operation_id="undo_checklist_confirmation")
    def undo_checklist_confirmation(request: Request, id: UUID = Path(title=ITEM)):
        return run(request, UNDO_CONFIRM, (ITEM, str(id)), {})

    @api.post("/checklist-items/{id}/replace-material", operation_id="replace_checklist_material")
    def replace_checklist_material(request: Request, id: UUID = Path(title=ITEM)):
        return run(request, REPLACE, (ITEM, str(id)), {})

    @api.post("/applications/{id}/record-submitted", operation_id="record_submitted")
    def record_submitted(request: Request, id: UUID = Path(title=APP)):
        return run(request, SUBMITTED, (APP, str(id)), {})

    @api.post("/applications/{id}/correct-submitted", operation_id="correct_submitted")
    def correct_submitted(request: Request, id: UUID = Path(title=APP), reason: str = Body(embed=True, title="原因", min_length=1)):
        return run(request, CORRECT, (APP, str(id)), {"原因": reason})

    @api.post("/applications/{id}/abandon", operation_id="abandon_application")
    def abandon_application(request: Request, id: UUID = Path(title=APP)):
        return run(request, ABANDON, (APP, str(id)), {})

    @api.post("/applications/{id}/restore", operation_id="restore_application")
    def restore_application(request: Request, id: UUID = Path(title=APP)):
        return run(request, RESTORE, (APP, str(id)), {})
