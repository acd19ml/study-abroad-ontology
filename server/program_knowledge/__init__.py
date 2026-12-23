"""项目知识库（A 类业务模块，模块设计 program_knowledge.md）：顾问侧业务活动与查询（工单 06 第 2 段）。

业务规则不在这里判断：前置条件、约束（含逐项约束 Q-232）、状态转换、事件与策略由业务活动入口按投影处理；
这里只把顾问的输入落成要写的行。要求项用项目要求的稳定成员编号（模块设计 2.6）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from server import rules
from server.activity import ADAPTER, MODEL, InputError, Registry, Row, Writes

REQ = "项目要求"
RESYNC = "act.apply.request_resync"
VERIFY_AI = "act.apply.verify_ai_requirement"
VERIFY_ITEM = "act.apply.verify_requirement_item"
CORRECT = "act.apply.record_manual_correction"
CONFIRM = "act.apply.confirm_conflict"
SYNC = "act.apply.sync_official_site"
QUERY = "act.apply.query_requirement"
EXTRACT = "act.apply.ai_extract_requirement"
ACTIVITIES = [RESYNC, VERIFY_AI, VERIFY_ITEM, CORRECT, CONFIRM, SYNC, QUERY, EXTRACT]

CONFIRM_ORIGINAL, CORRECTED = "确认原值", "更正"
NO_LIMIT, CERTAINTY = "没有限制", "ps_limit_certainty"  # 网申系统没有限制时的修正值（Q-254）
INT_ITEMS = {"ps_word_limit", "ps_char_limit", "ps_point_word_limit"}


def item_keys(p) -> list[str]:
    """可逐项核对的要求项：核对单项要求写的项目要求列（文本列在前）。"""
    cols = p.activity(VERIFY_ITEM).writes.get("program_requirement", [])
    return sorted(cols, key=lambda c: (c in INT_ITEMS, c))


def _value(p, item, raw):
    if raw is None:
        return None
    if item in INT_ITEMS:
        try:
            return int(raw)
        except (TypeError, ValueError):
            raise InputError(f"{item} 须为整数") from None
    allowed = next((m.values for m in p.object(REQ).members.values() if m.column == item), None)
    if allowed and raw not in allowed:
        raise InputError(f"{item} 只能取：{'、'.join(allowed.values())}")
    return str(raw)


# 各对象所属学校的名称（“今天”按学校所在地，Q-209）
SCHOOL_OF = {
    "program": "SELECT s.school_name FROM program p JOIN school s ON s.id = p.school_id WHERE p.id = %s",
    "program_requirement": "SELECT s.school_name FROM program_requirement q JOIN program p ON p.id = q.program_id"
                           " JOIN school s ON s.id = p.school_id WHERE q.id = %s",
    "application": "SELECT s.school_name FROM application a JOIN program p ON p.id = a.program_id"
                   " JOIN school s ON s.id = p.school_id WHERE a.id = %s",
    "application_round": "SELECT s.school_name FROM application_round r JOIN program_requirement q ON q.id = r.program_requirement_id"
                         " JOIN program p ON p.id = q.program_id JOIN school s ON s.id = p.school_id WHERE r.id = %s",
}


def _now():
    return datetime.now(timezone.utc)


def _one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def register(reg: Registry, projection, fetch=None, clock=None, schools=None, snapshots=None, llm_client=None, data_dir=None) -> None:
    """fetch(url) -> html：默认联网抓取，测试换成录下的页面；clock() -> 带时区的当前时间。
    snapshots（page_store.Store）：记下每次取页，页面落在数据盘（Q-251）；不给则不记。
    llm_client、data_dir：没有解析规则的学校由 AI 抽取，答案存在数据盘，页面没变的不重复问。"""
    from server.program_knowledge import fetch as fetcher
    from server.program_knowledge import extracted, site, sync
    clock = clock or _now
    schools = site.load_schools() if schools is None else schools
    pages = site.Pages(fetch or fetcher.get)
    from server.program_knowledge.extensions import ai_extract_requirement as ai
    ask = ai.provider(llm_client, Path(data_dir or "var/data") / "ai-extract")
    reg.provides(sync.AI_EXTRACT, MODEL)(extracted.extension(projection, schools, lambda cfg, url: site.acquire(cfg, url, pages, snapshots), ask))
    sync.register(reg, sync.Deps(clock, schools, pages.clear))
    for ext_id, fn in site.extensions(projection, schools, pages, snapshots).items():
        reg.provides(ext_id, ADAPTER)(fn)

    def today(conn, table, pk):
        sql = SCHOOL_OF.get(table)
        row = conn.execute(sql, (pk,)).fetchone() if sql else None
        return site.local_date(schools.get(row[0]) if row else None, clock())

    def today_param(p, target, conn):
        """系统参数“今天”：目标所属学校所在地的当天日期；找不到学校时为未录入。"""
        table = p.object(target[0]).table
        row = conn.execute(SCHOOL_OF[table], (target[1],)).fetchone() if table in SCHOOL_OF else None
        return site.local_date(schools[row[0]], clock()).isoformat() if row and row[0] in schools else None
    rules.register_system_param("今天", today_param)
    reg.handles(RESYNC)(lambda ctx: Writes())  # 只发出请求；同步由策略登记的任务执行（2.5）

    @reg.handles(VERIFY_AI)
    def verify_ai(ctx):
        rid = ctx.request.target[1]
        allowed = set(ctx.projection.activity(VERIFY_AI).writes.get("program_requirement", []))
        fixes = ctx.request.inputs.get("更正") or {}
        bad = sorted(set(fixes) - allowed)
        if bad:
            raise InputError(f"不能更正的项：{bad}")
        rows = [Row("program_requirement", rid, {k: _value(ctx.projection, k, v) for k, v in fixes.items()})]
        old = _one(ctx.conn, f"SELECT {', '.join(fixes)} FROM program_requirement WHERE id = %s", rid) if fixes else ()
        corrected = {k for k, v in zip(fixes, old) if _value(ctx.projection, k, fixes[k]) != v}
        for sid, item in ctx.conn.execute("SELECT id, item FROM requirement_item_source WHERE program_requirement_id = %s", (rid,)):
            rows.append(Row("requirement_item_source", sid, {"verified_at": today(ctx.conn, "program_requirement", rid),
                                                             **({"quote": None} if item in corrected else {})}))  # 值改了，原引文不再适用
        return Writes(rows=rows)  # 待核对项不动（2.5：不得顺带清空规则解析产生的待核对项）

    @reg.handles(VERIFY_ITEM)
    def verify_item(ctx):
        rid, inputs, conn = ctx.request.target[1], ctx.request.inputs, ctx.conn
        item, mode, page = inputs["要求项"], inputs["核对方式"], inputs["官网依据"]
        if item not in item_keys(ctx.projection):
            raise InputError(f"未知要求项 {item}")
        old = _one(conn, f'SELECT "{item}" FROM program_requirement WHERE id = %s', rid)[0]
        if mode == CORRECTED:  # 不给值由 rule.apply.correction_needs_value 在入口拦截
            new = _value(ctx.projection, item, inputs["核实后的值"])
        else:
            new = old
        owner = (REQ, rid)
        rows = [Row("program_requirement", rid, {item: new}, item=(owner, item))]
        events = []
        protected = rules.check_item(ctx.projection, VERIFY_ITEM, owner, item, inputs, conn)
        if protected:
            manual = _one(conn, "SELECT corrected_value, corrected_at FROM manual_correction WHERE program_requirement_id = %s"
                          " AND corrected_item = %s ORDER BY corrected_at DESC LIMIT 1", rid, item)
            if manual and str(new) != manual[0]:
                now = clock()
                rows.append(Row("requirement_conflict", None, {
                    "program_requirement_id": rid, "item": item, "found_at": now, "official_value": str(new),
                    "manual_value": manual[0],
                    "sources_and_times": f"官网 {page}（{now:%Y-%m-%d}）；网申系统手动修正（{manual[1]:%Y-%m-%d}）"}))
                events.append("evt.apply.conflict_found")
        elif new != old:
            events.append("evt.apply.requirement_changed")
        src = _one(conn, "SELECT id, verified_at FROM requirement_item_source WHERE program_requirement_id = %s AND item = %s",
                   rid, item)
        if mode == CORRECTED or (src and src[1] is not None):  # 确认原值只重新核实已核实过的出处
            vals = {"source_page": page, "verified_at": today(conn, "program_requirement", rid)}
            if mode == CORRECTED:
                vals["quote"] = None  # 引文是原值的，值改了就不再适用
            rows.append(Row("requirement_item_source", src[0], vals) if src else
                        Row("requirement_item_source", None, {"program_requirement_id": rid, "item": item, **vals}))
        pending = _one(conn, "SELECT id FROM pending_requirement_item WHERE program_requirement_id = %s AND item = %s", rid, item)
        return Writes(rows=rows, removes=[("pending_requirement_item", pending[0])] if pending else [], events=events,
                      payload={"要求项": [item]} if "evt.apply.requirement_changed" in events else {})

    def correction(ctx, rid, item, raw):
        """一条手动修正及其影响：(要写的行, 事件)。没有限制的，修正值记文字、该项上限为空（Q-254）。
        首次修正会让长度要求变为可用，即使上限的值没变也要发出事件。"""
        value = None if raw == NO_LIMIT else _value(ctx.projection, item, raw)
        old, first = _one(ctx.conn, f'SELECT "{item}", NOT EXISTS (SELECT 1 FROM manual_correction WHERE program_requirement_id = q.id)'
                                    " FROM program_requirement q WHERE id = %s", rid)
        rows = [Row("manual_correction", None, {"program_requirement_id": rid, "corrected_item": item, "corrected_value": str(raw),
                                                "corrected_by_id": ctx.request.actor[0], "corrected_at": clock()}),
                Row("program_requirement", rid, {item: value})]
        return rows, ["evt.apply.requirement_changed"] if first or value != old else []

    @reg.handles(CORRECT)
    def correct(ctx):
        rid, item = ctx.request.target[1], ctx.request.inputs["修正的要求项"]
        rows, events = correction(ctx, rid, item, ctx.request.inputs["修正值"])
        settled = ctx.conn.execute("SELECT id FROM pending_requirement_item WHERE program_requirement_id = %s AND item = ANY(%s)",
                                   (rid, [item, CERTAINTY])).fetchall()
        return Writes(rows=rows, removes=[("pending_requirement_item", x) for (x,) in settled], events=events,
                      payload={"要求项": [item]} if events else {})

    @reg.handles(CONFIRM)
    def confirm(ctx):
        cid, inputs, conn = ctx.request.target[1], ctx.request.inputs, ctx.conn
        if inputs["网申系统中核实的值"] is None:
            return Writes()  # 由 rule.apply.update_correction_needs_value 拒绝
        value = str(inputs["网申系统中核实的值"])
        rid, item = _one(conn, "SELECT program_requirement_id, item FROM requirement_conflict WHERE id = %s", cid)
        now = _one(conn, "SELECT corrected_value FROM manual_correction WHERE program_requirement_id = %s AND corrected_item = %s"
                   " ORDER BY corrected_at DESC LIMIT 1", rid, item)
        if now and now[0] == value:
            return Writes(rows=[Row("requirement_conflict", cid, {"human_confirmation": f"确认原值 {value}"})], events=[])
        rows, events = correction(ctx, rid, item, inputs["网申系统中核实的值"])
        return Writes(rows=[Row("requirement_conflict", cid, {"human_confirmation": f"更新为 {value}"}), *rows], events=events,
                      payload={"要求项": [item]} if events else {})
