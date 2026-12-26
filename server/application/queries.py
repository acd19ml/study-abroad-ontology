"""申请的查询（模块设计 application.md 第 3 节）和处理函数需要的跨模块取数。只读。

登记到查询入口的在 register 中；其余是它们和处理函数用的取数函数。读取其他模块的表都写在本文件，并用 reads 登记。
"""
from datetime import date

from server import rules
from server.db.rows import rows as _rows
from server.registration import Of, Within, reads

APP = "申请"
TODAY = "今天"  # 系统参数：学校所在地的当天日期（rules.md 第 3 节）
NOT_SUBMITTED = "fact.apply.not_submitted"
LIMIT_USABLE = "fact.apply.ps_limit_usable"
FACTS = {"round_window": "fact.apply.round_window", "ready_to_submit": "fact.apply.ready_to_submit",
         "materials_finalized": "fact.apply.materials_finalized", "eligibility": "fact.apply.eligibility"}
CONFIRM = "act.apply.record_checklist_confirmation"
CHANGE = "obj.apply.requirement_change"
ROUND, STUDENT, WHO = "申请批次", "学生", "学生.学生身份"
SUITS = "fact.apply.round_suits_student"
APPLICATION, PROGRAM = "obj.apply.application", "obj.apply.program"

APP_COLS = ("id", "student_id", "program_id", "program_name", "school_name", "season", "selected_stream",
            "status", "other_materials_final", "row_version")
APP_SQL = """
    SELECT a.id, a.student_id, a.program_id, p.program_name, s.school_name, a.season, a.selected_stream,
           a.status, a.other_materials_final, a.row_version
    FROM application a JOIN program p ON p.id = a.program_id
    JOIN school s ON s.id = p.school_id"""


@reads("program", "school")
def list_applications(conn, within: tuple[str, list], student=None, status: str | None = None) -> list[dict]:
    """within：范围条件（申请的别名为 a）。"""
    where, args = [within[0]], [*within[1]]
    if student:
        where.append("a.student_id = %s")
        args.append(student)
    if status:
        where.append("a.status = %s")
        args.append(status)
    out = _rows(conn, APP_SQL + " WHERE " + " AND ".join(where) + " ORDER BY a.created_at DESC", args, APP_COLS)
    for a in out:
        a["target_round"] = target_round(conn, a["id"])
    return out


@reads("application_round")
def target_round(conn, aid) -> dict | None:
    r = _rows(conn, "SELECT r.id, r.round_name, r.opens_on, r.closes_on, r.rolling FROM application a"
                    " JOIN application_round r ON r.id = a.target_round_id WHERE a.id = %s", (aid,),
              ("id", "round_name", "opens_on", "closes_on", "rolling"))
    return r[0] if r else None


@reads("application_round")
def round_of(conn, rid) -> dict:
    return _rows(conn, "SELECT id, round_name, closes_on FROM application_round WHERE id = %s", (rid,), ("id", "round_name", "closes_on"))[0]


@reads("program", "school", "application_round", "ps_version")
def application_detail(conn, aid) -> dict | None:
    head = _rows(conn, APP_SQL + " WHERE a.id = %s", (aid,), APP_COLS)
    if not head:
        return None
    out = head[0]
    out["target_round"] = target_round(conn, aid)
    out["ineligible_reason"] = conn.execute("SELECT ineligible_reason FROM application WHERE id = %s", (aid,)).fetchone()[0]
    out["rounds"] = _rows(conn, "SELECT r.id, r.round_name, r.opens_on, r.closes_on, r.rolling FROM application a"
                                " JOIN application_round r ON r.program_requirement_id = a.program_requirement_id"
                                " WHERE a.id = %s ORDER BY r.closes_on NULLS LAST, r.round_name", (aid,),
                          ("id", "round_name", "opens_on", "closes_on", "rolling"))
    # 清单各项：PS 一项在前，其他材料按材料文字，所选分支在后（Q-241）
    out["checklist"] = _rows(conn, """
        SELECT i.id, i.kind, i.material, i.final_version_id, v.version_no, i.confirmed_on, i.row_version
        FROM checklist_item i JOIN material_checklist c ON c.id = i.material_checklist_id
        LEFT JOIN ps_version v ON v.id = i.final_version_id
        WHERE c.application_id = %s
        ORDER BY CASE i.kind WHEN 'ps' THEN 0 WHEN 'other' THEN 1 ELSE 2 END, i.material""", (aid,),
                             ("id", "kind", "material", "final_version", "final_version_no", "confirmed_on", "row_version"))
    out["checklist_sent"] = checklist_sent(conn, aid)
    out["submit_corrections"] = _rows(conn, "SELECT corrected_at, reason FROM application_submit_correction"
                                            " WHERE application_id = %s ORDER BY corrected_at", (aid,), ("corrected_at", "reason"))
    return out


@reads("program", "school")
def one_application(conn, aid) -> dict:
    """已确认存在的一个申请，列与申请列表相同。"""
    return _rows(conn, APP_SQL + " WHERE a.id = %s", (aid,), APP_COLS)[0]


def facts(ctx, aid) -> dict:
    """各业务事实的取值名称。"""
    out = {}
    for k, f in FACTS.items():
        v = ctx.fact(f, (APP, str(aid)))
        out[k] = ctx.p.fact_by_id(f).values.get(v, v)
    return out


def today_of(p, target, conn) -> date | None:
    v = rules.system_param(TODAY, p, target, conn)
    return date.fromisoformat(v) if v else None


def titled(ctx, a: dict) -> dict:
    """加上学生的名称（与别处写法相同，Q-294）、标题和链接。"""
    a = {**a, "student_name": ctx.at.ref("学生", a["student_id"])["名称"]}
    return {**a, "title": f"{a['student_name']} · {a['school_name']} {a['program_name']}", "link": f"/applications/{a['id']}"}


def not_submitted(ctx, a: dict) -> bool:
    return ctx.fact(NOT_SUBMITTED, (APP, a["id"])) == "是"


@reads("requirement_change")
def unseen_changes(conn, aid) -> list[dict]:
    """建立申请之后、上次“已知悉”之后，该申请适用的要求的变化，新的在前（Q-260）。"""
    return _rows(conn, "SELECT x.item, x.old_value, x.new_value, x.synced_at FROM requirement_change x"
                       " JOIN application a ON a.program_requirement_id = x.program_requirement_id"
                       " WHERE a.id = %s AND x.synced_at > coalesce(a.changes_seen_until, a.created_at)"
                       " ORDER BY x.synced_at DESC, x.item", (aid,), ("item", "old_value", "new_value", "synced_at"))


@reads("application_round")
def next_round(conn, aid, today, suits) -> dict | None:
    """还没截止的最早一批，目标批次截止时提示改选用；只取适用于该学生的。"""
    rows = _rows(conn, "SELECT r.id, r.round_name, r.closes_on FROM application a JOIN application_round r"
                       " ON r.program_requirement_id = a.program_requirement_id WHERE a.id = %s AND r.closes_on >= %s"
                       " ORDER BY r.closes_on, r.round_name", (aid, today), ("id", "round_name", "closes_on"))
    return next((r for r in rows if suits(r["id"])), None)


def next_step(a: dict, draft: dict | None, limit_usable: bool, sent: bool, waiting: int) -> dict:
    """接下来做什么（只是建议，不拦任何操作；画板“进行中的申请”）：文字和到哪里做。页面、对话中的组件和问 AI 都用这里的文字。"""
    status = draft and draft["status"]
    if status in (None, "pending_check") and not limit_usable:
        return _step("先补充项目要求", PROGRAM, a["program_id"])
    if a["other_materials_final"] == "yes" and status == "student_final_confirmed":
        return _step("发出申请材料清单" if not sent else f"记录客户确认（还差 {waiting} 项）" if waiting else "记录已递交", APPLICATION, a["id"])
    if status == "student_final_confirmed":
        return _step("确认其他材料已定稿", APPLICATION, a["id"])
    return _step({None: "上传第 1 稿", "pending_check": "等系统检查", "check_failed": "等学生压缩后上传"}.get(
        status, "学生说定稿后记下" if draft and draft["reviewed"] else "请学生核对，核对后记下"), APPLICATION, a["id"], "ps")


def _step(text: str, obj: str, pk: str, part: str | None = None) -> dict:
    return {"text": text, "object": obj, "id": pk, "part": part}


@reads("ps_version")
def awaiting_client(conn, aid) -> tuple[str | None, list[str]]:
    """(清单发出时间, 等客户确认的各项)。文书一项要等学生定稿后才轮到客户确认，在那之前不算。"""
    rows = conn.execute("""
        SELECT c.created_at, i.material FROM checklist_item i JOIN material_checklist c ON c.id = i.material_checklist_id
        LEFT JOIN ps_version v ON v.id = i.final_version_id
        WHERE c.application_id = %s AND i.confirmed_on IS NULL
          AND (i.kind <> 'ps' OR v.status = 'student_final_confirmed' AND NOT EXISTS (
               SELECT 1 FROM ps_version n WHERE n.ps_document_id = v.ps_document_id AND n.version_no > v.version_no))
        ORDER BY CASE i.kind WHEN 'ps' THEN 0 WHEN 'other' THEN 1 ELSE 2 END, i.material""", (aid,)).fetchall()
    return (rows[0][0].isoformat() if rows else None), [m for _, m in rows]


def checklist_sent(conn, aid) -> bool:
    return conn.execute("SELECT 1 FROM material_checklist WHERE application_id = %s", (aid,)).fetchone() is not None


@reads("requirement_material", "requirement_item_source")
def offered_materials(conn, aid) -> list[dict]:
    """发出清单前供顾问勾选的材料（PS 由稿件生成，不在内）：项目自己写的在前，全校统一的在后。"""
    rows = conn.execute("""
        SELECT m.material, m.necessity, m.note, coalesce(o.source_scope, l.source_scope) IS NOT DISTINCT FROM 'school' AS school_wide
        FROM requirement_material m JOIN application a ON a.program_requirement_id = m.program_requirement_id
        LEFT JOIN requirement_item_source o ON o.program_requirement_id = m.program_requirement_id AND o.item = 'materials:' || m.material
        LEFT JOIN requirement_item_source l ON l.program_requirement_id = m.program_requirement_id AND l.item = 'materials'
        WHERE a.id = %s AND m.category <> 'ps' ORDER BY school_wide, m.material""", (aid,)).fetchall()
    return [dict(zip(("material", "necessity", "note", "school_wide"), r)) for r in rows]


@reads("requirement_material")
def has_materials(conn, aid) -> bool:
    return conn.execute("SELECT 1 FROM requirement_material m JOIN application a ON a.program_requirement_id = m.program_requirement_id"
                        " WHERE a.id = %s", (aid,)).fetchone() is not None


# ---------- 处理函数的取数 ----------

@reads("program_requirement")
def requirement_id(conn, program, season, stream):
    r = conn.execute("SELECT id FROM program_requirement WHERE program_id = %s AND season = %s AND stream = %s",
                     (program, season, stream)).fetchone()
    return r and r[0]


@reads("application_round")
def default_round(conn, requirement, today, suits):
    """适用于该学生的批次中还没截止的最早一批，没有时取滚动录取中开放最早的（Q-258、Q-307）。"""
    rows = conn.execute(
        "SELECT id FROM application_round WHERE program_requirement_id = %s"
        " AND (rolling = 'yes' OR closes_on >= %s)"
        " ORDER BY rolling IS NOT DISTINCT FROM 'yes', CASE WHEN rolling = 'yes' THEN NULL ELSE closes_on END,"
        " opens_on NULLS FIRST, round_name", (requirement, today)).fetchall()
    return next((r for (r,) in rows if suits(r)), None)


@reads("student")
def suits_student(p, conn, student, who: str | None = None):
    """返回函数：批次是否适用于该学生，按业务事实的口径求值。who：假设的学生身份（取值编号），不给时取现在的。"""
    if who is None:
        row = conn.execute("SELECT applicant_type FROM student WHERE id = %s", (student,)).fetchone()
        if row is None:
            return lambda r: False  # 没有这个学生：由入口按不存在拒绝
        who = row[0]
    given = {WHO: p.object(STUDENT).members[WHO.partition(".")[2]].name_of(who)}
    return lambda r: rules.compute(p, SUITS, (ROUND, r), conn, given)[0].value == "是"


@reads("application_round")
def rounds_distinguished(conn, requirement) -> bool:
    """这份要求的批次有没有写明适用申请人的。"""
    return conn.execute("SELECT EXISTS (SELECT 1 FROM application_round WHERE program_requirement_id = %s AND applicant_scope IS NOT NULL)",
                        (requirement,)).fetchone()[0]


@reads("application_round")
def is_round_of(conn, round_id, requirement) -> bool:
    return conn.execute("SELECT 1 FROM application_round WHERE id = %s AND program_requirement_id = %s",
                        (round_id, requirement)).fetchone() is not None


def applies_to(conn, aid) -> tuple:
    """申请适用的项目要求、所选分支。"""
    return conn.execute("SELECT program_requirement_id, selected_stream FROM application WHERE id = %s", (aid,)).fetchone()


@reads("requirement_change")
def seen_until(conn, aid, until):
    """记到看到的最近一条变化为止，不后退。"""
    return conn.execute("SELECT greatest(a.changes_seen_until, (SELECT max(x.synced_at) FROM requirement_change x"
                        " WHERE x.program_requirement_id = a.program_requirement_id AND x.synced_at <= %s))"
                        " FROM application a WHERE a.id = %s", (until, aid)).fetchone()[0]


@reads("ps_version", "ps_document")
def current_version(conn, aid) -> tuple | None:
    """PS 当前版本：(主键, 状态)。"""
    return conn.execute("SELECT v.id, v.status FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id"
                        " WHERE d.application_id = %s ORDER BY v.version_no DESC LIMIT 1", (aid,)).fetchone()


@reads("ps_version", "ps_document")
def owns_version(conn, aid, version) -> bool:
    return conn.execute("SELECT 1 FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id"
                        " WHERE v.id = %s AND d.application_id = %s", (version, aid)).fetchone() is not None


@reads("requirement_material")
def materials(conn, requirement) -> list[tuple[str, str]]:
    return conn.execute("SELECT material, category FROM requirement_material WHERE program_requirement_id = %s"
                        " ORDER BY material", (requirement,)).fetchall()


@reads("requirement_change", "manual_correction", "background_fact")
def changed_since_update(conn, aid) -> bool:
    """申请最后一次更新以后，适用的项目要求或学生的背景事实变过。"""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM requirement_change c WHERE c.program_requirement_id = a.program_requirement_id AND c.synced_at > a.updated_at)"
        " OR EXISTS (SELECT 1 FROM manual_correction m WHERE m.program_requirement_id = a.program_requirement_id AND m.corrected_at > a.updated_at)"
        " OR EXISTS (SELECT 1 FROM background_fact f WHERE f.student_id = a.student_id AND f.updated_at > a.updated_at)"
        " FROM application a WHERE a.id = %s", (aid,)).fetchone()[0]


# ---------- 登记 ----------

def register(q) -> None:
    @q.query("application_list", Within(APP))
    def application_list(ctx, student=None, status=None):
        return {"applications": [card(ctx, a) for a in list_applications(ctx.conn, ctx.within(APP, "a"), student, status)]}

    @q.query("application_detail", Of(APP))
    def detail(ctx, id):
        d = application_detail(ctx.conn, id)
        assert d is not None  # 入口已确认存在
        d = card(ctx, d)
        d["materials"] = [] if d["checklist_sent"] else offered_materials(ctx.conn, id)
        d["requirement_changes"] = unseen_changes(ctx.conn, id)
        d["editable"] = ctx.mine(APP, id)
        if not ctx.can("current_draft"):
            d["checklist"] = [{**i, "final_version": None, "final_version_no": None} for i in d["checklist"]]
        return d

    def card(ctx, a: dict) -> dict:
        """一份申请在列表、详情、工作台和对话中都有的内容：业务事实、当前稿件、下一步、离目标批次截止还有几天。"""
        a = {**titled(ctx, a), **facts(ctx, a["id"]), "draft": ctx.query("current_draft", application=a["id"]) if ctx.can("current_draft") else None}
        a["next"] = step_of(ctx, a) if ctx.can("current_draft") else None  # 下一步取决于稿件，看不到稿件就不给
        today, closes = today_of(ctx.p, (APP, a["id"]), ctx.conn), (a["target_round"] or {}).get("closes_on")
        a["days_left"] = (date.fromisoformat(closes) - today).days if today and closes else None
        suits = suits_student(ctx.p, ctx.conn, a["student_id"])
        a["next_round"] = next_round(ctx.conn, a["id"], today, suits) if a["round_window"] == "已截止" else None
        for r in [x for x in (a["target_round"], *a.get("rounds", [])) if x]:
            r["suits"] = suits(r["id"])
        return a

    def step_of(ctx, a: dict) -> dict | None:
        """已递交、已放弃的没有下一步。"""
        if not not_submitted(ctx, a):
            return None
        usable = ctx.fact(LIMIT_USABLE, ("项目要求", applies_to(ctx.conn, a["id"])[0])) == "可用"
        return next_step(a, a["draft"], usable, checklist_sent(ctx.conn, a["id"]), len(awaiting_client(ctx.conn, a["id"])[1]))

    @q.query("application_card", Of(APP))
    def one(ctx, id):
        """一个申请的状态、材料和下一步，供其他查询和对话使用。"""
        return card(ctx, {**one_application(ctx.conn, id), "target_round": target_round(ctx.conn, id)})

    @q.query("applicant_type_impact", Of(STUDENT))
    def applicant_type_impact(ctx, id, applicant_type):
        """学生身份改为另一种时受影响的申请（模块设计第 3 节）：只读，不改申请。"""
        suits, out = suits_student(ctx.p, ctx.conn, id, applicant_type), []
        for a in list_applications(ctx.conn, ctx.within(APP, "a"), id):
            if not not_submitted(ctx, a):
                continue
            rid, target = applies_to(ctx.conn, a["id"])[0], a["target_round"]
            today = today_of(ctx.p, (APP, a["id"]), ctx.conn)
            best = default_round(ctx.conn, rid, today, suits) if today else None
            out.append({**{k: titled(ctx, a)[k] for k in ("id", "title", "link")}, "target_round": target,
                        "target_suits": suits(target["id"]) if target else None,
                        "suggested_round": round_of(ctx.conn, best) if best and str(best) != (target or {}).get("id") else None,
                        "rounds_distinguished": rounds_distinguished(ctx.conn, rid)})
        return {"applications": out}

    @q.query("unsubmitted_applications", Within(APP))
    def unsubmitted_applications(ctx):
        """还没递交的申请，供各模块的工作台事项。"""
        return [titled(ctx, a) for a in list_applications(ctx.conn, ctx.within(APP, "a")) if not_submitted(ctx, a)]

    @q.query("active_applications", Within(APP, own=True))
    def active_applications(ctx):
        """工作台“进行中的申请”：还没递交的，目标批次先截止的在前，没有截止日期的在后。"""
        out = [card(ctx, a) for a in unsubmitted_applications(ctx)]
        return {"applications": sorted(out, key=lambda a: ((a["target_round"] or {}).get("closes_on") or "9999", a["title"]))}

    @q.query("application_items", Within(APP), workbench="application")
    def items(ctx):
        """工作台：申请材料清单已发出、还有项没得到客户确认的；适用的要求有还没知悉的变化的。"""
        out = []
        for a in unsubmitted_applications(ctx):
            at, waiting = awaiting_client(ctx.conn, a["id"])
            if waiting:
                out.append({"source": "application", "category": "checklist_unconfirmed", "name": "清单待确认", "about": [APP, a["id"]],
                            "note": f"还有 {len(waiting)} 项没确认：{'、'.join(waiting)}", "kind": CONFIRM, "record": a["id"], "at": at,
                            "title": a["title"], "link": a["link"], "data": {"waiting": waiting}})
            if ctx.can("requirement_item_names") and (changes := unseen_changes(ctx.conn, a["id"])):
                said = ctx.query("requirement_item_names", items=[x["item"] for x in changes])
                out.append({"source": "application", "category": "requirement_changed", "name": "要求有变化", "about": [APP, a["id"]],
                            "note": "；".join(f"{said[x['item']]}：{x['old_value'] or '无'} → {x['new_value'] or '无'}" for x in changes),
                            "kind": CHANGE, "record": a["id"], "at": changes[0]["synced_at"], "title": a["title"],
                            "link": f"/programs/{a['program_id']}", "data": {"changes": changes}})
        return out
