"""文件接口（files.md 第 2 节）：文件作请求体上传（文件名、是否允许大模型读图在查询参数中），解析在后台执行。"""
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse, Response

from server import files
from server.registration import By


def mount(app, deps: files.Deps) -> None:
    api = app.state.api
    app.state.task_kinds[files.KIND] = files.handler(deps)
    app.state.task_kinds |= {files.REMOVE: files.remover(deps), files.EXPIRE: files.expirer(app.state.clock)}
    app.state.daily_kinds.add(files.EXPIRE)
    app.state.resumers[files.KIND] = files.resumer(deps)

    @api.post("/files", operation_id="upload_file")
    async def upload_file(request: Request, name: str = Query(min_length=1), vision: bool = Query(False),
                          s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        """vision：允许送能看图的大模型（是否允许由调用的页面给出，范围见架构设计 9.3）。超限返回 422，不是业务规则。"""
        ctype = request.headers.get("content-type", "").split(";")[0].strip()
        if ctype not in files.TYPES:
            return JSONResponse({"kind": "file_type", "detail": "只收 PDF、Word（docx）、图片（jpg、png）和纯文本"}, status_code=422)
        data = await request.body()
        if len(data) > files.max_bytes():
            return JSONResponse({"kind": "file_size", "detail": f"文件超过 {files.max_bytes() // (1024 * 1024)} MB"}, status_code=422)
        with c.transaction():
            fid, tid = files.store(c, deps.data_dir, data, Path(name).name, ctype, s.user_id, vision,
                                   app.state.registry.grants.interfaces["upload_file"])
        return {"id": fid, "task": tid}

    q = app.state.query
    mine = By(lambda ctx, id: ctx.file(id))

    @q.query("file_detail", mine)
    def detail(ctx, id):
        r = ctx.conn.execute("SELECT f.file_name, f.content_type, f.size_bytes, f.parse_status, f.parsed_by_step, f.parsed_text,"
                             " t.id, t.status, t.result FROM stored_file f LEFT JOIN task t ON t.kind = %s AND t.object_pk = f.id::text"
                             " WHERE f.id = %s", (files.KIND, id)).fetchone()
        return {"id": str(id), "name": r[0], "content_type": r[1], "size": r[2], "status": r[3], "step": r[4], "text": r[5],
                "via_llm": r[4] == "vision", "task": {"id": str(r[6]), "status": r[7], "result": r[8]} if r[6] else None}

    @q.query("file_content", mine)
    def content(ctx, id):
        return ctx.conn.execute("SELECT file_name, content_type, path FROM stored_file WHERE id = %s", (id,)).fetchone()

    @api.get("/files/{id}", operation_id="file_detail")
    def file_detail(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        return q.run("file_detail", s, c, id=id)

    @api.get("/files/{id}/content", operation_id="file_content")
    def file_content(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        name, ctype, path = q.run("file_content", s, c, id=id)
        return Response((Path(deps.data_dir) / path).read_bytes(), media_type=ctype,
                        headers={"content-disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
