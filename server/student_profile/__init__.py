"""学生与背景事实（A 类业务模块，模块设计 student_profile.md）：建立学生、录入与更正背景事实（工单 07 第 1 段）。

业务规则不在这里判断：约束（如成绩以成绩文件为准）、事件由业务活动入口按投影处理；这里只把顾问的输入落成要写的行。
输入的键用 BA-L1 的成员名称，取值用成员的取值编号（与接口、投影一致）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from server import rules
from server.calendar_day import local_day
from server.registration import ADAPTER, MODEL, Registry, Row, Writes
from server.scope import Scope
from server.student_profile import queries
from server.student_profile.extract import EXTRACT

CREATE = "act.apply.create_student"
CORRECT_STUDENT = "act.apply.correct_student"
RECORD = "act.apply.record_background_fact"
CORRECT = "act.apply.correct_background_fact"
ARCHIVE, AUTO_ARCHIVE = "act.apply.archive_student", "act.apply.auto_archive_student"
RESTORE, DELETE = "act.apply.restore_student", "act.apply.delete_student"
ACTIVITIES = [CREATE, CORRECT_STUDENT, RECORD, CORRECT, EXTRACT, ARCHIVE, AUTO_ARCHIVE, RESTORE, DELETE]
IDLE = "fact.apply.idle_two_years"
FACT = "背景事实"
SOURCE = "依据"  # 背景事实出发的多对多引用关系（Q-239）


def _now():
    return datetime.now(timezone.utc)


def register(reg: Registry, projection, clock=None, llm_client=None, db_url=None) -> None:
    from server.student_profile import extract
    clock = clock or _now
    reg.belongs("学生", "responsible_consultant_id")  # 每个顾问负责自己的学生（Q-278）
    reg.closes("status", "archived", "已归档", "资料都还在，由主管恢复后才能查看和办理")
    reg.names("学生", queries.shown_name)
    reg.hides(queries.codes, queries.names_of_codes)
    reg.gathers(EXTRACT)(extract.gather)
    reg.handles(EXTRACT)(extract.handler(clock))
    reg.provides(extract.TEMPLATE, ADAPTER)(extract.template_provider(db_url))
    reg.provides(extract.AI, MODEL)(extract.ai_provider(llm_client))

    def identity(i) -> dict:
        return {"applicant_type": i["学生身份"], "surname_en": i.get("英文姓"), "given_name_en": i.get("英文名")}

    @reg.handles(CORRECT_STUDENT)
    def correct_student(ctx):
        """三项一起改为提交的值，不留历史，不改申请（Q-307）。"""
        return Writes(rows=[Row("student", ctx.request.target[1], identity(ctx.request.inputs))])

    @reg.handles(CREATE)
    def create(ctx):
        i = ctx.request.inputs
        return Writes(rows=[Row("student", None, {
            "name": i["姓名"], "distinction": i.get("区分说明") or "", "study_status": i["学业状态"], **identity(i),
            "created_on": local_day(clock()), "responsible_consultant_id": ctx.request.actor[0]})])

    # ---------- 归档、恢复与删除（模块设计 2.6） ----------

    def two_years_ago():
        d = local_day(clock())
        return d.replace(year=d.year - 2, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - 2)
    scope = Scope(projection, reg.anchor, None)
    rules.register_system_param("两年前的今天", lambda p, target, conn: two_years_ago().isoformat())
    rules.register_system_param("最后一次业务变化", lambda p, target, conn: queries.last_change(conn, scope, target[1]))

    @reg.handles(ARCHIVE)
    @reg.handles(AUTO_ARCHIVE)
    def archive(ctx):
        """状态由入口转换，归档方式由模型固定写入。"""
        return Writes(rows=[Row("student", ctx.request.target[1], {"archived_at": clock()})])

    @reg.splits(AUTO_ARCHIVE)
    def idle_students(conn, p, inputs):
        """满两年没有业务变化的，每名一个任务；执行时前置条件再算一次。"""
        return [(("学生", str(sid)), {}) for sid in queries.in_service_since(conn, two_years_ago())
                if rules.fact(p, IDLE, ("学生", sid), conn).value == p.fact_by_id(IDLE).key_of("是")]

    @reg.handles(RESTORE)
    def restore(ctx):
        return Writes(rows=[Row("student", ctx.request.target[1], {"archived_at": None, "archive_mode": None})])

    @reg.handles(DELETE)
    def delete(ctx):
        """按引用的先后：清单引用稿件的版本，稿件引用申请，申请引用学生。"""
        owned = scope.under(ctx.conn, ctx.request.target[1])
        order = ("material_checklist", "ps_document", "application", "background_source_text", "background_fact", "student")
        return Writes(removes=[(t, pk) for t in order for pk in owned[t]])

    def changed(p, values, old=None) -> dict:
        """“背景事实已补充或更正”携带的数据：类别；成绩另有成绩类型。取值写名称。"""
        members = {m.column: m for m in p.object(FACT).members.values()}
        now = {**(old or {}), **values}
        return {members[c].name: members[c].name_of(now[c]) for c in ("category", "score_type") if now.get(c)}

    def link(p, fact_pk, text_pk):
        """事实依据的原文（Q-239）：返回关联表和一行关联的两端。"""
        t = p.association_of(FACT, SOURCE)
        ends = {v: k for k, v in p.association(t)["ends"].items()}
        return t, {ends[FACT]: str(fact_pk), ends["背景原文"]: str(text_pk)}

    def link_row(p, fact_pk, text_pk):
        t, ends = link(p, fact_pk, text_pk)
        return Row(t, None, ends)  # 插入一条关联

    @reg.handles(RECORD)
    def record(ctx):
        """新增一条背景事实：编号为该学生下一个序号（模块设计 2.5），记下依据的原文。
        成绩类同一成绩项只留一条：已有的直接覆盖分值、日期等，不新建、不记更正记录（Q-186、Q-188）；
        旧事实与旧原文的关联解除，旧原文不再被任何事实依据时删除（Q-239）。"""
        sid = ctx.request.target[1]
        inputs = dict(ctx.request.inputs)
        text_pk = inputs.pop(SOURCE, None)
        values = ctx.projection.columns(FACT, {k: v for k, v in inputs.items() if v is not None})
        if values.get("category") == "grade" and values.get("score_item"):
            same = ctx.conn.execute("SELECT id FROM background_fact WHERE student_id = %s AND category = 'grade' AND score_item = %s",
                                    (sid, values["score_item"])).fetchone()
            if same:
                cols = [c for c in ctx.projection.activity(RECORD).writes["background_fact"] if c != "fact_no"]
                w = Writes(rows=[Row("background_fact", same[0], {c: values.get(c) for c in cols})], payload=changed(ctx.projection, values))
                if text_pk is not None:
                    w.rows.append(link_row(ctx.projection, same[0], text_pk))
                    w.removes += _release_old_texts(ctx, same[0], text_pk)
                return w
        n = ctx.conn.execute("SELECT coalesce(max(fact_no::int), 0) + 1 FROM background_fact WHERE student_id = %s"
                             " AND fact_no ~ '^[0-9]+$'", (sid,)).fetchone()[0]
        if text_pk is None:
            return Writes(rows=[Row("background_fact", None, {"student_id": sid, "fact_no": str(n), **values})],
                          payload=changed(ctx.projection, values))
        # 关联要新事实的主键：先定主键再插入，两行一起交给入口
        fid = ctx.conn.execute("SELECT gen_random_uuid()").fetchone()[0]
        return Writes(rows=[Row("background_fact", None, {"id": fid, "student_id": sid, "fact_no": str(n), **values}),
                            link_row(ctx.projection, fid, text_pk)], payload=changed(ctx.projection, values))

    def _release_old_texts(ctx, fact_pk, keep_pk):
        """覆盖成绩：解除旧原文的关联；旧原文没有别的事实依据时删除（Q-239）。"""
        t, _ = link(ctx.projection, fact_pk, keep_pk)
        out = []
        for (old,) in ctx.conn.execute(f'SELECT background_source_text_id FROM "{t}" WHERE background_fact_id = %s'
                                       " AND background_source_text_id <> %s", (fact_pk, keep_pk)).fetchall():
            out.append((t, link(ctx.projection, fact_pk, old)[1]))
            others = ctx.conn.execute(f'SELECT 1 FROM "{t}" WHERE background_source_text_id = %s AND background_fact_id <> %s',
                                      (old, fact_pk)).fetchone()
            if others is None:
                out.append(("background_source_text", old))
        return out

    @reg.handles(CORRECT)
    def correct(ctx):
        """补充、更正或限定已有事实：改内容（及出处、分值），追加一条更正记录（时间、旧内容、新内容），记下依据的原文。"""
        fid = ctx.request.target[1]
        inputs = dict(ctx.request.inputs)
        text_pk = inputs.pop(SOURCE, None)
        old, category, grade = ctx.conn.execute("SELECT content, category, score_type FROM background_fact WHERE id = %s", (fid,)).fetchone()
        values = ctx.projection.columns(FACT, {k: v for k, v in inputs.items() if v is not None})
        rows = [Row("background_fact", fid, values),
                Row("background_fact_correction", None, {"background_fact_id": fid, "corrected_at": clock(),
                                                         "old_content": old, "new_content": values.get("content", old)})]
        if text_pk is not None:
            rows.append(link_row(ctx.projection, fid, text_pk))
        return Writes(rows=rows, payload=changed(ctx.projection, values, {"category": category, "score_type": grade}))
