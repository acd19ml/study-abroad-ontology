"""项目知识库的查询（模块设计第 3 节）。只读，不经业务活动入口。"""
import json

from server import tasks
from server.db.rows import json_value as _json
from server.db.rows import rows as _rows
from server.registration import SHARED, Within, reads

from .extensions.by_applicant import split
from .site import UNCLEAR, UNREADABLE

APP = "申请"

LIST = """
WITH local AS (SELECT s.id AS school_id, (%(now)s::timestamptz AT TIME ZONE coalesce(%(tz)s::jsonb ->> s.school_name, 'UTC'))::date AS today
               FROM school s),
latest AS (SELECT program_id, max(season) AS season FROM program_requirement GROUP BY program_id),
rounds AS (
  SELECT q.program_id, r.closes_on, lo.today FROM application_round r
  JOIN program_requirement q ON q.id = r.program_requirement_id
  JOIN latest l ON l.program_id = q.program_id AND l.season = q.season
  JOIN program pp ON pp.id = q.program_id JOIN local lo ON lo.school_id = pp.school_id)
SELECT s.region, s.school_name, s.school_en, coalesce(s.short_names, '{}'), p.id::text, p.program_name, p.program_name_en, split_part(p.offering_unit, ' · ', 1), l.season,
  (SELECT min(closes_on) FROM rounds WHERE program_id = p.id AND closes_on >= today),
  EXISTS (SELECT 1 FROM rounds WHERE program_id = p.id),
  EXISTS (SELECT 1 FROM rounds WHERE program_id = p.id)
    AND NOT EXISTS (SELECT 1 FROM rounds WHERE program_id = p.id AND (closes_on IS NULL OR closes_on >= today)),
  (SELECT count(*) FROM pending_requirement_item i JOIN program_requirement q ON q.id = i.program_requirement_id
   WHERE q.program_id = p.id) AS pending
FROM program p JOIN school s ON s.id = p.school_id LEFT JOIN latest l ON l.program_id = p.id
WHERE %(country)s::text IS NULL OR s.region = %(country)s
ORDER BY s.region, s.school_name, pending DESC, p.program_name
"""


def _is_school(asked: str, names: list[str]) -> bool:
    """全称、英文名或简称，不分大小写。"""
    return asked.strip().lower() in (n.lower() for n in names)


def _has_words(asked: str, names: list[str], short: list[str]) -> bool:
    """每个词都出现在项目的中英文名称、学院或学校名称里；学校简称太短，须整词相同。"""
    text, short = " ".join(names).lower(), [x.lower() for x in short]
    return all(w in text or w in short for w in asked.lower().split())


def program_list(conn, now, timezones: dict, country=None, school=None, college=None, name=None, closed=None) -> dict:
    """页面和问 AI 共用的项目搜索（Q-289）。按国家或地区、学校分组；每项给最新申请季、该季最早一个还没截止的截止日期（都已截止时 all_closed）、待核对项数（Q-229）。
    “还没截止”按学校所在地的当天（timezones：学校名称 -> 时区，没有配置的按 UTC）。"""
    groups: list[dict] = []
    for region, school_name, school_en, short, pid, cn, en, unit, season, deadline, known, all_closed, pending in conn.execute(
            LIST, {"now": now, "tz": json.dumps(timezones), "country": country}):
        if (school and not _is_school(school, [school_name, school_en or "", *short]) or college and college.lower() not in (unit or "").lower()
                or name and not _has_words(name, [cn, en or "", unit or "", school_name, school_en or ""], short)
                or closed is not None and not (known and all_closed is closed)):
            continue
        if not groups or groups[-1]["region"] != region:
            groups.append({"region": region, "schools": []})
        schools = groups[-1]["schools"]
        if not schools or schools[-1]["school_name"] != school_name:
            schools.append({"school_name": school_name, "programs": []})
        schools[-1]["programs"].append({"id": pid, "program_name": cn, "program_name_en": en, "college": unit, "season": season,
                                        "next_deadline": deadline.isoformat() if deadline else None,
                                        "has_rounds": known, "all_closed": all_closed, "pending": pending})
    return {"groups": groups}


REQ_COLS = ("id", "season", "stream", "min_requirements", "general_requirements", "language_requirement", "ps_points", "ps_answer_mode",
            "ps_point_word_limit", "ps_submission", "ps_extra", "curriculum", "ps_word_limit", "ps_char_limit",
            "ps_limit_certainty", "study_mode", "teaching_language", "credits", "tuition_fee", "application_fee", "admission_deposit",
            "scholarships", "interview", "pre_entry_courses", "programme_features", "career_prospects", "non_local_limits",
            "contact_email", "language_need", "language_exemption", "obtained_by", "row_version")
RECENT_CHANGES = 20
BY_APPLICANT = ("min_requirements", "language_requirement", "language_exemption", "tuition_fee", "application_fee")  # 官网会按申请人身份分别写的
CHILDREN = {  # 键：(表, 列, 排序)
    "rounds": ("application_round", ("id", "round_name", "applicant_scope", "opens_on", "closes_on", "results_on", "rolling"),
               "closes_on NULLS LAST, round_name"),
    "min_conditions": ("min_condition_item", ("score_item", "min_value"), "score_item"),
    "sources": ("requirement_item_source", ("item", "source_page", "source_scope", "quote", "verified_at", "verified_by"), "item"),
    "materials": ("requirement_material", ("material", "category", "necessity", "copies", "note"), "material"),
    "language_scores": ("language_score_requirement", ("exam", "min_score", "validity", "not_accepted"), "exam"),
    "documents": ("document_requirement", ("document_name", "necessity", "points", "length_limit", "format", "submission"), "document_name"),
    "pending": ("pending_requirement_item", ("id", "item", "reason", "cause", "source_page", "found_at"), "found_at, item"),
    "manual_corrections": ("manual_correction", ("id", "corrected_item", "corrected_value", "source", "corrected_at"),
                           "corrected_at DESC"),
    "conflicts": ("requirement_conflict", ("id", "item", "found_at", "official_value", "manual_value", "sources_and_times",
                                           "human_confirmation", "row_version"), "found_at DESC"),
    "changes": ("requirement_change", ("item", "old_value", "new_value", "synced_at"), f"synced_at DESC LIMIT {RECENT_CHANGES}"),
}


def program_detail(conn, pid) -> dict | None:
    """各申请季（新的在前）、分支的要求，及材料要求、申请批次、出处、待核对项、手动修正、冲突（含已确认的）、最近的差异记录。
    窗口状态不在此现算：BA-L1 只定义了申请目标批次的窗口（fact.apply.round_window），界面按日期显示。"""
    head = _rows(conn, "SELECT p.id, p.program_name, p.program_name_en, p.program_page, p.programme_code, p.offering_unit, s.id, s.school_name, s.school_en, s.region"
                       " FROM program p JOIN school s ON s.id = p.school_id WHERE p.id = %s", (pid,),
                 ("id", "program_name", "program_name_en", "program_page", "programme_code", "offering_unit", "school_id", "school_name", "school_en", "region"))
    if not head:
        return None
    out = head[0]
    out["streams"] = [r[0] for r in conn.execute("SELECT stream FROM program_stream WHERE program_id = %s ORDER BY stream", (pid,))]
    reqs = _rows(conn, f"SELECT {', '.join(REQ_COLS)} FROM program_requirement WHERE program_id = %s ORDER BY season DESC, stream",
                 (pid,), REQ_COLS)
    for q in reqs:
        for key, (table, cols, order) in CHILDREN.items():
            q[key] = _rows(conn, f"SELECT {', '.join(cols)} FROM {table} WHERE program_requirement_id = %s ORDER BY {order}",
                           (q["id"],), cols)
        q["by_applicant"] = by_applicant(q)
    out["requirements"] = reqs
    return out


def by_applicant(q: dict) -> list[dict]:
    """各项要求适用哪一类申请人（rule.apply.by_applicant）。材料只列写明了适用哪一类的。"""
    said = [(k, *x) for k in BY_APPLICANT if q[k] for x in split(q[k])]
    said += [(f"materials:{m['material']}", *x) for m in q["materials"] if m["note"] for x in split(m["note"]) if x[0]]
    return [{"item": item, "applicant_scope": who, "content": content} for item, who, content in said]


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


NAMES = {"conflict": "要求有冲突", "pending": "要求待核对", "fetch_failed": "官网没取到"}  # 工作台事项的类别
WORKBENCH = """
SELECT 'conflict', x.id::text, x.item, x.found_at, p.id::text, s.school_name || ' · ' || p.program_name, NULL, NULL
FROM requirement_conflict x JOIN program_requirement q ON q.id = x.program_requirement_id
JOIN program p ON p.id = q.program_id JOIN school s ON s.id = p.school_id WHERE x.human_confirmation IS NULL
UNION ALL
SELECT 'pending', x.id::text, x.item, x.found_at, p.id::text, s.school_name || ' · ' || p.program_name, x.reason, x.source_page
FROM pending_requirement_item x JOIN program_requirement q ON q.id = x.program_requirement_id
JOIN program p ON p.id = q.program_id JOIN school s ON s.id = p.school_id
WHERE EXISTS (SELECT 1 FROM application a WHERE a.program_requirement_id = q.id AND {mine})
ORDER BY 4 DESC
"""


# 取官网的任务：同一项目，或同一学校、项目名称、申请季的最近一次，重试后仍失败的列出；以后成功即消失（Q-256）
FAILED_FETCHES = """
SELECT activity, id::text, updated_at, program_id, title, error FROM (
  SELECT DISTINCT ON (activity, object_pk, school, program, season) t.*, p.id::text AS program_id,
         coalesce(s.school_name, t.school) || ' · ' || coalesce(p.program_name, t.program, '项目列表') AS title
  FROM (SELECT id, status, error, updated_at, created_at, object_pk, result, params->>'activity_id' AS activity,
               params->'inputs'->>'学校' AS school, params->'inputs'->>'项目名称' AS program, params->'inputs'->>'申请季' AS season
        FROM task WHERE params->>'activity_id' = ANY(%s) AND NOT coalesce(result ? 'split', false)) t
  LEFT JOIN program p ON p.id::text = t.object_pk LEFT JOIN school s ON s.id = p.school_id
  ORDER BY activity, object_pk, school, program, season, t.created_at DESC) x
WHERE status = 'failed' ORDER BY updated_at DESC
"""


NEEDS = "fact.apply.pending_needs_consultant"
# 随所属要求项一起判断的
ITEM_OBJECTS = {"rounds": "申请批次", "min_conditions": "最低申请条件项", "materials": "材料要求", "language_scores": "语言成绩要求",
                "documents": "文书要求"}  # 不在项目要求表上、按子对象记的要求项


def item_name(p, item: str) -> str:
    """要求项的业务名称；指名子项的写成“材料要求（简历）”。"""
    base, _, part = item.partition(":")
    members = p.labels()["members"]
    name = ITEM_OBJECTS.get(base) or next((members[k]["name"] for k in (f"{p.object(o).id}/{base}" for o in ("项目要求", "申请项目")) if k in members), base)
    return f"{name}（{part}）" if part else name


MEMBER_OF = {"documents": "materials", "language_scores": "language_requirement",
             "language_exemption": "language_requirement"}


def _needs_consultant(ctx, rec, item) -> bool:
    """待核对的这一项要不要列给当前顾问（Q-266、Q-290）：口径在 BA-L1，读到的申请只有自己学生的；这里只把子项换成它所属的成员。"""
    base = item.partition(":")[0]
    return ctx.fact(NEEDS, ("待核对项", rec), given={"待核对项.要求项": MEMBER_OF.get(base, base)}) == "是"


@reads("application", "task")
def workbench_items(ctx, kinds: dict) -> list[dict]:
    """工作台事项（web.md 第 3 节）：未确认的冲突、取官网失败的给所有顾问；待核对项给有学生正在申请这个项目的顾问（Q-290）。
    kinds：'conflict'/'pending' -> 对象的元素 ID，或业务活动的元素 ID（界面据此取名称）。"""
    mine, args = ctx.within(APP, "a")
    found = ctx.conn.execute(WORKBENCH.format(mine=mine), args).fetchall()
    said = lambda k, item, reason: f"{item_name(ctx.p, item)}：{reason or '官网与手动修正不一致'}"  # noqa: E731
    return [{"source": "program_knowledge", "category": f"requirement_{k}", "name": NAMES[k], "about": ["申请项目", pid], "note": said(k, item, reason),
             "kind": kinds[k], "record": rec, "item": item, "at": _json(at),
             "title": title, "link": f"/programs/{pid}", "data": {} if reason is None else {
                 "reason": reason, "page": page, "where": "portal" if "网申系统" in reason else "site"}}  # 去网申系统核实，还是去官网核对（Q-252）
            for k, rec, item, at, pid, title, reason, page in found
            if k != "pending" or _needs_consultant(ctx, rec, item)] + [
        {"source": "program_knowledge", "category": "fetch_failed", "name": NAMES["fetch_failed"], "about": ["申请项目", pid] if pid else None, "kind": kinds[k], "record": rec, "item": None, "at": _json(at), "title": title,
         "note": error, "link": f"/programs/{pid}" if pid else "/programs"}
        for k, rec, at, pid, title, error in ctx.conn.execute(FAILED_FETCHES, ([k for k in kinds if k.startswith("act.")],))]


@reads("application")
def school_of(conn, table: str, pk) -> str | None:
    """对象所属学校的名称（“今天”按学校所在地，Q-209）。"""
    sql = SCHOOL_OF.get(table)
    row = conn.execute(sql, (pk,)).fetchone() if sql else None
    return row and row[0]


@reads("site_snapshot")
def page_results(conn, since) -> list[tuple]:
    """每个网址自 since 起最后一次取页的结果：(学校编号, 网址, 结果, 说明)。"""
    return conn.execute("SELECT DISTINCT ON (url) scope, url, outcome, detail FROM site_snapshot WHERE fetched_at >= %s"
                        " ORDER BY url, id DESC", (since,)).fetchall()


@reads("task")
def sync_progress(conn, sync: str, now) -> dict | None:
    """最近一次同步官网进行到哪里：各校取了几个项目，哪些没取到。从没同步过的为 None。"""
    root = conn.execute("SELECT id, created_at FROM task WHERE params->>'activity_id' = %s AND object_pk IS NULL"
                        " AND NOT params ? 'split' ORDER BY created_at DESC LIMIT 1", (sync,)).fetchone()
    if root is None:
        return None
    rows = tasks.batch(conn, str(root[0]))
    names = {i: (school, name) for i, school, name in conn.execute(
        "SELECT p.id::text, s.school_name, p.program_name FROM program p JOIN school s ON s.id = p.school_id WHERE p.id::text = ANY(%s)",
        ([x["params"]["target"][1] for x in rows if x["params"].get("target")],))}
    schools, failures = {}, []
    for x in rows:
        inputs, target = x["params"].get("inputs", {}), x["params"].get("target")
        school, program = names.get(target[1], (None, None)) if target else (inputs.get("学校"), inputs.get("项目名称"))
        if school is None:
            continue
        s = schools.setdefault(school, {"school_name": school, "listing": False, "total": 0, "done": 0, "failed": 0, "retrying": 0})
        waiting = x["status"] in ("pending", "running")
        s["retrying"] += x["status"] == "pending" and x["attempts"] > 0
        if program is None:
            s["listing"] = s["listing"] or waiting
        else:
            s["total"] += 1
            s["done"] += x["status"] == "done"
        if not waiting and x["status"] != "done":
            s["failed"] += 1
            failures.append({"task": x["id"], "school_name": school, "program_name": program, "reason": x["error"]})
    running = any(x["status"] in ("pending", "running") for x in rows)
    ended = None if running else max((x["updated_at"] for x in rows), default=root[1])
    return {"started_at": root[1], "finished_at": ended, "running": running, "seconds": max(0, int(((ended or now) - root[1]).total_seconds())),
            "schools": sorted(schools.values(), key=lambda s: s["school_name"]), "failures": failures}


CAUSES = """
SELECT s.school_name, x.cause, x.reason, x.item, x.source_page, x.found_at, p.id::text, p.program_name
FROM pending_requirement_item x JOIN program_requirement q ON q.id = x.program_requirement_id
JOIN program p ON p.id = q.program_id JOIN school s ON s.id = p.school_id
WHERE x.cause <> %s ORDER BY p.program_name, x.item
"""


def pending_causes(conn) -> list[dict]:
    """不归顾问处理的待核对项：同一学校、同一原因合为一行，涉及项目多的在前（US-0402-AC8）。"""
    found: dict[tuple, dict] = {}
    for school, cause, reason, item, page, at, pid, name in conn.execute(CAUSES, (UNCLEAR,)):
        x = found.setdefault((school, cause, reason), {"school_name": school, "cause": cause, "reason": reason, "items": set(), "programs": {}, "found_at": at})
        x["items"].add(item)
        x["programs"].setdefault(pid, {"id": pid, "program_name": name, "page": page})
        x["found_at"] = min(x["found_at"], at)
    out = []
    for x in found.values():
        programs = list(x["programs"].values())
        pages = {y["page"] for y in programs}
        out.append({**x, "items": sorted(x["items"]), "programs": programs, "page": pages.pop() if len(pages) == 1 else None})
    return sorted(out, key=lambda x: (x["cause"] != UNREADABLE, -len(x["programs"]), x["school_name"], x["reason"]))


def register(q, timezones: dict, kinds: dict, sync: str) -> None:
    @q.query("sync_progress", SHARED)
    def progress(ctx):
        return sync_progress(ctx.conn, sync, ctx.now())

    @q.query("program_list", SHARED)
    def programs(ctx, country=None, school=None, college=None, name=None, closed=None):
        return program_list(ctx.conn, ctx.now(), timezones, country, school, college, name, closed)

    @q.query("pending_causes", SHARED)
    def causes(ctx):
        return {"causes": pending_causes(ctx.conn)}

    @q.query("requirement_item_names", SHARED)
    def names(ctx, items):
        """要求项的编号对应的名称。"""
        return {x: item_name(ctx.p, x) for x in items}

    @q.query("program_detail", SHARED)
    def detail(ctx, id):
        return program_detail(ctx.conn, id)

    @q.query("program_items", Within(APP), workbench="program_knowledge")
    def items(ctx):
        """工作台：待核对的要求、与官网冲突的手动修正和取不到的项目。"""
        return workbench_items(ctx, kinds)
