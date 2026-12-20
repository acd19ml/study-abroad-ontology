"""学生与背景事实的接口（实现设计 2.4；录入、更正各一个接口，Q-238）。请求字段的 title 用 BA-L1 的成员或参数名称，
基于模型的测试据此对应（implementation.md 2.1）；取值用成员的取值编号。"""
from datetime import date
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Body, Depends, Path, Request
from fastapi.responses import JSONResponse

from server import web
from server.student_profile import CORRECT, CREATE, FACT, RECORD, queries


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    fact, student = p.object(FACT), p.object("学生")

    def keys(spec, member):
        return Literal[tuple(spec.members[member].values)]

    Status, Category, ScoreType = keys(student, "学业状态"), keys(fact, "类别"), keys(fact, "成绩类型")
    Module, Source = keys(fact, "考试类别"), keys(fact, "来源")
    categories = list(fact.members["类别"].values)

    @api.get("/students", operation_id="student_list")
    def student_list(s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        return queries.student_list(c)

    @api.get("/students/{id}", operation_id="student_detail")
    def student_detail(id: UUID, s=Depends(app.state.dep_subject), c=Depends(app.state.dep_conn)):
        d = queries.student_detail(c, id, categories)
        if d is None:
            raise web.NotVisible()
        return d

    @api.post("/students", operation_id="create_student")
    def create_student(request: Request, name: str = Body(embed=True, title="姓名", min_length=1),
                       study_status: Status = Body(embed=True, title="学业状态")):
        try:
            return web.command(request, CREATE, None, {"姓名": name, "学业状态": study_status})
        except psycopg.errors.UniqueViolation:  # 标识为姓名 + 建档日期（Q-177），数据库唯一约束
            return JSONResponse({"kind": "duplicate", "detail": "今天已建过同姓名的学生：请在姓名后加区分，或确认是否重复建档"},
                                status_code=409)

    # 新建类活动：路径参数指所属实例（学生）
    @api.post("/students/{id}/background-facts", operation_id="record_background_fact")
    def record_background_fact(request: Request, id: UUID = Path(title="学生"),
                               category: Category = Body(embed=True, title="类别"),
                               content: str = Body(embed=True, title="内容", min_length=1),
                               source: Source = Body(embed=True, title="来源"),
                               provenance: str | None = Body(None, embed=True, title="出处"),
                               score_type: ScoreType | None = Body(None, embed=True, title="成绩类型"),
                               score_item: str | None = Body(None, embed=True, title="成绩项"),
                               score: float | None = Body(None, embed=True, title="分值"),
                               test_date: date | None = Body(None, embed=True, title="考试日期"),
                               report_issue_date: date | None = Body(None, embed=True, title="签发日期"),
                               report_number: str | None = Body(None, embed=True, title="成绩单编号"),
                               test_module: Module | None = Body(None, embed=True, title="考试类别")):
        return web.command(request, RECORD, ("学生", str(id)), {
            "类别": category, "内容": content, "来源": source, "出处": provenance, "成绩类型": score_type, "成绩项": score_item,
            "分值": score, "考试日期": test_date, "签发日期": report_issue_date, "成绩单编号": report_number, "考试类别": test_module})

    @api.post("/background-facts/{id}/corrections", operation_id="correct_background_fact")
    def correct_background_fact(request: Request, id: UUID = Path(title=FACT),
                                content: str = Body(embed=True, title="内容", min_length=1),
                                provenance: str | None = Body(None, embed=True, title="出处"),
                                score: float | None = Body(None, embed=True, title="分值")):
        return web.command(request, CORRECT, (FACT, str(id)), {"内容": content, "出处": provenance, "分值": score})
