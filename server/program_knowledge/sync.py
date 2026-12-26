"""项目知识库：官网同步与查询项目要求（模块设计 2.1～2.3，Q-214、Q-215、Q-233、Q-235、Q-236）。

官网取数经两个扩展点：读取项目列表（ext.apply.site_list）、取得项目要求（ext.apply.site_parser），输入输出用模型的
对象和成员名称；这里只把结果与库中的值比较、落成要写的行。一次同步按学校、再按项目拆成任务（拆分函数）：每个已有项目
一个带目标的任务；每校另有一个不带目标的“发现”任务读列表，库中没有的项目或缺少的申请季经事件“发现新项目”交给
“查询项目要求”，后者按项目拆开逐个新建。手动修正的保护用 rules.check_item 询问逐项约束，事件与策略由入口处理。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from server import rules
from server.program_knowledge import extracted, site
from server.program_knowledge.site import MATERIAL_DETAILS, REQUIREMENT_PENDING, REQUIREMENT_ROUNDS, REQUIREMENT_SOURCES, SITE_LIST, SITE_PARSER
from server.registration import Registry, Row, Writes

SYNC = "act.apply.sync_official_site"
QUERY = "act.apply.query_requirement"
EXTRACT = "act.apply.ai_extract_requirement"
AI_EXTRACT = "ext.apply.ai_extract_requirement"
PROGRAM, REQ = "申请项目", "项目要求"
SOURCE = "学校官网"
CHANGED, CONFLICT, FOUND = "evt.apply.requirement_changed", "evt.apply.conflict_found", "evt.apply.program_found"
ROUNDS, MATERIALS, CONDITIONS = "rounds", "materials", "min_conditions"  # 不在项目要求表上的要求项，按子对象比较
GONE = "官网已无"


@dataclass
class Deps:
    clock: Callable[[], datetime]
    schools: dict
    new_round: Callable[[], None] = lambda: None  # 一轮同步开始时调用（site.Pages.clear）


def _ask(school, name, pages) -> dict:
    """“取得项目要求”“AI 抽取项目要求”两个扩展点的输入。"""
    return {"学校": {"学校名称": school}, "申请项目": {"项目名称": name, "官网页面集合": pages or []}}


def _asked(inputs) -> dict:
    return _ask(inputs.get("学校"), inputs.get("项目名称"), [inputs["入口页"]] if inputs.get("入口页") else [])


def _id():
    return str(uuid.uuid4())


def _text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return v.isoformat() if isinstance(v, date) else str(v)


def _program_id(conn, school_id, name, english_name):
    return conn.execute(
        "SELECT id FROM program WHERE school_id = %s AND (program_name = %s OR program_name_en = %s)"
        " ORDER BY (program_name = %s) DESC LIMIT 1", (school_id, name, english_name, name)
    ).fetchone()


def _school_rows(conn, cfg, school_id):
    """学校简称由学校配置给出；配置改了，同步时更新已有的学校。"""
    names = (cfg or {}).get("short_names")
    # 各项目的同步任务并行：锁住学校再比较
    if not names or (conn.execute("SELECT short_names FROM school WHERE id = %s FOR NO KEY UPDATE", (school_id,)).fetchone() or (names,))[0] == names:
        return []
    return [Row("school", school_id, {"short_names": names})]


def _source_policy_rows(conn, projection, cfg, school_id, *, school_exists=True):
    if not cfg or "source_priority" not in cfg:
        return []
    if school_exists:
        # 同步分别锁项目，来源策略按学校共享；锁学校后再查，避免并行任务重复插入。
        conn.execute("SELECT id FROM school WHERE id = %s FOR NO KEY UPDATE", (school_id,))
    current = conn.execute(
        "SELECT id, priority, common_pages FROM school_source_policy WHERE school_id = %s", (school_id,)
    ).fetchone()
    attrs = projection.columns("学校来源策略", {
        "来源优先规则": cfg["source_priority"],
        "学校公共页面": cfg.get("common_pages", []),
    })
    if current is None:
        return [Row("school_source_policy", None, {"school_id": school_id, **attrs})]
    if (current[1], current[2]) == (attrs["priority"], attrs["common_pages"]):
        return []
    return [Row("school_source_policy", current[0], attrs)]


def _materials(p, out) -> dict:
    """材料要求 -> {官网原文: 类别和份数等}。没有给出类别的记为“其他”（Q-241）。"""
    rows = (p.columns("材料要求", m) for m in out.get("材料要求") or [])
    return {m["material"]: {"category": m.get("category") or "other", **{k: m.get(k) for k in MATERIAL_DETAILS}} for m in rows}


# 按子对象存、逐条比较的要求项（Q-266）：要求项 -> (对象, 表, 定位的列)
DETAILS = {"language_scores": ("语言成绩要求", "language_score_requirement", "exam"),
           "documents": ("文书要求", "document_requirement", "document_name")}


def register(reg: Registry, deps: Deps) -> None:
    def today(cfg_name):
        return site.local_date(deps.schools.get(cfg_name), deps.clock())

    def by_ai(school):
        return (deps.schools.get(school) or {}).get("extract") == "ai"


    # ---------- 拆分：全部学校 → 每校的已有项目与一次发现 ----------
    @reg.splits(SYNC)
    def split_sync(conn, p, inputs):
        if "学校" not in inputs:
            deps.new_round()  # 新一轮：上一轮留着的页面不再用
            return [(None, {"学校": name}) for name in sorted(deps.schools)]
        if inputs.get("发现"):
            return None
        name = inputs["学校"]
        kids = [((PROGRAM, str(pid)), {}) for (pid,) in conn.execute(
            "SELECT p.id FROM program p JOIN school s ON s.id = p.school_id WHERE s.school_name = %s ORDER BY p.program_name",
            (name,))]
        return kids + [(None, {"学校": name, "发现": "是"})]

    @reg.splits(QUERY)
    def split_query(conn, p, inputs):
        if "项目" not in inputs:
            return None
        to = (EXTRACT,) if by_ai(inputs["学校"]) else ()  # 该校没有解析规则：转“AI 抽取项目要求”（Q-179）
        return [(None, {"学校": inputs["学校"], "来源": inputs.get("来源"), **x}, *to) for x in inputs["项目"]]

    # ---------- 取官网页面：在事务外（tasks.run_one），抓取期间顾问照常能改 ----------
    @reg.gathers(SYNC)
    def fetch_sync(ctx):
        if ctx.request.target is not None:
            _, school, name, pages = _identity(ctx.conn, ctx.request.target[1])
            if by_ai(school):
                return ctx.extension(AI_EXTRACT)(_ask(school, name, pages))
            return ctx.extension(SITE_PARSER)(_ask(school, name, pages))
        return _find_new(ctx, deps.schools) if "学校" in ctx.request.inputs else None

    @reg.gathers(EXTRACT)
    def fetch_extract(ctx):
        return ctx.extension(AI_EXTRACT)(_asked(ctx.request.inputs))

    @reg.gathers(QUERY)
    def fetch_query(ctx):
        return ctx.extension(SITE_PARSER)(_asked(ctx.request.inputs))

    # ---------- 月度同步官网 ----------
    @reg.handles(SYNC)
    def sync(ctx):
        if ctx.request.target is not None:
            if by_ai(ctx.gathered["学校"]["学校名称"]):
                return _sync_extracted(ctx, deps.clock, deps.schools)
            return _sync_program(ctx, today, deps.clock, deps.schools)
        if "学校" in ctx.request.inputs:
            return _discover(ctx, deps.schools)
        return Writes(events=[])  # 拆分之外直接执行：没有学校可查

    # ---------- 查询项目要求：新项目或缺少的申请季 ----------
    @reg.handles(QUERY)
    def query(ctx):
        return first_record(ctx, {"obtained_by": "rule_parsed"}, {"verified_at": today(ctx.gathered["学校"]["学校名称"])}, [CHANGED])

    # ---------- AI 抽取项目要求：执行后复核，取得方式由模型固定为“AI 抽取待核对”，核实日期为空 ----------
    @reg.handles(EXTRACT)
    def extract(ctx):
        return first_record(ctx, {}, {}, [])

    def first_record(ctx, obtained, verified, events):
        conn, p, inputs = ctx.conn, ctx.projection, ctx.request.inputs
        out = ctx.gathered
        school, prog = out["学校"], out["申请项目"]
        # 同一学校的新项目可能同时入库：依次写，后来的看得到先建的学校和项目
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (school["学校名称"],))
        now = deps.clock()
        rows = []
        found = conn.execute("SELECT id FROM school WHERE school_name = %s", (school["学校名称"],)).fetchone()
        school_id = found[0] if found else _id()
        if not found:
            rows.append(Row("school", None, {"id": school_id, **p.columns("学校", school)}))
        else:
            rows += _school_rows(conn, deps.schools.get(school["学校名称"]), school_id)
        rows += _source_policy_rows(conn, p, deps.schools.get(school["学校名称"]), school_id, school_exists=bool(found))
        found = _program_id(conn, school_id, prog["项目名称"], prog["项目英文名称"])
        pid = found[0] if found else _id()
        if not found:
            rows.append(Row("program", None, {"id": pid, "school_id": school_id, **p.columns(PROGRAM, prog)}))
        else:
            current_pages = conn.execute("SELECT program_page FROM program WHERE id = %s", (pid,)).fetchone()[0]
            if prog["官网页面集合"] != list(current_pages or ()):
                rows.append(Row("program", pid, {"program_page": prog["官网页面集合"]}))
        have = {r[0] for r in conn.execute("SELECT stream FROM program_stream WHERE program_id = %s", (pid,))}
        requirements = [q for q in out["项目要求"] if not inputs.get("申请季") or inputs["申请季"] == q["申请季"]]
        for q in requirements:
            if q["分支"] not in have:
                rows.append(Row("program_stream", None, {"program_id": pid, "stream": q["分支"]}))
                have.add(q["分支"])
        kept = {"item", *p.activity(ctx.request.activity_id).writes["requirement_item_source"]}  # 引文只有“AI 抽取项目要求”写（Q-270）
        created = 0
        for q in requirements:
            if conn.execute("SELECT 1 FROM program_requirement WHERE program_id = %s AND season = %s AND stream = %s",
                            (pid, q["申请季"], q["分支"])).fetchone():
                continue  # 重试或重复发现：已入库的不重复建
            rid = _id()
            rows.append(Row("program_requirement", None, {"ps_submission": "unspecified", **p.columns(REQ, q),
                                                          "id": rid, "program_id": pid, **obtained}))
            rows += [Row("requirement_material", None, {"program_requirement_id": rid, "material": m, **x})
                     for m, x in _materials(p, out).items()]
            rows += [Row(table, None, {"program_requirement_id": rid, **p.columns(obj, x)})
                     for obj, table, _ in DETAILS.values() for x in out.get(obj) or []]
            rows += [Row("application_round", None, {"program_requirement_id": rid, **p.columns("申请批次", r)})
                     for r in q.get(REQUIREMENT_ROUNDS, out["申请批次"])]
            rows += [Row("min_condition_item", None, {"program_requirement_id": rid, **p.columns("最低申请条件项", c)})
                     for c in out["最低申请条件项"]]
            rows += [Row("requirement_item_source", None, {"program_requirement_id": rid, **verified, **{k: v for k, v in p.columns("要求项出处", s).items() if k in kept}})
                     for s in q.get(REQUIREMENT_SOURCES, out["要求项出处"])]
            rows += [Row("pending_requirement_item", None, {"program_requirement_id": rid, "found_at": now,
                                                            **p.columns("待核对项", x)})
                     for x in q.get(REQUIREMENT_PENDING, out["待核对项"])]
            created += 1
        return Writes(rows=rows, events=events if created else [])


def _identity(conn, pid):
    return conn.execute(
        "SELECT s.id, s.school_name, coalesce(p.program_name_en, p.program_name), p.program_page"
        " FROM program p JOIN school s ON s.id = p.school_id WHERE p.id = %s", (pid,)).fetchone()


def _find_new(ctx, schools) -> list[dict]:
    """读列表：库中没有的项目、已有项目缺少的申请季（2.1 第 2、3 步）。"""
    conn, name = ctx.conn, ctx.request.inputs["学校"]
    school = conn.execute("SELECT id FROM school WHERE school_name = %s", (name,)).fetchone()
    found = []
    for prog in ctx.extension(SITE_LIST)({"学校": {"学校名称": name}})["列表中的项目"]:
        entry = (prog.get("官网页面集合") or [None])[0]
        row = _program_id(conn, school[0], prog["项目名称"], prog["项目名称"]) if school else None
        if row is None:
            found.append({"项目名称": prog["项目名称"], "入口页": entry})
            continue
        if (schools.get(name) or {}).get("extract") == "ai":
            continue  # 已有项目由它自己的同步任务重新抽取，这里不另问大模型
        try:
            out = ctx.extension(SITE_PARSER)({"学校": {"学校名称": name}, "申请项目": prog})
        except site.SiteError:
            continue  # 读不出申请季：留给该项目自己的同步任务登记待核对
        seasons = {q["申请季"] for q in out["项目要求"]}
        have = {r[0] for r in conn.execute("SELECT season FROM program_requirement WHERE program_id = %s", (row[0],))}
        for season in sorted(seasons - have):
            found.append({"项目名称": prog["项目名称"], "入口页": entry, "申请季": season})
    return found


def _discover(ctx, schools):
    """列表中发现的经“发现新项目”交给查询；查询对已入库的不重复建。"""
    conn, name, found = ctx.conn, ctx.request.inputs["学校"], ctx.gathered
    school = conn.execute("SELECT id FROM school WHERE school_name = %s", (name,)).fetchone()
    rows = _source_policy_rows(conn, ctx.projection, schools.get(name), school[0]) + _school_rows(conn, schools.get(name), school[0]) if school else []
    if not found:
        return Writes(rows=rows, events=[])
    return Writes(rows=rows, events=[FOUND], payload={"学校": name, "项目": found, "来源": SOURCE})


def _sync_program(ctx, today, clock, schools):
    """一个已有项目：逐项比较并记录（2.2 第 4、5 步）。"""
    conn, p = ctx.conn, ctx.projection
    pid = ctx.request.target[1]
    school_id, school, _, pages = _identity(conn, pid)
    out = ctx.gathered
    day, now = today(school), clock()
    writable = set(p.activity(SYNC).writes["program_requirement"])
    rows = _source_policy_rows(conn, p, schools.get(school), school_id)
    rows += _school_rows(conn, schools.get(school), school_id)
    removes, events, items = [], set(), set()
    fetched = out["申请项目"].get("官网页面集合")
    if fetched is not None and list(fetched) != list(pages or []):
        rows.append(Row("program", pid, {"program_page": list(fetched)}))
    facts = {k: v for k, v in p.columns(PROGRAM, out["申请项目"]).items() if k in ("programme_code", "offering_unit")}
    names = out["申请项目"]
    if names["项目名称"] != names["项目英文名称"]:  # 读到了中文名；没读到的保留库中的
        facts |= p.columns(PROGRAM, {k: names[k] for k in ("项目名称", "项目英文名称")})
    if facts:
        now_have = conn.execute(f"SELECT {', '.join(facts)} FROM program WHERE id = %s", (pid,)).fetchone()
        if tuple(facts.values()) != tuple(now_have):
            rows.append(Row("program", pid, facts))
    for q in out["项目要求"]:
        rec = conn.execute(f"SELECT id, {', '.join(sorted(writable))} FROM program_requirement"
                           " WHERE program_id = %s AND season = %s AND stream = %s", (pid, q["申请季"], q["分支"])).fetchone()
        if rec is None:
            continue  # 新的申请季或分支由发现任务交给查询
        sources_out = {x["要求项"]: x for x in q.get(REQUIREMENT_SOURCES, out["要求项出处"])}
        pending_out = {x["要求项"]: x for x in q.get(REQUIREMENT_PENDING, out["待核对项"])}
        rid, current = rec[0], dict(zip(sorted(writable), rec[1:]))
        owner = (REQ, rid)
        sources = dict(conn.execute("SELECT item, id FROM requirement_item_source WHERE program_requirement_id = %s", (rid,)).fetchall())
        pending = dict(conn.execute("SELECT item, id FROM pending_requirement_item WHERE program_requirement_id = %s", (rid,)).fetchall())

        def verified(item):
            src = sources_out.get(item)
            if src is None:
                return
            vals = {"source_page": src["来源页面"], "verified_at": day, "source_scope": p.columns("要求项出处", src).get("source_scope")}
            rows.append(Row("requirement_item_source", sources[item], vals) if item in sources
                        else Row("requirement_item_source", None, {"program_requirement_id": rid, "item": item, **vals}))
            if item in pending:
                removes.append(("pending_requirement_item", pending[item]))

        def first_time(item, old):
            """这一项以前没有取过（如模型新加的要求项）：补上取值，不算官网有变化。"""
            return old is None and item not in sources and item not in pending

        def changed(item, old, new):
            rows.append(Row("requirement_change", None, {"program_requirement_id": rid, "item": item, "old_value": _text(old),
                                                         "new_value": _text(new), "synced_at": now}))
            events.add(CHANGED)
            items.add(item.partition(":")[0])

        for item, new in p.columns(REQ, q).items():
            if item not in writable or item in pending_out:
                continue
            old = current[item]
            if _text(old) == _text(new):
                verified(item)
                continue
            row = Row("program_requirement", rid, {item: new}, item=(owner, item))
            if rules.check_item(p, SYNC, owner, item, {}, conn):  # 有手动修正：入口不写该项；与修正值不同时写冲突
                manual = conn.execute("SELECT corrected_value, corrected_at FROM manual_correction WHERE program_requirement_id = %s"
                                      " AND corrected_item = %s ORDER BY corrected_at DESC LIMIT 1", (rid, item)).fetchone()
                open_same = conn.execute("SELECT 1 FROM requirement_conflict WHERE program_requirement_id = %s AND item = %s"
                                         " AND official_value = %s AND human_confirmation IS NULL", (rid, item, _text(new))).fetchone()
                rows.append(row)
                if manual and _text(new) != manual[0] and not open_same:
                    page = (sources_out.get(item) or {}).get("来源页面", "")
                    rows.append(Row("requirement_conflict", None, {
                        "program_requirement_id": rid, "item": item, "found_at": now, "official_value": _text(new),
                        "manual_value": manual[0], "sources_and_times": f"官网 {page} {day}；网申系统 {manual[1]:%Y-%m-%d}"}))
                    events.add(CONFLICT)
                continue
            rows.append(row)
            if not first_time(item, old):
                changed(item, old, new)
            verified(item)

        if ROUNDS in sources_out and ROUNDS not in pending_out:
            _sync_rounds(conn, p, rid, q.get(REQUIREMENT_ROUNDS, out["申请批次"]), rows, changed)
            verified(ROUNDS)
        if MATERIALS in sources_out and MATERIALS not in pending_out:
            cols = ("category", *MATERIAL_DETAILS)
            have = {m: (mid, dict(zip(cols, x))) for m, mid, *x in conn.execute(
                f"SELECT material, id, {', '.join(cols)} FROM requirement_material WHERE program_requirement_id = %s", (rid,))}
            new_list = _materials(p, out)
            for m, x in new_list.items():
                if m not in have:
                    rows.append(Row("requirement_material", None, {"program_requirement_id": rid, "material": m, **x}))
                    changed(MATERIALS, "", m)
                elif have[m][1] != x:  # 类别改正（Q-241）、补上说明：材料本身没变，不算差异
                    rows.append(Row("requirement_material", have[m][0], x))
                    if have[m][1]["necessity"] and have[m][1]["necessity"] != x["necessity"]:
                        changed(f"{MATERIALS}:{m}", have[m][1]["necessity"], x["necessity"])
            for m, (mid, _) in have.items():
                if m not in new_list:
                    removes.append(("requirement_material", mid))
                    changed(MATERIALS, m, "")
            verified(MATERIALS)
        for item, (obj, table, key) in DETAILS.items():
            if item in sources_out and item not in pending_out:
                known = item in sources or item in pending
                _sync_details(conn, rid, item, table, key, [p.columns(obj, x) for x in out.get(obj) or []], rows, removes,
                              changed if known else lambda *_: None)
                verified(item)
        for sub in sources_out:  # 要求项里单独有出处的部分（如项目另要的材料、全校的有效期）
            if ":" in sub and sub.partition(":")[0] not in pending_out:
                verified(sub)
        if CONDITIONS in sources_out and CONDITIONS not in pending_out:
            have = {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT score_item, id, min_value FROM min_condition_item WHERE program_requirement_id = %s", (rid,))}
            for c in out["最低申请条件项"]:
                k, v = c["成绩项"], c["最低值"]
                if k not in have:
                    rows.append(Row("min_condition_item", None, {"program_requirement_id": rid, "score_item": k, "min_value": v}))
                    changed(f"{CONDITIONS}:{k}", "", v)
                elif _text(float(have[k][1])) != _text(float(v)):
                    rows.append(Row("min_condition_item", have[k][0], {"min_value": v}))
                    changed(f"{CONDITIONS}:{k}", have[k][1], v)
            for k in have.keys() - {c["成绩项"] for c in out["最低申请条件项"]}:  # 官网不再列出
                removes.append(("min_condition_item", have[k][0]))
                changed(f"{CONDITIONS}:{k}", have[k][1], "")
            verified(CONDITIONS)

        for item, x in pending_out.items():  # 标上要求项：顾问核对过的项由入口按规则不再登记（Q-237）
            vals = p.columns("待核对项", x)
            if item in pending:  # 重复失败只更新原因和来源页，保留首次发现时间（2.6）
                rows.append(Row("pending_requirement_item", pending[item], {k: v for k, v in vals.items() if k != "item"},
                                item=(owner, item)))
            else:
                rows.append(Row("pending_requirement_item", None, {"program_requirement_id": rid, "found_at": now, **vals},
                                item=(owner, item)))
    return Writes(rows=rows, removes=removes, events=sorted(events), payload={"要求项": sorted(items)} if CHANGED in events else {})


def _digest(x) -> str:
    return "；".join(_text(v) for v in x.values() if v not in (None, ""))


def _sync_extracted(ctx, clock, schools):
    """没有解析规则的学校再次同步（Q-223）：与库中相同的不动；不同或新出现的列待核对，原值继续有效。"""
    conn, p, out = ctx.conn, ctx.projection, ctx.gathered
    pid = ctx.request.target[1]
    school_id, school, *_ = _identity(conn, pid)
    rows, removes, now = _source_policy_rows(conn, p, schools.get(school), school_id), [], clock()
    writable = [c for c in p.activity(SYNC).writes["program_requirement"] if c not in ("season", "stream", "obtained_by")]
    children = {ROUNDS: ("申请批次", "application_round", ("round_name", "applicant_scope", "opens_on", "closes_on")),
                MATERIALS: (None, "requirement_material", ("material",)),
                "language_scores": ("语言成绩要求", "language_score_requirement", ("exam", "min_score")),
                "documents": ("文书要求", "document_requirement", ("document_name", "length_limit", "points"))}
    for q in out["项目要求"]:
        rec = conn.execute(f"SELECT id, {', '.join(writable)} FROM program_requirement WHERE program_id = %s AND season = %s AND stream = %s",
                           (pid, q["申请季"], q["分支"])).fetchone()
        if rec is None:
            continue
        rid, current = rec[0], dict(zip(writable, rec[1:]))
        pages = {x["要求项"]: x["来源页面"] for x in out["要求项出处"]}
        pending = {item: (i, why) for item, i, why in conn.execute(
            "SELECT item, id, reason FROM pending_requirement_item WHERE program_requirement_id = %s", (rid,))}
        unread = {x["要求项"]: x for x in out["待核对项"]}
        new, old = {}, {}
        for item, v in p.columns(REQ, q).items():
            if item in writable and item in pages:
                new[item], old[item] = _text(v), _text(current[item])
        for item, (obj, table, cols) in children.items():
            if item not in pages:
                continue
            fresh = list(_materials(p, out)) if obj is None else [p.columns(obj, x) for x in (q.get(obj) or out.get(obj) or [])]
            fresh = [{"material": m} for m in fresh] if obj is None else fresh
            have = [dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE program_requirement_id = %s", (rid,))]
            new[item], old[item] = ("\n".join(sorted(_digest({c: x.get(c) for c in cols}) for x in xs)) for xs in (fresh, have))
        for item in new:
            if new[item] == old[item]:
                if item in pending and pending[item][1].startswith(extracted.CHANGED):
                    removes.append(("pending_requirement_item", pending[item][0]))  # 官网又与库中相同
                continue
            unread[item] = {"要求项": item, "待核对原因": extracted.CHANGED + new[item][:600],
                            "原因类别": p.object("待核对项").members["原因类别"].name_of(site.UNCLEAR), "来源页面": pages[item]}
        for item, x in unread.items():
            vals = p.columns("待核对项", x)
            if item not in pending:
                if new.get(item) != old.get(item) or not _known(conn, rid, item):  # 值没变而提示不全的，核对过就不再提
                    rows.append(Row("pending_requirement_item", None, {"program_requirement_id": rid, "found_at": now, **vals}, item=((REQ, rid), item)))
            elif pending[item][1] != vals["reason"]:
                rows.append(Row("pending_requirement_item", pending[item][0], {k: v for k, v in vals.items() if k != "item"}, item=((REQ, rid), item)))
    return Writes(rows=rows, removes=removes, events=[])


def _known(conn, rid, item) -> bool:
    """这一项已经有出处（以前取到过，或顾问核对过）：这次没找到不改变它。"""
    return conn.execute("SELECT 1 FROM requirement_item_source WHERE program_requirement_id = %s AND item = %s", (rid, item)).fetchone() is not None


def _sync_details(conn, rid, item, table, key, new, rows, removes, changed):
    """语言成绩要求、文书要求：按考试或文书名称逐条比较；官网不再列出的删掉，写差异记录。"""
    cols = sorted({k for x in new for k in x} - {key})
    have = {r[0]: (r[1], dict(zip(cols, r[2:]))) for r in conn.execute(
        f"SELECT {', '.join([key, 'id', *cols])} FROM {table} WHERE program_requirement_id = %s", (rid,))}

    def words(x):
        return "；".join(_text(x[c]) for c in cols if x.get(c))
    for x in new:
        name, rest = x[key], {c: x.get(c) for c in cols}
        if name not in have:
            rows.append(Row(table, None, {"program_requirement_id": rid, **x}))
            changed(f"{item}:{name}", "", words(rest))
        elif have[name][1] != rest:
            rows.append(Row(table, have[name][0], rest))
            changed(f"{item}:{name}", words(have[name][1]), words(rest))
    for name in have.keys() - {x[key] for x in new}:
        removes.append((table, have[name][0]))
        changed(f"{item}:{name}", words(have[name][1]) or name, "")


def _sync_rounds(conn, p, rid, rounds, rows, changed):
    """按批次名称比较；官网上消失的批次不删（可能已被申请引用），写在差异记录中，只记一次（2.3）。"""
    have = {r[0]: (r[1], _text(r[2]) or None, _text(r[3]) or None, r[4]) for r in conn.execute(
        "SELECT round_name, id, opens_on, closes_on, applicant_scope FROM application_round WHERE program_requirement_id = %s", (rid,))}
    names = set()
    for r in rounds:
        cols = p.columns("申请批次", r)
        name = cols["round_name"]
        names.add(name)
        span = f"{_text(cols.get('opens_on'))}～{_text(cols.get('closes_on'))}"
        if name not in have:
            rows.append(Row("application_round", None, {"program_requirement_id": rid, **cols}))
            changed(f"{ROUNDS}:{name}", "", span)
            continue
        round_id, opens, closes, scope = have[name]
        if (opens, closes) != (_text(cols.get("opens_on")) or None, _text(cols.get("closes_on")) or None):
            rows.append(Row("application_round", round_id, {k: v for k, v in cols.items() if k != "round_name"}))
            changed(f"{ROUNDS}:{name}", f"{opens or ''}～{closes or ''}", span)
        elif scope != cols.get("applicant_scope"):  # 补上适用申请人：日期没变，不算差异
            rows.append(Row("application_round", round_id, {"applicant_scope": cols.get("applicant_scope")}))
    for name, (_, opens, closes, _) in have.items():
        last = conn.execute("SELECT new_value FROM requirement_change WHERE program_requirement_id = %s AND item = %s"
                            " ORDER BY synced_at DESC LIMIT 1", (rid, f"{ROUNDS}:{name}")).fetchone()
        if name not in names and (last is None or last[0] != GONE):
            changed(f"{ROUNDS}:{name}", f"{opens or ''}～{closes or ''}", GONE)
