# pyright: reportInvalidTypeForm=false
# 取值范围从投影读出，类型检查器不认运行时构造的 Literal
"""学生与背景事实的接口（实现设计 2.4；录入、更正各一个接口，Q-238）。请求字段的 title 用 BA-L1 的成员或参数名称，
基于模型的测试据此对应（implementation.md 2.1）；取值用成员的取值编号。"""
import uuid
from datetime import date
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Body, Depends, Path, Request
from fastapi.responses import JSONResponse

from server import control, files, tasks, web
from server.student_profile import CORRECT, CREATE, FACT, RECORD, SOURCE, queries
from server.student_profile.extract import EXTRACT, FACT_FIELDS

RUNS_AS_TASK = {"x-runs-as": "task"}  # 只登记任务，活动由任务入口以系统身份执行（Q-238）


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    fact, student = p.object(FACT), p.object("学生")
    subject, conn = app.state.dep_subject, app.state.dep_conn

    def keys(spec, member):
        return Literal[tuple(spec.members[member].values)]

    Status, Category, ScoreType = keys(student, "学业状态"), keys(fact, "类别"), keys(fact, "成绩类型")
    Module, Source = keys(fact, "考试类别"), keys(fact, "来源")
    categories = list(fact.members["类别"].values)
    api_name = {name: col for col, name in FACT_FIELDS.items()}

    def of_draft(draft, item, final):
        """确认草稿中的一条（Q-238）：查它待确认、执行活动、了结它在同一事务，并锁住草稿，同时确认的只成一次。
        返回交给 web.command 的前后两步；不是确认草稿的都为空。"""
        if draft is None:
            return {}

        def before(c):
            try:
                d = control.get(p, c, draft, lock=True)
            except control.NotFound:
                raise web.NotVisible()
            items = d["content"]["items"]
            if d["status"] != "pending" or item is None or not 0 <= item < len(items) or items[item]["status"] != "pending":
                return JSONResponse({"kind": "draft_handled", "detail": "这一条已经处理过"}, status_code=409)

        def after(c, s, receipt):
            control.settle(c, draft, item, "confirmed", s.user_id, final, receipt)
        return {"before": before, "after": after}

    def source_of(c, draft, sid_sql, sid_arg):
        """草稿所依据的背景原文（标识：学生、粘贴时间），确认时记为事实依据的原文（Q-239）。"""
        if draft is None:
            return None
        try:
            pasted = control.get(p, c, draft)["content"].get("背景原文", {}).get("粘贴时间")
        except control.NotFound:
            raise web.NotVisible()
        row = c.execute(f"SELECT t.id FROM background_source_text t WHERE t.student_id = ({sid_sql}) AND t.pasted_at = %s",
                        (sid_arg, pasted)).fetchone() if pasted else None
        return str(row[0]) if row else None

    def files_of(c, sid_sql, sid_arg):
        return {str(i): f for i, f in c.execute(f"SELECT id, file_id FROM background_source_text WHERE student_id = ({sid_sql})"
                                                 " AND file_id IS NOT NULL", (sid_arg,))}

    def discard_files(c, receipt, before):
        """删掉的背景原文的原始文件：没有别处再用就删除（旧成绩文件不保留，Q-188、Q-239）。"""
        if isinstance(receipt, dict):
            gone = [before[t] for t in receipt.get("removed", {}).get("background_source_text", []) if t in before]
            if gone:
                files.discard(c, app.state.data_dir, gone)
                c.commit()
        return receipt

    def todo(s, c):
        """工作台：提取出来还没处理完的背景事实草稿（草稿不过期，一直列着）。"""
        for x in control.pending(c, EXTRACT):
            d, st = control.get(p, c, x["id"]), queries.student_detail(c, UUID(x["object_pk"]), categories)
            if st is not None:
                yield {"source": "student_profile", "category": "facts_draft", "kind": EXTRACT, "record": x["id"], "at": x["created_at"],
                       "title": st["name"], "link": f"/students/{x['object_pk']}/background",
                       "data": {"count": sum(i["status"] == "pending" for i in d["content"]["items"])}}

    app.state.workbench_providers.append(("student_profile", todo))

    @api.get("/students", operation_id="student_list")
    def student_list(s=Depends(subject), c=Depends(conn)):
        return queries.student_list(c)

    @api.get("/students/{id}", operation_id="student_detail")
    def student_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        d = queries.student_detail(c, id, categories)
        if d is None:
            raise web.NotVisible()
        d["drafts"] = [x for x in control.pending(c, EXTRACT) if x["object_pk"] == str(id)]
        return d

    @api.post("/students", operation_id="create_student")
    def create_student(request: Request, name: str = Body(embed=True, title="姓名", min_length=1),
                       study_status: Status = Body(embed=True, title="学业状态")):
        try:
            return web.command(request, CREATE, None, {"姓名": name, "学业状态": study_status})
        except psycopg.errors.UniqueViolation:  # 标识为姓名 + 建档日期（Q-177），数据库唯一约束
            return JSONResponse({"kind": "duplicate", "detail": "今天已建过同姓名的学生：请在姓名后加区分，或确认是否重复建档"},
                                status_code=409)

    # 新建类活动：路径参数指所属实例（学生）。draft、item：确认的是哪份草稿的哪一条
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
                               test_module: Module | None = Body(None, embed=True, title="考试类别"),
                               draft: UUID | None = Body(None, embed=True), item: int | None = Body(None, embed=True),
                               s=Depends(subject), c=Depends(conn)):
        inputs = {"类别": category, "内容": content, "来源": source, "出处": provenance, "成绩类型": score_type, "成绩项": score_item,
                  "分值": score, "考试日期": test_date, "签发日期": report_issue_date, "成绩单编号": report_number,
                  "考试类别": test_module}
        if (src := source_of(c, draft, "%s", id)) is not None:
            inputs[SOURCE] = src
        before = files_of(c, "%s", id)
        return discard_files(c, web.command(request, RECORD, ("学生", str(id)), inputs, **of_draft(draft, item, inputs)), before)

    @api.post("/background-facts/{id}/corrections", operation_id="correct_background_fact")
    def correct_background_fact(request: Request, id: UUID = Path(title=FACT),
                                content: str = Body(embed=True, title="内容", min_length=1),
                                provenance: str | None = Body(None, embed=True, title="出处"),
                                score: float | None = Body(None, embed=True, title="分值"),
                                draft: UUID | None = Body(None, embed=True), item: int | None = Body(None, embed=True),
                                s=Depends(subject), c=Depends(conn)):
        inputs = {"内容": content, "出处": provenance, "分值": score}
        if (src := source_of(c, draft, "SELECT student_id FROM background_fact WHERE id = %s", id)) is not None:
            inputs[SOURCE] = src
        return web.command(request, CORRECT, (FACT, str(id)), inputs, **of_draft(draft, item, inputs))

    @api.post("/students/{id}/fact-extractions", operation_id="extract_background_facts", openapi_extra=RUNS_AS_TASK)
    def extract_background_facts(id: UUID = Path(title="学生"), text: str | None = Body(None, embed=True, title="原文"),
                                 file: UUID | None = Body(None, embed=True, title="文件"), s=Depends(subject), c=Depends(conn)):
        """粘贴文本或已上传的文件（二选一），登记提取任务；文件等解析任务完成后再提取（任务依赖）。返回任务 ID。"""
        if (text is None or not text.strip()) == (file is None):
            return JSONResponse({"kind": "input", "detail": "请粘贴文本或选择一个已上传的文件（二选一）"}, status_code=422)
        if c.execute("SELECT 1 FROM student WHERE id = %s", (id,)).fetchone() is None:
            raise web.NotVisible()
        after, inputs = [], {"原文": text}
        if file is not None:
            parse = c.execute("SELECT id FROM task WHERE kind = 'file_parse' AND object_pk = %s", (str(file),)).fetchone()
            if parse is None:
                raise web.NotVisible()
            after, inputs = [str(parse[0])], {"文件": str(file)}
        tid = tasks.enqueue(c, "activity", {"activity_id": EXTRACT, "target": ["学生", str(id)], "inputs": inputs},
                            f"extract:{id}:{uuid.uuid4()}", after=after, obj=("student", str(id)))
        return {"task": tid}

    @api.get("/fact-extractions/{id}", operation_id="fact_extraction")
    def fact_extraction(id: UUID, s=Depends(subject), c=Depends(conn)):
        """草稿各条（事实按接口字段与取值编号给出，确认时原样提交）、待追问、给你的事项、编造请求。"""
        try:
            d = control.get(p, c, id)
        except control.NotFound:
            raise web.NotVisible()
        for it in d["content"]["items"]:
            f = {k: v for k, v in (it.get("事实") or {}).items() if k in fact.members}
            it["fact"] = {api_name[n]: (fact.members[n].key_of(v) if isinstance(v, str) else v) for n, v in f.items() if n in api_name}
        return d

    @api.post("/fact-extractions/{id}/discard", operation_id="discard_fact_extraction")
    def discard_fact_extraction(id: UUID, item: int | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """丢弃一条（item），或整份。"""
        try:
            control.discard(c, id, s.user_id, item)
        except control.NotFound:
            raise web.NotVisible()
        except control.AlreadyHandled:
            return JSONResponse({"kind": "draft_handled", "detail": "已经处理过"}, status_code=409)
        return control.get(p, c, id)
