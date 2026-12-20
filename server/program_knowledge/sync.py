"""项目知识库：官网同步与查询项目要求（模块设计 2.1～2.3，Q-214、Q-215、Q-233、Q-235）。

一次同步按学校、再按项目拆成任务（拆分函数）：每个已有项目一个带目标的任务，比较并逐项记录；每校另有一个不带目标的
“发现”任务读列表页，库中没有的项目或缺少的申请季经事件“发现新项目”交给“查询项目要求”，后者按项目拆开逐个新建。
业务规则不在这里判断：手动修正的保护用 rules.check_item 询问逐项约束，事件与策略由入口处理。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from server import rules
from server.activity import Registry, Row, Writes
from server.program_knowledge import site

SYNC = "act.apply.sync_official_site"
QUERY = "act.apply.query_requirement"
PROGRAM, REQ = "申请项目", "项目要求"
SOURCE = "学校官网"
CHANGED, CONFLICT, FOUND = "evt.apply.requirement_changed", "evt.apply.conflict_found", "evt.apply.program_found"
LISTS = ("rounds", "materials", "min_conditions")  # 不是项目要求上的列，按子对象比较
GONE = "官网已无"


class SiteError(RuntimeError):
    """入口页读不出申请季：无法定位要求，任务按失败重试（第 5 节）。"""


@dataclass
class Deps:
    fetch: Callable[[str], str]
    clock: Callable[[], datetime]
    schools: dict


def _id():
    return str(uuid.uuid4())


def _text(v):
    return "" if v is None else str(v)


def _school_of_program(conn, deps, pid):
    name, prog, pages = conn.execute(
        "SELECT s.school_name, p.program_name, p.program_page FROM program p JOIN school s ON s.id = p.school_id WHERE p.id = %s",
        (pid,)).fetchone()
    return deps.schools.get(name), prog, pages


def register(reg: Registry, deps: Deps) -> None:
    # ---------- 拆分：全部学校 → 每校的已有项目与一次发现 ----------
    @reg.splits(SYNC)
    def split_sync(conn, p, inputs):
        if "学校" not in inputs:
            return [(None, {"学校": name}) for name in sorted(deps.schools)]
        if inputs.get("发现"):
            return None
        name = inputs["学校"]
        kids = [((PROGRAM, str(pid)), {}) for (pid,) in conn.execute(
            "SELECT p.id FROM program p JOIN school s ON s.id = p.school_id WHERE s.school_name = %s ORDER BY p.program_name",
            (name,))]
        if site.parser(deps.schools[name]):
            kids.append((None, {"学校": name, "发现": "是"}))
        return kids

    @reg.splits(QUERY)
    def split_query(conn, p, inputs):
        if "项目" not in inputs:
            return None
        return [(None, {"学校": inputs["学校"], "来源": inputs.get("来源"), **x}) for x in inputs["项目"]]

    # ---------- 月度同步官网 ----------
    @reg.handles(SYNC)
    def sync(ctx):
        return _discover(ctx, deps) if ctx.request.target is None else _sync_program(ctx, deps)

    # ---------- 查询项目要求：新项目或缺少的申请季 ----------
    @reg.handles(QUERY)
    def query(ctx):
        conn, inputs = ctx.conn, ctx.request.inputs
        cfg = deps.schools[inputs["学校"]]
        name = inputs["项目名称"]
        entry = site.entry_page(cfg, name, inputs.get("入口页"))
        parsed = site.parse_program(cfg, name, entry, deps.fetch)
        if parsed.season is None:
            raise SiteError(f"{name}：{parsed.pending.get('season', ('没读出申请季',))[0]}")
        today, now = site.local_date(cfg, deps.clock()), deps.clock()
        rows = []
        school = conn.execute("SELECT id FROM school WHERE school_name = %s", (cfg["school_name"],)).fetchone()
        school_id = school[0] if school else _id()
        if not school:
            rows.append(Row("school", None, {"id": school_id, "school_name": cfg["school_name"], "school_en": cfg.get("school_en"),
                                             "region": cfg["region"]}))
        prog = conn.execute("SELECT id FROM program WHERE school_id = %s AND program_name = %s", (school_id, name)).fetchone()
        pid = prog[0] if prog else _id()
        if not prog:
            rows.append(Row("program", None, {"id": pid, "school_id": school_id, "program_name": name, "program_name_en": name,
                                              "program_page": [u for _, u in site.pages(cfg, name, entry)]}))
        have = {r[0] for r in conn.execute("SELECT stream FROM program_stream WHERE program_id = %s", (pid,))}
        rows += [Row("program_stream", None, {"program_id": pid, "stream": s}) for s in parsed.streams if s not in have]
        writable = set(ctx.projection.activity(QUERY).writes["program_requirement"])
        created = 0
        for stream in parsed.streams:
            if conn.execute("SELECT 1 FROM program_requirement WHERE program_id = %s AND season = %s AND stream = %s",
                            (pid, parsed.season, stream)).fetchone():
                continue  # 重试或重复发现：已入库的不重复建
            rid = _id()
            values = {k: v for k, v in parsed.values.items() if k in writable}
            rows.append(Row("program_requirement", None, {"id": rid, "program_id": pid, "season": parsed.season, "stream": stream,
                                                          "obtained_by": "rule_parsed", "ps_submission": "unspecified", **values}))
            rows += _children(rid, parsed, today, now)
            created += 1
        return Writes(rows=rows, events=[CHANGED] if created else [])


def _children(rid, parsed, today, now):
    rows = [Row("application_round", None, {"program_requirement_id": rid, **r}) for r in parsed.rounds]
    rows += [Row("requirement_material", None, {"program_requirement_id": rid, "material": m}) for m in parsed.materials]
    rows += [Row("min_condition_item", None, {"program_requirement_id": rid, "score_item": k, "min_value": v})
             for k, v in parsed.min_conditions.items()]
    rows += [Row("requirement_item_source", None, {"program_requirement_id": rid, "item": item, "source_page": url,
                                                   "verified_at": today})
             for item, url in parsed.sources.items() if item not in ("season", "streams")]
    rows += [Row("pending_requirement_item", None, {"program_requirement_id": rid, "item": item, "reason": reason,
                                                    "source_page": url, "found_at": now})
             for item, (reason, url) in parsed.pending.items() if item not in ("season", "streams")]
    return rows


def _discover(ctx, deps):
    """读列表页：库中没有的项目、已有项目缺少的申请季，经“发现新项目”交给查询（2.1 第 2、3 步）。"""
    conn, name = ctx.conn, ctx.request.inputs["学校"]
    cfg = deps.schools[name]
    found = []
    for prog, entry in site.list_programs(cfg, deps.fetch).items():
        row = conn.execute("SELECT p.id FROM program p JOIN school s ON s.id = p.school_id"
                           " WHERE s.school_name = %s AND p.program_name = %s", (name, prog)).fetchone()
        if row is None:
            found.append({"项目名称": prog, "入口页": entry})
            continue
        season = site.entry_season(cfg, prog, site.entry_page(cfg, prog, entry), deps.fetch)
        if season and not conn.execute("SELECT 1 FROM program_requirement WHERE program_id = %s AND season = %s",
                                       (row[0], season)).fetchone():
            found.append({"项目名称": prog, "入口页": entry, "申请季": season})
    if not found:
        return Writes(events=[])
    return Writes(events=[FOUND], payload={"学校": name, "项目": found, "来源": SOURCE})


def _sync_program(ctx, deps):
    """一个已有项目：逐项比较并记录（2.2 第 4、5 步）。"""
    conn, p = ctx.conn, ctx.projection
    pid = ctx.request.target[1]
    cfg, name, pages = _school_of_program(conn, deps, pid)
    if cfg is None:
        return Writes(events=[])  # 学校已不在配置中：不访问任何页面
    parsed = site.parse_program(cfg, name, site.entry_page(cfg, name, (pages or [None])[0]), deps.fetch)
    today, now = site.local_date(cfg, deps.clock()), deps.clock()
    season = parsed.season or conn.execute("SELECT max(season) FROM program_requirement WHERE program_id = %s", (pid,)).fetchone()[0]
    writable = set(p.activity(SYNC).writes["program_requirement"])
    cols = sorted(writable)
    rows, removes, events = [], [], set()
    fetched = [u for _, u in site.pages(cfg, name, site.entry_page(cfg, name, (pages or [None])[0]))]
    if fetched != (pages or []):
        rows.append(Row("program", pid, {"program_page": fetched}))
    for rec in conn.execute(f"SELECT id, {', '.join(cols)} FROM program_requirement WHERE program_id = %s AND season = %s",
                            (pid, season)).fetchall():
        rid, current = rec[0], dict(zip(cols, rec[1:]))
        owner = (REQ, rid)
        sources = {r[0]: r[1] for r in conn.execute("SELECT item, id FROM requirement_item_source WHERE program_requirement_id = %s", (rid,))}
        pending = {r[0]: r[1] for r in conn.execute("SELECT item, id FROM pending_requirement_item WHERE program_requirement_id = %s", (rid,))}

        def verified(item, url):
            vals = {"source_page": url, "verified_at": today}
            rows.append(Row("requirement_item_source", sources[item], vals) if item in sources
                        else Row("requirement_item_source", None, {"program_requirement_id": rid, "item": item, **vals}))
            if item in pending:
                removes.append(("pending_requirement_item", pending[item]))

        def changed(item, old, new):
            rows.append(Row("requirement_change", None, {"program_requirement_id": rid, "item": item, "old_value": _text(old),
                                                         "new_value": _text(new), "synced_at": now}))
            events.add(CHANGED)

        for item, new in parsed.values.items():
            if item not in writable:
                continue
            old, url = current[item], parsed.sources.get(item)
            if _text(old) == _text(new):
                if url:
                    verified(item, url)
                continue
            if rules.check_item(p, SYNC, owner, item, {}, conn):  # 有手动修正：不覆盖，与修正值不同时写冲突
                manual = conn.execute("SELECT corrected_value, corrected_at FROM manual_correction WHERE program_requirement_id = %s"
                                      " AND corrected_item = %s ORDER BY corrected_at DESC LIMIT 1", (rid, item)).fetchone()
                open_same = conn.execute("SELECT 1 FROM requirement_conflict WHERE program_requirement_id = %s AND item = %s"
                                         " AND official_value = %s AND human_confirmation IS NULL", (rid, item, _text(new))).fetchone()
                if manual and _text(new) != manual[0] and not open_same:
                    rows.append(Row("requirement_conflict", None, {
                        "program_requirement_id": rid, "item": item, "found_at": now, "official_value": _text(new),
                        "manual_value": manual[0],
                        "sources_and_times": f"官网 {url} {today}；网申系统 {manual[1]:%Y-%m-%d}"}))
                    events.add(CONFLICT)
                continue
            rows.append(Row("program_requirement", rid, {item: new}, item=(owner, item)))
            changed(item, old, new)
            if url:
                verified(item, url)

        if "rounds" not in parsed.pending and parsed.rounds:
            _sync_rounds(conn, rid, parsed, rows, changed)
            verified("rounds", parsed.sources["rounds"])
        if "materials" not in parsed.pending and "materials" in parsed.sources:
            have = {r[0]: r[1] for r in conn.execute("SELECT material, id FROM requirement_material WHERE program_requirement_id = %s", (rid,))}
            for m in parsed.materials:
                if m not in have:
                    rows.append(Row("requirement_material", None, {"program_requirement_id": rid, "material": m}))
                    changed("materials", "", m)
            for m, mid in have.items():
                if m not in parsed.materials:
                    removes.append(("requirement_material", mid))
                    changed("materials", m, "")
            verified("materials", parsed.sources["materials"])
        if "min_conditions" not in parsed.pending and "min_conditions" in parsed.sources:
            have = {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT score_item, id, min_value FROM min_condition_item WHERE program_requirement_id = %s", (rid,))}
            for k, v in parsed.min_conditions.items():
                if k not in have:
                    rows.append(Row("min_condition_item", None, {"program_requirement_id": rid, "score_item": k, "min_value": v}))
                    changed(f"min_conditions:{k}", "", v)
                elif float(have[k][1]) != float(v):
                    rows.append(Row("min_condition_item", have[k][0], {"min_value": v}))
                    changed(f"min_conditions:{k}", have[k][1], v)
            verified("min_conditions", parsed.sources["min_conditions"])

        for item, (reason, url) in parsed.pending.items():
            if item in ("season", "streams"):
                continue
            if item in pending:  # 重复失败只更新原因和来源页，保留首次发现时间（2.6）
                rows.append(Row("pending_requirement_item", pending[item], {"reason": reason, "source_page": url}))
            else:
                rows.append(Row("pending_requirement_item", None, {"program_requirement_id": rid, "item": item, "reason": reason,
                                                                   "source_page": url, "found_at": now}))
    return Writes(rows=rows, removes=removes, events=sorted(events))


def _sync_rounds(conn, rid, parsed, rows, changed):
    """按批次名称比较；官网上消失的批次不删（可能已被申请引用），写在差异记录中（2.3）。"""
    have = {r[0]: (r[1], r[2].isoformat() if r[2] else None, r[3].isoformat() if r[3] else None) for r in conn.execute(
        "SELECT round_name, id, opens_on, closes_on FROM application_round WHERE program_requirement_id = %s", (rid,))}
    names = set()
    for r in parsed.rounds:
        names.add(r["round_name"])
        if r["round_name"] not in have:
            rows.append(Row("application_round", None, {"program_requirement_id": rid, **r}))
            changed(f"rounds:{r['round_name']}", "", f"{r.get('opens_on') or ''}～{r.get('closes_on') or ''}")
            continue
        rid_, opens, closes = have[r["round_name"]]
        if (opens, closes) != (r.get("opens_on"), r.get("closes_on")):
            rows.append(Row("application_round", rid_, {"opens_on": r.get("opens_on"), "closes_on": r.get("closes_on")}))
            changed(f"rounds:{r['round_name']}", f"{opens or ''}～{closes or ''}", f"{r.get('opens_on') or ''}～{r.get('closes_on') or ''}")
    for name, (_, opens, closes) in have.items():
        last = conn.execute("SELECT new_value FROM requirement_change WHERE program_requirement_id = %s AND item = %s"
                            " ORDER BY synced_at DESC LIMIT 1", (rid, f"rounds:{name}")).fetchone()
        if name not in names and (last is None or last[0] != GONE):  # 只记一次
            changed(f"rounds:{name}", f"{opens or ''}～{closes or ''}", GONE)

