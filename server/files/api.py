"""文件接口（files.md 第 2 节）：文件作请求体上传（文件名、是否允许大模型读图在查询参数中），解析在后台执行。"""
from pathlib import Path
from uuid import UUID

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse, Response

from server import files, web


def mount(app, deps: files.Deps) -> None:
    api = app.state.api
    app.state.task_kinds[files.KIND] = files.handler(deps)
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
            fid, tid = files.store(c, deps.data_dir, data, Path(name).name, ctype, s.user_id, vision)
        return {"id": fid, "task": tid}

    def row(c, fid):
        r = c.execute("SELECT f.file_name, f.content_type, f.size_bytes, f.parse_status, f.parsed_by_step, f.parsed_text, f.path,"
                      " t.id, t.status, t.result FROM stored_file f LEFT JOIN task t ON t.kind = %s AND t.object_pk = f.id::text"
                      " WHERE f.id = %s", (files.KIND, fid)).fetchone()
        if r is None:
            raise web.NotVisible()
        return r

    @api.get("/files/{id}", operation_id="file_detail")
    def file_detail(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        r = row(c, id)
        return {"id": str(id), "name": r[0], "content_type": r[1], "size": r[2], "status": r[3], "step": r[4], "text": r[5],
                "via_llm": r[4] == "vision", "task": {"id": str(r[7]), "status": r[8], "result": r[9]} if r[7] else None}

    @api.get("/files/{id}/content", operation_id="file_content")
    def file_content(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        r = row(c, id)
        return Response((Path(deps.data_dir) / r[6]).read_bytes(), media_type=r[1],
                        headers={"content-disposition": f"attachment; filename*=UTF-8''{__import__('urllib.parse').parse.quote(r[0])}"})
