"""项目知识库的接口（实现设计 2.3）。请求字段的 title 用 BA-L1 的参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""

from typing import Any, Literal
from uuid import UUID

from fastapi import Body, Depends, Path, Request
from fastapi.responses import JSONResponse

from server import web
from server.activity import available
from server.program_knowledge import queries, site
from server.program_knowledge import (CONFIRM, CONFIRM_ORIGINAL, CORRECT, CORRECTED, KEEP_BOTH, NO_LIMIT, REQ, RESYNC,
                                      UPDATE_CORRECTION, VERIFY_AI, VERIFY_ITEM, InputError, item_keys)


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    # 取值范围写成内联的 enum（带 title），基于模型的测试据此取参数值
    Item = Literal[tuple(item_keys(p))]
    Mode = Literal[CONFIRM_ORIGINAL, CORRECTED]
    Plan = Literal[KEEP_BOTH, UPDATE_CORRECTION]
    Limit = Literal["ps_word_limit", "ps_char_limit"]

    # 路径参数的 title 写所指实例的对象名称（基于模型的测试据此准备目标，新建类活动为所属实例）
    def run(request, aid, target, inputs):
        try:
            return web.command(request, aid, target, inputs)
        except InputError as ex:
            return JSONResponse({"kind": "input", "activity_id": aid, "detail": str(ex)}, status_code=422)

    kinds = {"conflict": p.object("冲突记录").id, "pending": p.object("待核对项").id}
    app.state.workbench_providers.append(("program_knowledge", lambda s, c: queries.workbench_items(c, kinds)))

    timezones = {name: cfg["timezone"] for name, cfg in site.load_schools().items()}

    @api.get("/programs", operation_id="program_list")
    def program_list(country: str | None = None, school: str | None = None, s=Depends(app.state.dep_subject),
                     c=Depends(app.state.dep_conn)):
        out = queries.program_list(c, app.state.clock(), timezones, country, school)
        out["actions"] = {RESYNC: available(p, c, RESYNC, None, (s.user_id, s.role))}
        return out

    @api.get("/programs/{id}", operation_id="program_detail")
    def program_detail(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        d = queries.program_detail(c, id)
        if d is None:
            raise web.NotVisible()
        actor = (s.user_id, s.role)
        for q in d["requirements"]:  # 每个实例上能做的业务活动（界面约定 Q-138），页面据此决定按钮可不可用
            target = (REQ, q["id"])
            q["actions"] = {aid: available(p, c, aid, target, actor) for aid in (VERIFY_AI, CORRECT)}
            for x in q["pending"]:
                x["actions"] = {VERIFY_ITEM: available(p, c, VERIFY_ITEM, target, actor, {"要求项": x["item"]})}
            for x in q["conflicts"]:
                x["actions"] = {CONFIRM: available(p, c, CONFIRM, ("冲突记录", x["id"]), actor)}
        return d

    @api.post("/programs/resync", operation_id="request_resync")
    def request_resync(request: Request):
        return run(request, RESYNC, None, {})

    @api.post("/requirements/{id}/verify", operation_id="verify_ai_requirement")
    def verify_ai_requirement(request: Request, id: UUID = Path(title=REQ), fixes: dict[str, Any] = Body({}, embed=True, title="更正")):
        return run(request, VERIFY_AI, (REQ, str(id)), {"更正": fixes})

    # 偏离实现设计 2.3：要求项放在请求体，不按待核对行 ID 放路径（前置条件按“要求项”判断，跨项目的提交自然不成立）
    @api.post("/requirements/{id}/pending-items/verify", operation_id="verify_requirement_item")
    def verify_requirement_item(request: Request, id: UUID = Path(title=REQ), item: Item = Body(embed=True, title="要求项"),
                                mode: Mode = Body(embed=True, title="核对方式"),
                                value: str | None = Body(None, embed=True, title="核实后的值"),
                                page: str = Body(embed=True, title="官网依据")):
        return run(request, VERIFY_ITEM, (REQ, str(id)),
                   {"要求项": item, "核对方式": mode, "核实后的值": value, "官网依据": page})

    @api.post("/requirements/{id}/manual-corrections", operation_id="record_manual_correction")
    def record_manual_correction(request: Request, id: UUID = Path(title=REQ), item: Limit = Body(embed=True, title="修正的要求项"),
                                 value: int | Literal[NO_LIMIT] = Body(embed=True, title="修正值")):
        return run(request, CORRECT, (REQ, str(id)), {"修正的要求项": item, "修正值": value})

    @api.post("/conflicts/{id}/confirm", operation_id="confirm_conflict")
    def confirm_conflict(request: Request, id: UUID = Path(title="冲突记录"), plan: Plan = Body(embed=True, title="选定方案"),
                         value: int | Literal[NO_LIMIT] | None = Body(None, embed=True, title="网申系统中核实的值")):
        return run(request, CONFIRM, ("冲突记录", str(id)), {"选定方案": plan, "网申系统中核实的值": value})
