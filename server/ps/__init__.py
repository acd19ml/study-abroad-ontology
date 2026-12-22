"""PS 稿件（A 类业务模块，模块设计 ps.md）：上传版本、计数、检查与重新检查、学生核对与最终确认及撤销。

业务规则不在这里判断：前置条件、约束、状态转换和事件由业务活动入口按投影处理；检查的结论按 BA-L1 的口径
“是否超长”由 rules 现算，这里只把结果写进事实表。输入的键用 BA-L1 的成员或参数名称。
"""
from __future__ import annotations

from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from server import rules
from server.activity import InputError, Registry, Row, Writes
from server.calendar_day import local_day
from server.ps.extensions.count import count

VERSION = "PS 版本"
UPLOAD_STUDENT = "act.apply.upload_student_edit"
UPLOAD_MANUAL = "act.apply.upload_manual_draft"
CHECK = "act.apply.check_ps"
RECHECK = "act.apply.recheck_ps"
REVIEW = "act.apply.record_student_review"
UNDO_REVIEW = "act.apply.undo_student_review"
FINAL = "act.apply.record_final_confirmation"
UNDO_FINAL = "act.apply.undo_final_confirmation"
ACTIVITIES = [UPLOAD_STUDENT, UPLOAD_MANUAL, CHECK, RECHECK, REVIEW, UNDO_REVIEW, FINAL, UNDO_FINAL]
OVER_LIMIT = "fact.apply.ps_over_limit"
EVT_CHECKED = "evt.apply.ps_checked"
EVT_VOIDED = "evt.apply.ps_final_confirmation_voided"
VOIDED_BY_RECHECK = "重新检查超长"  # 与顾问自己撤销的区分开（事件内容的“原因”）


def _now():
    return datetime.now(timezone.utc)


def counts(body: str, answers: list[str] | None) -> tuple[tuple[int, int], list[tuple[int, int]]]:
    """全文计数与各回答计数；按要点分别作答的，全文为各回答之和（BR-40）。"""
    per = [count(a) for a in answers or []]
    total = (sum(w for w, _ in per), sum(c for _, c in per)) if per else count(body)
    return total, per


def register(reg: Registry, projection, clock=None) -> None:
    clock = clock or _now

    def upload(ctx):
        """上传一个版本（模块设计 2.1）：没有稿件时先建稿件；版本号接着已有的最大版本号；按扩展点计数。
        稿件行总在写入之列（已有时不改列），入口据此定事件的所属实例。"""
        aid, i = ctx.request.target[1], ctx.request.inputs
        body = (i.get("正文") or "").strip()
        if not body:
            raise InputError("正文为空：请先核对解析出的正文")
        answers = [a.strip() for a in i.get("回答") or []]
        ctx.conn.execute("SELECT 1 FROM application WHERE id = %s FOR UPDATE", (aid,))  # 先锁申请、再锁稿件（2.4）
        doc = ctx.conn.execute("SELECT id FROM ps_document WHERE application_id = %s FOR UPDATE", (aid,)).fetchone()
        if doc is None:
            did = ctx.conn.execute("SELECT gen_random_uuid()").fetchone()[0]
            rows, no = [Row("ps_document", None, {"id": did, "application_id": aid})], 1
        else:
            did = doc[0]
            no = ctx.conn.execute("SELECT coalesce(max(version_no), 0) + 1 FROM ps_version WHERE ps_document_id = %s",
                                  (did,)).fetchone()[0]
            rows = [Row("ps_document", did, {})]
        (words, chars), per = counts(body, answers)
        vid = ctx.conn.execute("SELECT gen_random_uuid()").fetchone()[0]
        rows.append(Row("ps_version", None, {"id": vid, "ps_document_id": did, "version_no": no, "body": body,
                                             "source_file_id": i.get("原始文件"), "word_count": words, "char_count": chars}))
        rows += [Row("ps_answer", None, {"ps_version_id": vid, "seq": n, "answer_text": a, "word_count": w})
                 for n, (a, (w, _)) in enumerate(zip(answers, per), 1)]
        return Writes(rows=rows)

    reg.handles(UPLOAD_STUDENT)(upload)
    reg.handles(UPLOAD_MANUAL)(upload)

    def check(ctx, recheck: bool):
        """检查、重新检查（模块设计 2.2）：按口径“是否超长”现算，写事实表（重查覆盖原有的一行），再写版本行本身，
        入口按事实表的取值选状态转换。原已最终确认而变为超长的，声明“最终确认失效”。"""
        vid = ctx.request.target[1]
        fv, basis = rules.compute(projection, OVER_LIMIT, (VERSION, vid), ctx.conn)
        if fv.value is None:
            raise RuntimeError(f"PS 版本 {vid} 的是否超长缺信息：{fv.missing}")  # 口径有 else，不应发生
        old = ctx.conn.execute("SELECT id FROM fact_ps_over_limit WHERE ps_version_id = %s", (vid,)).fetchone()
        vals = {"value": fv.value, "basis": Jsonb(basis), "computed_at": clock()}
        rows = [Row("fact_ps_over_limit", old[0], vals) if old else
                Row("fact_ps_over_limit", None, {"ps_version_id": vid, **vals}),
                Row("ps_version", vid, {})]
        events, payload = None, {}
        if recheck:
            was = ctx.conn.execute("SELECT status FROM ps_version WHERE id = %s", (vid,)).fetchone()[0]
            voided = was == "student_final_confirmed" and fv.value == "yes"
            events = [EVT_CHECKED] + ([EVT_VOIDED] if voided else [])
            payload = {"原因": VOIDED_BY_RECHECK} if voided else {}
        return Writes(rows=rows, events=events, payload=payload)

    reg.handles(CHECK)(lambda ctx: check(ctx, False))
    reg.handles(RECHECK)(lambda ctx: check(ctx, True))

    @reg.handles(REVIEW)
    def record_review(ctx):
        """记录学生核对确认（模块设计 2.3）：日期默认为今天。"""
        on = ctx.request.inputs.get("核对日期") or local_day(clock())
        return Writes(rows=[Row("ps_version", ctx.request.target[1], {"student_reviewed_on": on})])

    @reg.handles(UNDO_REVIEW)
    def undo_review(ctx):
        return Writes(rows=[Row("ps_version", ctx.request.target[1], {"student_reviewed_on": None})])

    for aid in (FINAL, UNDO_FINAL):  # 只有状态转换和事件；写版本行本身，入口按它做状态转换
        reg.handles(aid)(lambda ctx: Writes(rows=[Row("ps_version", ctx.request.target[1], {})]))
