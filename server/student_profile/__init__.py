"""学生与背景事实（A 类业务模块，模块设计 student_profile.md）：建立学生、录入与更正背景事实（工单 07 第 1 段）。

业务规则不在这里判断：约束（如成绩以成绩文件为准）、事件由业务活动入口按投影处理；这里只把顾问的输入落成要写的行。
输入的键用 BA-L1 的成员名称，取值用成员的取值编号（与接口、投影一致）。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from server.activity import Registry, Row, Writes

CREATE = "act.apply.create_student"
RECORD = "act.apply.record_background_fact"
CORRECT = "act.apply.correct_background_fact"
EXTRACT = "act.apply.extract_background_facts"
ACTIVITIES = [CREATE, RECORD, CORRECT]
FACT = "背景事实"
# 建档日期按机构所在地（顾问在境内）；部署时可配置
TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Shanghai"))


def _now():
    return datetime.now(timezone.utc)


def register(reg: Registry, projection, clock=None) -> None:
    clock = clock or _now

    @reg.handles(CREATE)
    def create(ctx):
        i = ctx.request.inputs
        return Writes(rows=[Row("student", None, {
            "name": i["姓名"].strip(), "study_status": i["学业状态"],
            "created_on": clock().astimezone(TZ).date(), "responsible_consultant_id": ctx.request.actor[0]})])

    @reg.handles(RECORD)
    def record(ctx):
        """新增一条背景事实：编号为该学生下一个序号（模块设计 2.3）。"""
        sid = ctx.request.target[1]
        n = ctx.conn.execute("SELECT coalesce(max(fact_no::int), 0) + 1 FROM background_fact WHERE student_id = %s"
                             " AND fact_no ~ '^[0-9]+$'", (sid,)).fetchone()[0]
        values = ctx.projection.columns(FACT, {k: v for k, v in ctx.request.inputs.items() if v is not None})
        return Writes(rows=[Row("background_fact", None, {"student_id": sid, "fact_no": str(n), **values})])

    @reg.handles(CORRECT)
    def correct(ctx):
        """补充、更正或限定已有事实：改内容（及出处、分值），追加一条更正记录（时间、旧内容、新内容）。"""
        fid = ctx.request.target[1]
        old = ctx.conn.execute("SELECT content FROM background_fact WHERE id = %s", (fid,)).fetchone()[0]
        values = ctx.projection.columns(FACT, {k: v for k, v in ctx.request.inputs.items() if v is not None})
        return Writes(rows=[Row("background_fact", fid, values),
                            Row("background_fact_correction", None, {"background_fact_id": fid, "corrected_at": clock(),
                                                                     "old_content": old, "new_content": values.get("content", old)})])
