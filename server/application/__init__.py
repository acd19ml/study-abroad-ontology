"""申请与递交（A 类业务模块，模块设计 application.md）：建立申请、目标批次、申请材料清单与客户确认、递交、放弃与恢复。

业务规则不在这里判断：前置条件、约束、状态转换和事件由业务活动入口按投影处理；这里只把顾问的输入落成要写的行。
输入的键用 BA-L1 的成员或参数名称。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from server import rules
from server.activity import InputError, Registry, Row, Writes
from server.calendar_day import local_day

APP = "申请"
INTENTION = "act.apply.record_intention"
CHANGE_ROUND = "act.apply.change_target_round"
ACK_CHANGES = "act.apply.acknowledge_requirement_changes"
MARK_FINAL = "act.apply.mark_other_materials_final"
UNMARK_FINAL = "act.apply.unmark_other_materials_final"
SEND = "act.apply.send_checklist"
CONFIRM = "act.apply.record_checklist_confirmation"
UNDO_CONFIRM = "act.apply.undo_checklist_confirmation"
REPLACE = "act.apply.replace_checklist_material"
SUBMITTED = "act.apply.record_submitted"
CORRECT = "act.apply.correct_submitted"
ABANDON = "act.apply.abandon_application"
RESTORE = "act.apply.restore_application"
REFRESH_PS = "act.apply.refresh_checklist_ps"
ACTIVITIES = [INTENTION, CHANGE_ROUND, ACK_CHANGES, MARK_FINAL, UNMARK_FINAL, SEND, CONFIRM, UNDO_CONFIRM, REPLACE, SUBMITTED, CORRECT,
              ABANDON, RESTORE, REFRESH_PS]
FINAL_CONFIRMED = "student_final_confirmed"  # PS 版本.状态：学生已最终确认（取值编号）
TODAY = "今天"  # 系统参数：学校所在地的当天日期（rules.md 第 3 节）
LEFT_OUT = "不列入的材料"  # 发出清单的输入：只记去掉的，页面打开后新同步到的材料仍会列入（Q-274）
PS_MATERIAL = "PS"  # 清单 PS 一项的材料文字（Q-241）
NO_MATERIALS_HINT = "知识库中没有该项目的其他材料要求，请按官网核对"


def _now():
    return datetime.now(timezone.utc)


def register(reg: Registry, projection, clock=None) -> None:
    clock = clock or _now

    @reg.handles(INTENTION)
    def record_intention(ctx):
        """建立申请（模块设计 2.1）：找适用的项目要求；目标批次没给时取还没截止的最早一批（学校所在地的今天），
        没有时取滚动录取中开放最早的（Q-258）。"""
        pid, i = ctx.request.target[1], ctx.request.inputs
        stream = i.get("所选分支") or ""
        req = ctx.conn.execute("SELECT id FROM program_requirement WHERE program_id = %s AND season = %s AND stream = %s",
                               (pid, i["申请季"], stream)).fetchone()
        if req is None:
            raise InputError("这个项目在该申请季（和所选分支）的要求还没取得")
        rid = req[0]
        target = i.get("目标批次")
        if target is None:
            today = rules.system_param(TODAY, ctx.projection, ctx.request.target, ctx.conn)
            row = ctx.conn.execute(
                "SELECT id FROM application_round WHERE program_requirement_id = %s"
                " AND (rolling = 'yes' OR closes_on >= %s)"
                " ORDER BY rolling IS NOT DISTINCT FROM 'yes', CASE WHEN rolling = 'yes' THEN NULL ELSE closes_on END,"
                " opens_on NULLS FIRST, round_name LIMIT 1", (rid, today)).fetchone() if today else None
            target = row[0] if row else None
        elif not ctx.conn.execute("SELECT 1 FROM application_round WHERE id = %s AND program_requirement_id = %s",
                                  (target, rid)).fetchone():
            raise InputError("所选的批次不属于这个项目该申请季的要求")
        return Writes(rows=[Row("application", None, {
            "student_id": i["学生"], "program_id": pid, "season": i["申请季"], "program_requirement_id": rid,
            "selected_stream": stream, "target_round_id": target})])

    @reg.handles(CHANGE_ROUND)
    def change_round(ctx):
        aid, target = ctx.request.target[1], ctx.request.inputs["目标批次"]
        if not ctx.conn.execute("SELECT 1 FROM application_round r JOIN application a ON a.program_requirement_id = r.program_requirement_id"
                                " WHERE r.id = %s AND a.id = %s", (target, aid)).fetchone():
            raise InputError("所选的批次不属于这个申请适用的要求")
        return Writes(rows=[Row("application", aid, {"target_round_id": target})])

    @reg.handles(ACK_CHANGES)
    def acknowledge_changes(ctx):
        """知悉要求变化（Q-260）：记到看到的最近一条为止；看的时候又同步出来的不算看过。只前移，不后退。"""
        aid = ctx.request.target[1]
        seen = ctx.conn.execute("SELECT greatest(a.changes_seen_until, (SELECT max(x.synced_at) FROM requirement_change x"
                                " WHERE x.program_requirement_id = a.program_requirement_id AND x.synced_at <= %s))"
                                " FROM application a WHERE a.id = %s", (ctx.request.inputs["看到的最近一条变化"], aid)).fetchone()[0]
        return Writes(rows=[Row("application", aid, {"changes_seen_until": seen} if seen else {})])

    @reg.handles(MARK_FINAL)
    def mark_final(ctx):
        return Writes(rows=[Row("application", ctx.request.target[1], {"other_materials_final": "yes"})])

    @reg.handles(UNMARK_FINAL)
    def unmark_final(ctx):
        return Writes(rows=[Row("application", ctx.request.target[1], {"other_materials_final": "no"})])

    @reg.handles(SEND)
    def send_checklist(ctx):
        """发出申请材料清单（模块设计 2.2，Q-241）：PS 一项指向当前版本；其他材料照录官网原文（类别为 PS 的由 PS 一项代替）；
        有分支的加所选分支一项。顾问在发出前去掉的（不适用于这个学生的，Q-274）不列。没有取得材料要求时的提示由接口加在回执上。"""
        aid = ctx.request.target[1]
        rid, stream = ctx.conn.execute("SELECT program_requirement_id, selected_stream FROM application WHERE id = %s",
                                       (aid,)).fetchone()
        current = ctx.conn.execute(
            "SELECT v.id FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id WHERE d.application_id = %s"
            " ORDER BY v.version_no DESC LIMIT 1", (aid,)).fetchone()
        if current is None:  # 前置条件“材料已全部定稿”保证有当前版本；走到这里是程序错误
            raise RuntimeError(f"申请 {aid} 没有 PS 当前版本，不应能发出清单")
        materials = ctx.conn.execute("SELECT material, category FROM requirement_material WHERE program_requirement_id = %s"
                                     " ORDER BY material", (rid,)).fetchall()
        cid = ctx.conn.execute("SELECT gen_random_uuid()").fetchone()[0]
        others, left_out = [m for m, k in materials if k != "ps"], set(ctx.request.inputs.get(LEFT_OUT) or [])
        if left_out - set(others):
            raise InputError("材料要求已有变化，请刷新后重新勾选")
        items = [("ps", PS_MATERIAL, current[0])]
        items += [("other", m, None) for m in others if m not in left_out]
        if stream:
            items.append(("branch", stream, None))
        rows = [Row("material_checklist", None, {"id": cid, "application_id": aid})]
        rows += [Row("checklist_item", None, {"material_checklist_id": cid, "kind": k, "material": m, "final_version_id": v})
                 for k, m, v in items]
        return Writes(rows=rows)

    def checklist_items(conn, aid):
        return [r[0] for r in conn.execute(
            "SELECT i.id FROM checklist_item i JOIN material_checklist c ON c.id = i.material_checklist_id"
            " WHERE c.application_id = %s ORDER BY i.id", (aid,))]

    @reg.handles(CONFIRM)
    def record_confirmation(ctx):
        """记录清单项确认：给出的各项，没给时为全部待确认项（US-1101-AC9）；日期默认为今天（顾问所在地）。"""
        aid, i = ctx.request.target[1], ctx.request.inputs
        mine = {str(x) for x in checklist_items(ctx.conn, aid)}
        chosen = [str(x) for x in i.get("清单项") or []]
        if set(chosen) - mine:
            raise InputError("有清单项不属于这个申请")
        if not chosen:
            chosen = [str(x) for (x,) in ctx.conn.execute(
                "SELECT i.id FROM checklist_item i JOIN material_checklist c ON c.id = i.material_checklist_id"
                " WHERE c.application_id = %s AND i.confirmed_on IS NULL", (aid,))]
        on = i.get("确认日期") or local_day(clock())
        return Writes(rows=[Row("checklist_item", x, {"confirmed_on": on}) for x in chosen])

    @reg.handles(UNDO_CONFIRM)
    def undo_confirmation(ctx):
        return Writes(rows=[Row("checklist_item", ctx.request.target[1], {"confirmed_on": None})])

    @reg.handles(REPLACE)
    def replace_material(ctx):
        """更换清单项材料（PS 以外的项，前置条件拦下 PS 一项，Q-243）：这些项是材料快照、没有版本，
        只清空这一项的确认日期，其他项保留（模块设计 2.2）。"""
        return Writes(rows=[Row("checklist_item", ctx.request.target[1], {"confirmed_on": None})])

    @reg.handles(REFRESH_PS)
    def refresh_ps(ctx):
        """更新清单中的 PS 项（模块设计 2.2，策略触发）：一切以 PS 当前版本为准，按现在的数据判断，不看是哪个事件，
        重复执行结果相同。当前版本已最终确认而 PS 项指向别的版本：改指当前版本、确认待重新做；PS 项指向的版本
        不是当前版本或不再是最终确认：清空确认日期，仍指向原版本。其他项不动。"""
        iid = ctx.request.target[1]
        kind, version, confirmed, aid = ctx.conn.execute(
            "SELECT i.kind, i.final_version_id, i.confirmed_on, c.application_id FROM checklist_item i"
            " JOIN material_checklist c ON c.id = i.material_checklist_id WHERE i.id = %s", (iid,)).fetchone()
        if kind != "ps":
            return Writes(events=[])
        current = ctx.conn.execute(
            "SELECT v.id, v.status FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id"
            " WHERE d.application_id = %s ORDER BY v.version_no DESC LIMIT 1", (aid,)).fetchone()
        mine = ctx.conn.execute("SELECT 1 FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id"
                                " WHERE v.id = %s AND d.application_id = %s", (version, aid)).fetchone()
        if current is None or mine is None:  # 跨表一致性：PS 一项必须指向本申请的 PS 版本（数据表明细）
            raise RuntimeError(f"清单项 {iid} 的最终版本不属于申请 {aid} 的 PS 稿件")
        if current[1] == FINAL_CONFIRMED and current[0] != version:
            return Writes(rows=[Row("checklist_item", iid, {"final_version_id": current[0], "confirmed_on": None})])
        if confirmed is not None and (current[0] != version or current[1] != FINAL_CONFIRMED):
            return Writes(rows=[Row("checklist_item", iid, {"confirmed_on": None})])
        return Writes(events=[])

    @reg.handles(CORRECT)
    def correct_submitted(ctx):
        aid = ctx.request.target[1]
        return Writes(rows=[Row("application_submit_correction", None, {
            "application_id": aid, "corrected_at": clock(), "reason": ctx.request.inputs["原因"]}),
            Row("application", aid, {})])  # 申请行本身：入口按它做状态转换

    @reg.handles(RESTORE)
    def restore(ctx):
        """恢复申请：事件带上放弃期间适用的项目要求或学生的背景事实是否变过。放弃期间申请不写别的内容，它的更新时间就是放弃的时间。"""
        aid = ctx.request.target[1]
        missed = ctx.conn.execute(
            "SELECT EXISTS (SELECT 1 FROM requirement_change c WHERE c.program_requirement_id = a.program_requirement_id AND c.synced_at > a.updated_at)"
            " OR EXISTS (SELECT 1 FROM manual_correction m WHERE m.program_requirement_id = a.program_requirement_id AND m.corrected_at > a.updated_at)"
            " OR EXISTS (SELECT 1 FROM background_fact f WHERE f.student_id = a.student_id AND f.updated_at > a.updated_at)"
            " FROM application a WHERE a.id = %s", (aid,)).fetchone()[0]
        return Writes(rows=[Row("application", aid, {})], payload={"放弃期间有变化": "是" if missed else "否"})

    for aid in (SUBMITTED, ABANDON):  # 只有状态转换和事件（模块设计 2.3）；写申请行本身，入口按它做状态转换
        reg.handles(aid)(lambda ctx: Writes(rows=[Row("application", ctx.request.target[1], {})]))


def today_of(p, target, conn) -> date | None:
    v = rules.system_param(TODAY, p, target, conn)
    return date.fromisoformat(v) if v else None
