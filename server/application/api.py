"""申请的接口（实现设计 2.5、模块设计 application.md 第 1、3 节）。路径参数的 title 写所指实例的对象名称，请求字段的 title 用
BA-L1 的成员或参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""
from datetime import date, datetime
from uuid import UUID

import psycopg
from fastapi import Body, Depends, Path, Request
from fastapi.responses import JSONResponse

from server import rules, web
from server.activity import available
from server.application import (ABANDON, ACK_CHANGES, APP, CHANGE_ROUND, CONFIRM, CORRECT, INTENTION, LEFT_OUT, MARK_FINAL, NO_MATERIALS_HINT, REPLACE,
                                RESTORE, SEND, SUBMITTED, UNDO_CONFIRM, UNMARK_FINAL, queries, today_of)

ITEM = "清单项"
APP_ACTIONS = (CHANGE_ROUND, MARK_FINAL, UNMARK_FINAL, SEND, CONFIRM, SUBMITTED, CORRECT, ABANDON, RESTORE)
ITEM_ACTIONS = (UNDO_CONFIRM, REPLACE)
NOT_SUBMITTED = "fact.apply.not_submitted"
LIMIT_USABLE = "fact.apply.ps_limit_usable"
CHANGE = "obj.apply.requirement_change"
FACTS = {"round_window": "fact.apply.round_window", "ready_to_submit": "fact.apply.ready_to_submit",
         "materials_finalized": "fact.apply.materials_finalized"}


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn

    run = web.command

    def facts(c, aid):
        return {k: rules.fact(p, f, (APP, str(aid)), c).value for k, f in FACTS.items()}

    def todo(s, c):
        """工作台：申请材料清单已发出、还有项没得到客户确认的。"""
        for a in active(c):
            at, waiting = queries.awaiting_client(c, a["id"])
            if waiting:
                yield {"source": "application", "category": "checklist_unconfirmed", "kind": CONFIRM, "record": a["id"], "at": at,
                       "title": a["title"], "link": a["link"], "data": {"waiting": waiting}}
            if changes := queries.unseen_changes(c, a["id"]):
                yield {"source": "application", "category": "requirement_changed", "kind": CHANGE, "record": a["id"],
                       "at": changes[0]["synced_at"], "title": a["title"], "link": f"/programs/{a['program_id']}", "data": {"changes": changes}}

    def active(c, aid=None):
        return queries.active(c, lambda x: rules.fact(p, NOT_SUBMITTED, (APP, str(x)), c).value == "是", aid)

    def next_step(c, a):
        usable = rules.fact(p, LIMIT_USABLE, ("项目要求", a["requirement_id"]), c).value == "可用"
        return queries.next_step(a, app.state.current_draft(c, a["id"]), usable, queries.checklist_sent(c, a["id"]),
                                 len(queries.awaiting_client(c, a["id"])[1]))

    def next_step_of(c, aid):
        """一个申请接下来做什么；已递交、已放弃的没有。"""
        return next((next_step(c, a) for a in active(c, aid)), None)

    app.state.workbench_providers.append(("application", todo))
    app.state.active_applications = active  # 文书模块按它列当前稿件的事项
    app.state.next_step_of = next_step_of  # 稿件页顶部的下一步与工作台同一口径

    @api.get("/active-applications", operation_id="active_applications")
    def active_applications(s=Depends(subject), c=Depends(conn)):
        """工作台“进行中的申请”：还没递交的，目标批次先截止的在前，没有截止日期的在后。"""
        out = active(c)
        for a in out:
            a.update(facts(c, a["id"]))
            a["draft"], a["next"] = app.state.current_draft(c, a["id"]), next_step(c, a)
            today, closes = today_of(p, (APP, a["id"]), c), (a["target_round"] or {}).get("closes_on")
            a["days_left"] = (date.fromisoformat(closes) - today).days if today and closes else None
            a["next_round"] = queries.next_round(c, a["id"], today) if a["round_window"] == "已截止" else None
        return {"applications": sorted(out, key=lambda a: ((a["target_round"] or {}).get("closes_on") or "9999", a["title"]))}

    @api.post("/applications/{id}/acknowledge-requirement-changes", operation_id="acknowledge_requirement_changes")
    def acknowledge_requirement_changes(request: Request, id: UUID = Path(title=APP),
                                        seen_until: datetime = Body(embed=True, title="看到的最近一条变化")):
        return run(request, ACK_CHANGES, (APP, str(id)), {"看到的最近一条变化": seen_until.isoformat()})

    @api.get("/applications", operation_id="application_list")
    def application_list(student: UUID | None = None, status: str | None = None, s=Depends(subject), c=Depends(conn)):
        out = queries.application_list(c, student, status)
        for a in out:
            a.update(facts(c, a["id"]))
        return {"applications": out}

    @api.get("/applications/{id}", operation_id="application_detail")
    def application_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        d = queries.application_detail(c, id)
        if d is None:
            raise web.NotVisible()
        d.update(facts(c, id))
        d["materials"] = [] if d["checklist_sent"] else queries.offered_materials(c, id)
        actor = (s.user_id, s.role)
        d["actions"] = {aid: available(p, c, aid, (APP, str(id)), actor) for aid in APP_ACTIONS}
        for x in d["checklist"]:
            x["actions"] = {aid: available(p, c, aid, (ITEM, x["id"]), actor) for aid in ITEM_ACTIONS}
        return d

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
        except psycopg.errors.ForeignKeyViolation:
            return JSONResponse({"kind": "input", "detail": "学生或所选分支不存在"}, status_code=422)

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
