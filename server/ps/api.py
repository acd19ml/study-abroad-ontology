"""PS 稿件的接口（实现设计 2.5、模块设计 ps.md 第 1、3 节）。路径参数的 title 写所指实例的对象名称，请求字段的 title 用
BA-L1 的成员或参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""
from uuid import UUID

from fastapi import Body, Depends, Path, Request

from server import web
from datetime import date

from server.activity import available
from server.ps import (EVT_VOIDED, FINAL, OVER_LIMIT, REVIEW, UNDO_FINAL, UNDO_REVIEW, UPLOAD_MANUAL, UPLOAD_STUDENT,
                       VOIDED_BY_RECHECK, preview, queries)

APP = "申请"
VERSION = "PS 版本"
VERSION_ACTIONS = (REVIEW, UNDO_REVIEW, FINAL, UNDO_FINAL)
APP_ACTIONS = (UPLOAD_STUDENT, UPLOAD_MANUAL)


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn
    names = p.fact_by_id(OVER_LIMIT).values  # 取值编号 -> 名称

    run = web.command

    def current_draft(c, aid):
        return queries.current_draft(c, aid, (EVT_VOIDED, VOIDED_BY_RECHECK))

    app.state.current_draft = current_draft  # 申请模块列“进行中的申请”用

    def todo(s, c):
        """工作台：还没递交的申请中，当前稿件检查不合格（其中最终确认因此作废的另列）、合格而等学生定稿的。"""
        for a in app.state.active_applications(c):
            v = current_draft(c, a["id"])
            if v is None or v["status"] not in ("check_failed", "check_passed"):
                continue
            category = "awaiting_final" if v["status"] == "check_passed" else "final_voided" if v["voided_at"] else "check_failed"
            yield {"source": "ps", "category": category, "kind": p.object(VERSION).id, "record": str(v["id"]),
                   "at": (v["voided_at"] if category == "final_voided" else v["created_at"]).isoformat(),
                   "title": a["title"], "link": f"{a['link']}/ps",
                   "data": {k: v[k] for k in ("version_no", "origin", "word_count", "char_count", "reviewed", "basis")}}

    app.state.workbench_providers.append(("ps", todo))

    def upload(aid):
        def handler(request: Request, id: UUID = Path(title=APP), body: str = Body(embed=True, title="正文"),
                    answers: list[str] | None = Body(None, embed=True, title="回答"),
                    file: UUID | None = Body(None, embed=True, title="原始文件")):
            return run(request, aid, (APP, str(id)), {"正文": body, "回答": answers or [],
                                                      "原始文件": None if file is None else str(file)})
        return handler

    api.post("/applications/{id}/ps/student-edits", operation_id="upload_student_edit")(upload(UPLOAD_STUDENT))
    api.post("/applications/{id}/ps/manual-drafts", operation_id="upload_manual_draft")(upload(UPLOAD_MANUAL))

    @api.post("/applications/{id}/ps/previews", operation_id="ps_preview")
    def ps_preview(id: UUID, body: str = Body(embed=True, min_length=1), s=Depends(subject), c=Depends(conn)):
        """上传前预览：不写库（Q-210）。"""
        if c.execute("SELECT 1 FROM application WHERE id = %s", (id,)).fetchone() is None:
            raise web.NotVisible()
        return preview.preview(p, c, id, body, names)

    @api.get("/applications/{id}/ps", operation_id="ps_of_application")
    def ps_of_application(id: UUID, s=Depends(subject), c=Depends(conn)):
        out = {**queries.ps_of(c, id), "next": app.state.next_step_of(c, id)}
        actor = (s.user_id, s.role)
        out["actions"] = {aid: available(p, c, aid, (APP, str(id)), actor) for aid in APP_ACTIONS}
        for v in out["versions"]:
            v["actions"] = {aid: available(p, c, aid, (VERSION, str(v["id"])), actor) for aid in VERSION_ACTIONS}
        return out

    @api.get("/ps-versions/{id}", operation_id="ps_version_detail")
    def ps_version_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        v = queries.version(c, id)
        if v is None:
            raise web.NotVisible()
        if v["over_limit"]:
            v["over_limit"]["value"] = names.get(v["over_limit"]["value"], v["over_limit"]["value"])
        return v

    @api.post("/ps-versions/{id}/record-student-review", operation_id="record_student_review")
    def record_student_review(request: Request, id: UUID = Path(title=VERSION),
                              reviewed_on: date | None = Body(None, embed=True, title="核对日期")):
        return run(request, REVIEW, (VERSION, str(id)), {"核对日期": reviewed_on})

    @api.post("/ps-versions/{id}/undo-student-review", operation_id="undo_student_review")
    def undo_student_review(request: Request, id: UUID = Path(title=VERSION)):
        return run(request, UNDO_REVIEW, (VERSION, str(id)), {})

    @api.post("/ps-versions/{id}/record-final-confirmation", operation_id="record_final_confirmation")
    def record_final_confirmation(request: Request, id: UUID = Path(title=VERSION)):
        return run(request, FINAL, (VERSION, str(id)), {})

    @api.post("/ps-versions/{id}/undo-final-confirmation", operation_id="undo_final_confirmation")
    def undo_final_confirmation(request: Request, id: UUID = Path(title=VERSION)):
        return run(request, UNDO_FINAL, (VERSION, str(id)), {})

    @api.get("/ps-versions/{id}/diff", operation_id="ps_version_diff")
    def ps_version_diff(id: UUID, against: UUID | None = None, s=Depends(subject), c=Depends(conn)):
        """与另一版本的差异，按词比较；默认与上一版比（模块设计 ps.md 第 3 节）。"""
        v = queries.version(c, id)
        if v is None:
            raise web.NotVisible()
        other = against or queries.previous_version(c, id)
        if other is None:
            return {"against": None, "changes": []}
        o = queries.version(c, other)
        if o is None or o["ps_document_id"] != v["ps_document_id"]:
            raise web.NotVisible()
        return {"against": str(other), "changes": queries.diff(o["body"], v["body"])}
