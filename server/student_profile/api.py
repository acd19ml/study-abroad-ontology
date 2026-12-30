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

from server import control, files, notify, rules, shapes, tasks, web
from server.student_profile import ARCHIVE, CORRECT, CORRECT_STUDENT, CREATE, DELETE, FACT, RECORD, RESTORE, SOURCE, queries, returns, views
from server.student_profile.extract import EXTRACT, FACT_FIELDS

RUNS_AS_TASK = {"x-runs-as": "task"}  # 只登记任务，活动由任务入口以系统身份执行（Q-238）


def mount(app) -> None:
    api, p = app.state.api, app.state.projection
    fact, student = p.object(FACT), p.object("学生")
    subject, conn, q = app.state.dep_subject, app.state.dep_conn, app.state.query
    query = q.run
    queries.register(q, EXTRACT, list(app.state.projection.object("背景事实").members["类别"].values))
    views.register(q)

    def keys(spec, member):
        return Literal[tuple(spec.members[member].values)]

    Status, Who, Category, ScoreType = keys(student, "学业状态"), keys(student, "学生身份"), keys(fact, "类别"), keys(fact, "成绩类型")
    Module, Source = keys(fact, "考试类别"), keys(fact, "来源")
    api_name = {name: col for col, name in FACT_FIELDS.items()}

    def draft_of(s, c, draft, obj=None, pk=None):
        """草稿，须在当前用户的范围内；给出 (obj, pk) 时须是为它所属的学生提取的。"""
        try:
            d = control.get(p, c, draft)
        except control.NotFound:
            raise web.NotVisible()
        q.writable(s, c, *d["target"])
        if obj and str(d["target"][1]) not in {str(x) for x in rules.reach(p, (obj, str(pk)), "学生", c)}:
            raise web.NotVisible()
        return d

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

    def source_of(s, c, draft, obj, pk, sid_sql, sid_arg):
        """草稿所依据的背景原文（标识：学生、粘贴时间），确认时记为事实依据的原文（Q-239）。"""
        if draft is None:
            return None
        pasted = draft_of(s, c, draft, obj, pk)["content"].get("背景原文", {}).get("粘贴时间")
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
                files.discard(c, gone)
                c.commit()
        return receipt

    @api.get("/students", operation_id="student_list")
    def student_list(status: Literal["in_service", "archived"] | None = None, s=Depends(subject), c=Depends(conn)):
        """缺省只列服务中的；已归档的须有查看它们的权限。"""
        return query("student_list", s, c, status=status)

    @api.get("/students/same-name", operation_id="same_name_students")
    def same_name_students(name: str, s=Depends(subject), c=Depends(conn)):
        """自己名下的同名学生，包括已归档的。"""
        return query("same_name_students", s, c, name=name)

    @api.get("/students/{id}/archive-impact", operation_id="archive_impact")
    def archive_impact(id: UUID, s=Depends(subject), c=Depends(conn)):
        """归档前列出准备中的申请。"""
        return query("archive_impact", s, c, id=id)

    @api.get("/students/{id}/deletion-impact", operation_id="deletion_impact")
    def deletion_impact(id: UUID, s=Depends(subject), c=Depends(conn)):
        """删除前列出会删除多少资料。"""
        return query("deletion_impact", s, c, id=id)

    @api.post("/students/{id}/archive", operation_id="archive_student")
    def archive_student(request: Request, id: UUID = Path(title="学生")):
        return web.command(request, ARCHIVE, ("学生", str(id)), {})

    @api.post("/students/{id}/restore", operation_id="restore_student")
    def restore_student(request: Request, id: UUID = Path(title="学生")):
        return web.command(request, RESTORE, ("学生", str(id)), {})

    @api.post("/students/{id}/delete", operation_id="delete_student")
    def delete_student(request: Request, id: UUID = Path(title="学生")):
        """姓名留在这次的运行记录中，观测台据此继续隐去，满保存期随原文删除（模块设计 2.6）。"""
        inputs: dict = {}
        return web.command(request, DELETE, ("学生", str(id)), inputs, before=lambda c: inputs.update(queries.names_of(c, id)))

    @api.get("/students/{id}", operation_id="student_detail", responses=shapes.returns(returns.student_detail(p, queries.FACT_COLS)))
    def student_detail(id: UUID, s=Depends(subject), c=Depends(conn)):
        return query("student_detail", s, c, id=id)

    def identity(who, surname, given) -> dict:
        return {"学生身份": who, "英文姓": (surname or "").strip() or None, "英文名": (given or "").strip() or None}

    @api.post("/students/{id}/corrections", operation_id="correct_student")
    def correct_student(request: Request, id: UUID = Path(title="学生"), applicant_type: Who = Body(embed=True, title="学生身份"),
                        surname_en: str | None = Body(None, embed=True, title="英文姓"),
                        given_name_en: str | None = Body(None, embed=True, title="英文名")):
        return web.command(request, CORRECT_STUDENT, ("学生", str(id)), identity(applicant_type, surname_en, given_name_en))

    @api.post("/students", operation_id="create_student")
    def create_student(request: Request, name: str = Body(embed=True, title="姓名", min_length=1),
                       study_status: Status = Body(embed=True, title="学业状态"),
                       applicant_type: Who = Body("non_local", embed=True, title="学生身份"),
                       surname_en: str | None = Body(None, embed=True, title="英文姓"),
                       given_name_en: str | None = Body(None, embed=True, title="英文名"),
                       distinction: str | None = Body(None, embed=True, title="区分说明"), s=Depends(subject)):
        name = name.strip()
        inputs: dict = {"姓名": name, "学业状态": study_status, "区分说明": (distinction or "").strip() or None,
                        **identity(applicant_type, surname_en, given_name_en)}

        def count(c):  # 在核对幂等键之后算：同一请求重试时取原回执
            inputs["同名学生数"] = queries.same_name(c, s.user_id, name)
        try:
            return web.command(request, CREATE, None, inputs, before=count)
        except psycopg.errors.UniqueViolation:  # 标识为负责顾问、姓名、区分说明（Q-294），数据库唯一约束
            return JSONResponse({"kind": "duplicate", "detail": "你名下已有同名学生：是同一个人就打开已有的，不是就填写与他们不同的区分说明"},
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
        q.writable(s, c, "学生", id)
        inputs = {"类别": category, "内容": content, "来源": source, "出处": provenance, "成绩类型": score_type, "成绩项": score_item,
                  "分值": score, "考试日期": test_date, "签发日期": report_issue_date, "成绩单编号": report_number,
                  "考试类别": test_module}
        if (src := source_of(s, c, draft, "学生", id, "%s", id)) is not None:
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
        q.writable(s, c, FACT, id)
        inputs = {"内容": content, "出处": provenance, "分值": score}
        if (src := source_of(s, c, draft, FACT, id, "SELECT student_id FROM background_fact WHERE id = %s", id)) is not None:
            inputs[SOURCE] = src
        return web.command(request, CORRECT, (FACT, str(id)), inputs, **of_draft(draft, item, inputs))

    @api.post("/students/{id}/fact-extractions", operation_id="extract_background_facts", openapi_extra=RUNS_AS_TASK)
    def extract_background_facts(id: UUID = Path(title="学生"), text: str | None = Body(None, embed=True, title="原文"),
                                 file: UUID | None = Body(None, embed=True, title="文件"), s=Depends(subject), c=Depends(conn)):
        """粘贴文本或已上传的文件（二选一），登记提取任务；文件等解析任务完成后再提取（任务依赖）。返回任务 ID。"""
        q.writable(s, c, "学生", id)
        if (text is None or not text.strip()) == (file is None):
            return JSONResponse({"kind": "input", "detail": "请粘贴文本或选择一个已上传的文件（二选一）"}, status_code=422)
        after, inputs = [], {"原文": text}
        if file is not None:
            parse = queries.parse_task(c, file) if q.context(s, c, own=True).file(file) else None
            if parse is None:
                raise web.NotVisible()
            after, inputs = [parse], {"文件": str(file)}
        tid = tasks.enqueue(c, "activity", {"activity_id": EXTRACT, "target": ["学生", str(id)], "inputs": inputs},
                            f"extract:{id}:{uuid.uuid4()}", after=after, obj=("student", str(id)),
                            initiator=(s.user_id, app.state.registry.grants.activity(EXTRACT)))
        return {"task": tid}

    @api.get("/fact-extractions/{id}", operation_id="fact_extraction")
    def fact_extraction(id: UUID, s=Depends(subject), c=Depends(conn)):
        """草稿各条（事实按接口字段与取值编号给出，确认时原样提交）、待追问、给你的事项、编造请求。"""
        d = query("fact_extraction", s, c, id=id)
        for it in d["content"]["items"]:
            f = {k: v for k, v in (it.get("事实") or {}).items() if k in fact.members}
            it["fact"] = {api_name[n]: (fact.members[n].key_of(v) if isinstance(v, str) else v) for n, v in f.items() if n in api_name}
        return d

    @api.post("/fact-extractions/{id}/discard", operation_id="discard_fact_extraction")
    def discard_fact_extraction(id: UUID, item: int | None = Body(None, embed=True), s=Depends(subject), c=Depends(conn)):
        """丢弃一条（item），或整份。"""
        draft_of(s, c, id)
        try:
            control.discard(c, id, s.user_id, item)
        except control.AlreadyHandled:
            return JSONResponse({"kind": "draft_handled", "detail": "已经处理过"}, status_code=409)
        notify.note(c, [control.record_of(c, id)])
        app.state.notifier.publish(c)
        return control.get(p, c, id)
