"""学生与背景事实的查询（模块设计 student_profile.md 第 3 节）。只读；读取其他模块的表都写在本文件，并用 reads 登记。"""
from server import auth, control
from server.calendar_day import local_day
from server.db.rows import rows as _rows
from server.registration import By, Of, Within, reads
from server.scope import ONLY, WITH

STUDENT = "学生"
SOMEONE = "学生"  # 分不清是哪一位时的代号

FACT_COLS = ("id", "fact_no", "category", "score_type", "content", "score_item", "score", "test_date", "report_issue_date",
             "report_number", "test_module", "source", "provenance", "row_version")


@reads("app_user")
def shown_name(conn, s: dict, everyone: bool = False) -> str:
    """页面和问 AI 中显示的学生名称（Q-294）：有区分说明的加上；没有而同一顾问名下有同名学生的，加建档日期。
    everyone：看的人能查看全部学生，别的顾问名下有同名的，再加负责顾问（Q-300）。"""
    name = _own_name(conn, s)
    other = conn.execute("SELECT u.login FROM student a JOIN app_user u ON u.id = a.responsible_consultant_id WHERE a.id = %s AND EXISTS"
                         " (SELECT 1 FROM student b WHERE b.name = a.name AND b.responsible_consultant_id <> a.responsible_consultant_id)",
                         (s["id"],)).fetchone() if everyone else None
    return f"{name} · {other[0]} 负责" if other else name


def _own_name(conn, s: dict) -> str:
    if s["distinction"]:
        return f"{s['name']}（{s['distinction']}）"
    twin = conn.execute("SELECT EXISTS (SELECT 1 FROM student a JOIN student b ON b.name = a.name AND b.id <> a.id"
                        " AND b.responsible_consultant_id = a.responsible_consultant_id WHERE a.id = %s)", (s["id"],)).fetchone()[0]
    return f"{s['name']}（{s['created_on']} 建档）" if twin else s["name"]


@reads("run")
def codes(conn) -> dict[str | tuple[str, str], str]:
    """代替学生姓名的代号（NFR-07、NFR-13）。建档没有成功的、已经删除的，姓名只在运行记录的输入里，也要隐去；同名的共用一个代号。
    英文姓名按（姓，名）登记，改掉的旧写法在运行记录中还有，也登记；不同名的人英文姓名相同时分不清是谁，用“学生”（模块设计 2.3）。"""
    names = dict(conn.execute("""
        SELECT DISTINCT ON (name) name, '学生-' || left(id::text, 6) FROM (
            SELECT name, id, 0 AS n, created_at AS at FROM student
            UNION ALL SELECT request->'inputs'->>'姓名', (request->'target'->>1)::uuid, 1, started_at FROM run WHERE activity_id = 'act.apply.delete_student' AND outcome = 'ok'
            UNION ALL SELECT request->'inputs'->>'姓名', id, 2, started_at FROM run WHERE activity_id = 'act.apply.create_student') x
        WHERE trim(name) <> '' ORDER BY name, n, at""").fetchall())
    english = conn.execute("""
        SELECT DISTINCT surname, given, name FROM (
            SELECT surname_en AS surname, given_name_en AS given, name FROM student
            UNION ALL SELECT r.request->'inputs'->>'英文姓', r.request->'inputs'->>'英文名', coalesce(s.name, r.request->'inputs'->>'姓名', d.request->'inputs'->>'姓名')
            FROM run r LEFT JOIN student s ON s.id::text = r.request->'target'->>1
            LEFT JOIN run d ON d.activity_id = 'act.apply.delete_student' AND d.outcome = 'ok' AND d.request->'target'->>1 = r.request->'target'->>1
            WHERE r.activity_id IN ('act.apply.create_student', 'act.apply.correct_student', 'act.apply.delete_student')) x
        WHERE trim(surname) <> '' AND trim(given) <> '' AND name IS NOT NULL""").fetchall()
    out: dict[str | tuple[str, str], str] = dict(names)
    for surname, given, name in english:
        code = names[name]
        out[surname, given] = code if out.get((surname, given), code) == code else SOMEONE
    return out


def names_of_codes(conn, scope) -> dict[str, str]:
    """代号 -> 姓名：只有范围内的学生。"""
    cond, args = scope.where(STUDENT, "s")
    mine = {n for (n,) in conn.execute(f"SELECT DISTINCT s.name FROM student s WHERE {cond}", args)}
    return {code: name for name, code in codes(conn).items() if name in mine and isinstance(name, str)}


def same_name(conn, consultant, name: str) -> int:
    return conn.execute("SELECT count(*) FROM student WHERE responsible_consultant_id = %s AND name = %s", (consultant, name)).fetchone()[0]


def names_of(conn, sid) -> dict:
    """删除时留在运行记录输入中的姓名，供以后继续隐去。"""
    r = conn.execute("SELECT name, surname_en, given_name_en FROM student WHERE id = %s", (sid,)).fetchone()
    return dict(zip(("姓名", "英文姓", "英文名"), r)) if r else {}


def in_service_since(conn, day) -> list:
    """在 day 当天或以前建档、还没归档的。"""
    return [r[0] for r in conn.execute("SELECT id FROM student WHERE status = 'in_service' AND created_on <= %s ORDER BY id", (day,))]


@reads("run")
def last_change(conn, scope, sid) -> str:
    """最后一次业务变化的日期（模块设计 2.6）：建档，以及由人发起、执行成功、作用或写入的对象归他所有的运行。"""
    ids = [str(pk) for pks in scope.under(conn, sid).values() for pk in pks]
    at = conn.execute("""
        SELECT max(started_at) FROM run r WHERE kind = 'activity' AND outcome = 'ok' AND (actor_id IS NOT NULL OR initiated_by IS NOT NULL)
          AND (request->'target'->>1 = ANY(%(ids)s)
               OR EXISTS (SELECT 1 FROM jsonb_each(coalesce(detail->'written', '{}')) w, jsonb_array_elements_text(w.value) k WHERE k = ANY(%(ids)s)))""",
                      {"ids": ids}).fetchone()[0]
    created = conn.execute("SELECT created_on FROM student WHERE id = %s", (sid,)).fetchone()[0]
    return max(created, local_day(at) if at else created).isoformat()


@reads("application", "app_user")
def student_list(conn, within: tuple[str, list], archived: bool = False) -> dict:
    """within：范围条件（学生的别名为 s）。archived：按归档时间排，新的在前。"""
    cols = ("id", "name", "distinction", "created_on", "study_status", "applicant_type", "status", "archived_at", "archive_mode", "responsible_consultant", "applications")
    return {"students": _rows(conn, f"""
        SELECT s.id, s.name, s.distinction, s.created_on, s.study_status, s.applicant_type, s.status, s.archived_at, s.archive_mode, u.login,
               (SELECT count(*) FROM application a WHERE a.student_id = s.id)
        FROM student s JOIN app_user u ON u.id = s.responsible_consultant_id WHERE {within[0]}
        ORDER BY {'s.archived_at' if archived else 's.created_at'} DESC""", within[1], cols)}


@reads("application", "ps_version", "ps_document")
def deletion_impact(conn, sid) -> dict:
    """删除学生会删掉多少（模块设计第 3 节）。"""
    n = conn.execute("""
        WITH apps AS (SELECT id FROM application WHERE student_id = %(s)s),
             versions AS (SELECT v.source_file_id FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id WHERE d.application_id IN (SELECT id FROM apps))
        SELECT (SELECT count(*) FROM background_fact WHERE student_id = %(s)s), (SELECT count(*) FROM background_source_text WHERE student_id = %(s)s),
               (SELECT count(*) FROM apps), (SELECT count(*) FROM versions),
               (SELECT count(*) FROM (SELECT file_id FROM background_source_text WHERE student_id = %(s)s AND file_id IS NOT NULL
                                      UNION SELECT source_file_id FROM versions WHERE source_file_id IS NOT NULL) f)""", {"s": sid}).fetchone()
    return dict(zip(("facts", "source_texts", "applications", "ps_versions", "files"), n))


@reads("app_user")
def student_detail(conn, sid, categories: list[str]) -> dict | None:
    """背景事实按类别分组（类别顺序取模型的取值顺序），含更正记录；背景原文列表（新的在前）。
    申请列表经 application 模块的查询，工单 08 接入。"""
    head = _rows(conn, "SELECT s.id, s.name, s.distinction, s.created_on, s.study_status, s.applicant_type, s.surname_en, s.given_name_en, s.status, s.archived_at, s.archive_mode, u.login, s.row_version FROM student s"
                       " JOIN app_user u ON u.id = s.responsible_consultant_id WHERE s.id = %s", (sid,),
                 ("id", "name", "distinction", "created_on", "study_status", "applicant_type", "surname_en", "given_name_en", "status", "archived_at", "archive_mode", "responsible_consultant", "row_version"))
    if not head:
        return None
    out = head[0]
    facts = _rows(conn, f"SELECT {', '.join(FACT_COLS)} FROM background_fact WHERE student_id = %s"
                        " ORDER BY length(fact_no), fact_no", (sid,), FACT_COLS)
    for f in facts:
        f["corrections"] = _rows(conn, "SELECT corrected_at, old_content, new_content FROM background_fact_correction"
                                       " WHERE background_fact_id = %s ORDER BY corrected_at", (f["id"],),
                                 ("corrected_at", "old_content", "new_content"))
        f["source_texts"] = [str(r[0]) for r in conn.execute(  # 事实依据的原文（Q-239）
            "SELECT l.background_source_text_id FROM background_fact__background_source_text l"
            " JOIN background_source_text t ON t.id = l.background_source_text_id"
            " WHERE l.background_fact_id = %s ORDER BY t.pasted_at", (f["id"],))]
    out["facts"] = [{"category": c, "facts": [f for f in facts if f["category"] == c]} for c in categories
                    if any(f["category"] == c for f in facts)]
    out["source_texts"] = _rows(conn, "SELECT id, pasted_at, text, source, file_id FROM background_source_text"
                                      " WHERE student_id = %s ORDER BY pasted_at DESC", (sid,),
                                ("id", "pasted_at", "text", "source", "file"))
    return out


@reads("stored_file")
def parsed_text(conn, file_id) -> str | None:
    """上传的文件解析出的文字；还没解析出来的为空。"""
    r = conn.execute("SELECT parsed_text FROM stored_file WHERE id = %s AND parse_status = 'parsed'", (file_id,)).fetchone()
    return r and r[0]


@reads("task")
def parse_task(conn, file_id) -> str | None:
    r = conn.execute("SELECT id FROM task WHERE kind = 'file_parse' AND object_pk = %s", (str(file_id),)).fetchone()
    return r and str(r[0])


def register(q, extract: str, categories: list[str]) -> None:
    @q.query("student_list", Within(STUDENT))
    def students(ctx, status=None):
        """缺省为服务中的；status 为 archived 时只取已归档的，须有查看它们的权限。"""
        if archived := status == "archived":
            if not ctx.entry.grants.sees_closed(ctx.subject.roles):
                raise auth.Forbidden(next(iter(ctx.entry.grants.closed), None))
            ctx.applied, within = True, ctx.entry.scope(ctx.subject, closed=ONLY).where(STUDENT, "s")
        else:
            within = ctx.within(STUDENT, "s")
        out = student_list(ctx.conn, within, archived)
        mine, args = ctx.entry.scope(ctx.subject, own=True).where(STUDENT, "s")
        ids = {str(i) for (i,) in ctx.conn.execute(f"SELECT s.id FROM student s WHERE {mine}", args)}
        counted = ctx.can("application_list")
        return {"students": [{**s, "shown_name": ctx.at.name(STUDENT, s), "applications": s["applications"] if counted else None, "editable": str(s["id"]) in ids} for s in out["students"]]}

    @q.query("student_detail", Of(STUDENT))
    def detail(ctx, id):
        d = student_detail(ctx.conn, id, categories)
        assert d is not None  # 入口已确认存在
        d["shown_name"], d["editable"] = ctx.at.name(STUDENT, d), ctx.mine(STUDENT, id)
        d["drafts"] = [x for x in control.pending(ctx.conn, extract) if x["object_pk"] == str(id)]
        return d

    @q.query("same_name_students", Within(STUDENT, own=True))
    def namesakes(ctx, name):
        """自己名下的同名学生，包括已归档的：姓名加区分说明必须唯一，建立前要知道。"""
        own, args = ctx.entry.scope(ctx.subject, own=True, closed=WITH).where(STUDENT, "s")
        ctx.applied = True
        rows = _rows(ctx.conn, f"SELECT s.id, s.name, s.distinction, s.created_on, s.status FROM student s WHERE s.name = %s AND {own} ORDER BY s.created_at DESC",
                     [name.strip(), *args], ("id", "name", "distinction", "created_on", "status"))
        return {"students": [{"id": r["id"], "shown_name": ctx.at.name(STUDENT, r), "created_on": r["created_on"], "archived": r["status"] == "archived"} for r in rows]}

    @q.query("archive_impact", Of(STUDENT))
    def archive_impact(ctx, id):
        """归档前列出：准备中（含待递交）的申请。只供确认时看，归档不改申请。"""
        found = ctx.query("application_list", student=id, status="preparing")["applications"] if ctx.can("application_list") else []
        return {"applications": [{k: a[k] for k in ("id", "title", "link", "target_round")} for a in found]}

    @q.query("deletion_impact", Of(STUDENT))
    def impact(ctx, id):
        return deletion_impact(ctx.conn, id)

    def draft_visible(ctx, id):
        try:
            return ctx.visible(*control.record_of(ctx.conn, id))
        except control.NotFound:
            return False

    @q.query("fact_extraction", By(draft_visible))
    def extraction(ctx, id):
        return control.get(ctx.p, ctx.conn, id)

    @q.query("fact_draft_items", Within(STUDENT), workbench="student_profile")
    def items(ctx):
        """工作台：提取出来还没处理完的背景事实草稿（草稿不过期，一直列着）。"""
        cond, args = ctx.within(STUDENT, "s")
        ids = {str(i) for (i,) in ctx.conn.execute(f"SELECT s.id FROM student s WHERE {cond}", args)}
        out = []
        for x in control.pending(ctx.conn, extract):
            if x["object_pk"] in ids:
                left = sum(i["status"] == "pending" for i in control.get(ctx.p, ctx.conn, x["id"])["content"]["items"])
                out.append({"source": "student_profile", "category": "facts_draft", "name": "草稿待确认", "about": [STUDENT, x["object_pk"]],
                            "note": f"提取出的背景事实还有 {left} 条没处理", "kind": extract, "record": x["id"], "at": x["created_at"],
                            "title": ctx.at.ref(STUDENT, x["object_pk"])["名称"], "link": f"/students/{x['object_pk']}/background", "data": {"count": left}})
        return out
