"""PS 稿件的接口（实现设计 2.5、模块设计 ps.md 第 1、3 节）。路径参数的 title 写所指实例的对象名称，请求字段的 title 用
BA-L1 的成员或参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""
from uuid import UUID

from fastapi import Body, Depends, Path, Request
from fastapi.responses import JSONResponse

from server import web
from server.ps import OVER_LIMIT, UPLOAD_MANUAL, UPLOAD_STUDENT, InputError, preview, queries

APP = "申请"


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    subject, conn = app.state.dep_subject, app.state.dep_conn
    names = p.fact_by_id(OVER_LIMIT).values  # 取值编号 -> 名称

    def run(request, aid, target, inputs):
        try:
            return web.command(request, aid, target, inputs)
        except InputError as ex:
            return JSONResponse({"kind": "input", "activity_id": aid, "detail": str(ex)}, status_code=422)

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
        return queries.ps_of(c, id)

    @api.get("/ps-versions/{id}", operation_id="ps_version_detail")
    def ps_version_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        v = queries.version(c, id)
        if v is None:
            raise web.NotVisible()
        if v["over_limit"]:
            v["over_limit"]["value"] = names.get(v["over_limit"]["value"], v["over_limit"]["value"])
        return v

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
