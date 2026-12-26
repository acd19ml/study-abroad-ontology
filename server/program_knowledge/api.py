# pyright: reportInvalidTypeForm=false
# 取值范围从投影读出，类型检查器不认运行时构造的 Literal
"""项目知识库的接口（实现设计 2.3）。请求字段的 title 用 BA-L1 的参数名称，基于模型的测试据此对应（implementation.md 2.1）。"""

from typing import Any, Literal
from uuid import UUID

from fastapi import Body, Depends, Path, Query, Request
from fastapi.responses import JSONResponse

from server import shapes, web
from server.activity import available
from server.program_knowledge import (CONFIRM, CONFIRM_ORIGINAL, CORRECT, CORRECTED, NO_LIMIT, QUERY, REQ, RESYNC, SYNC, VERIFY_AI,
                                      VERIFY_ITEM, item_keys, queries, returns, site, views)


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    # 取值范围写成内联的 enum（带 title），基于模型的测试据此取参数值
    Item = Literal[tuple(item_keys(p))]
    Mode = Literal[CONFIRM_ORIGINAL, CORRECTED]
    Limit = Literal["ps_word_limit", "ps_char_limit"]

    # 路径参数的 title 写所指实例的对象名称（基于模型的测试据此准备目标，新建类活动为所属实例）
    queries.register(app.state.query, {name: cfg["timezone"] for name, cfg in site.load_schools().items()},
                     {"conflict": p.object("冲突记录").id, "pending": p.object("待核对项").id, SYNC: SYNC, QUERY: QUERY}, SYNC)
    views.register(app.state.query)
    run, query = web.command, app.state.query.run

    @api.get("/programs", operation_id="program_list", responses=shapes.returns(returns.program_list(p)))
    def program_list(country: str | None = Query(None, title="国家或地区"), school: str | None = Query(None, title="学校"),
                     college: str | None = Query(None, title="学院"), name: str | None = Query(None, title="名称"),
                     closed: bool | None = Query(None, title="批次已截止"),
                     s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        out = query("program_list", s, c, country=country, school=school, college=college, name=name, closed=closed)
        out["actions"] = {RESYNC: available(p, app.state.registry, c, RESYNC, None, s)}
        return out

    @api.get("/programs/sync", operation_id="sync_progress", responses=shapes.returns(returns.sync_progress()))
    def sync_progress(s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        """最近一次同步官网的进度；从没同步过的为空。"""
        return query("sync_progress", s, c)

    @api.get("/pending-causes", operation_id="pending_causes")
    def pending_causes(s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        """没能从官网取得、又不归顾问处理的要求：同一学校、同一原因合为一行。"""
        return query("pending_causes", s, c)

    @api.get("/programs/{id}", operation_id="program_detail", responses=shapes.returns(returns.program_detail(p, queries.REQ_COLS, queries.CHILDREN)))
    def program_detail(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        d = query("program_detail", s, c, id=id)
        if d is None:
            raise web.NotVisible()
        reg = app.state.registry
        for q in d["requirements"]:  # 每个实例上能做的业务活动（界面约定 Q-138），页面据此决定按钮可不可用
            target = (REQ, q["id"])
            q["actions"] = {aid: available(p, reg, c, aid, target, s) for aid in (VERIFY_AI, CORRECT)}
            for x in q["pending"]:
                x["actions"] = {VERIFY_ITEM: available(p, reg, c, VERIFY_ITEM, target, s, {"要求项": x["item"]})}
            for x in q["conflicts"]:
                x["actions"] = {CONFIRM: available(p, reg, c, CONFIRM, ("冲突记录", x["id"]), s)}
        return d

    @api.post("/programs/resync", operation_id="request_resync")
    def request_resync(request: Request, s=Depends(app.state.dep_subject)):
        def one_at_a_time(c):  # 同时只跑一次：重复同步会重复抓取、重复花大模型费用
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (RESYNC,))
            if (query("sync_progress", s, c) or {}).get("running"):
                return JSONResponse({"kind": "running", "detail": "正在同步官网，完成后才能再次发起"}, status_code=409)
        return run(request, RESYNC, None, {}, before=one_at_a_time)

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
    def confirm_conflict(request: Request, id: UUID = Path(title="冲突记录"),
                         value: int | Literal[NO_LIMIT] | None = Body(None, embed=True, title="网申系统中核实的值")):
        return run(request, CONFIRM, ("冲突记录", str(id)), {"网申系统中核实的值": value})
