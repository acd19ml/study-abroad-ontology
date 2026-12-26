"""学生与背景事实的查询（模块设计 student_profile.md 第 3 节）。只读；读取其他模块的表都写在本文件，并用 reads 登记。"""
from server import control
from server.db.rows import rows as _rows
from server.registration import By, Of, Within, reads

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
    """代替学生姓名的代号（NFR-07、NFR-13）。建档没有成功的，姓名只在运行记录的输入里，也要隐去；同名的共用一个代号。
    英文姓名按（姓，名）登记，改掉的旧写法在运行记录中还有，也登记；不同名的人英文姓名相同时分不清是谁，用“学生”（模块设计 2.3）。"""
    names = dict(conn.execute("""
        SELECT DISTINCT ON (name) name, '学生-' || left(id::text, 6) FROM (
            SELECT name, id, 0 AS n, created_at AS at FROM student
            UNION ALL SELECT request->'inputs'->>'姓名', id, 1, started_at FROM run WHERE activity_id = 'act.apply.create_student') x
        WHERE trim(name) <> '' ORDER BY name, n, at""").fetchall())
    english = conn.execute("""
        SELECT DISTINCT surname, given, name FROM (
            SELECT surname_en AS surname, given_name_en AS given, name FROM student
            UNION ALL SELECT r.request->'inputs'->>'英文姓', r.request->'inputs'->>'英文名', coalesce(s.name, r.request->'inputs'->>'姓名')
            FROM run r LEFT JOIN student s ON s.id::text = r.request->'target'->>1
            WHERE r.activity_id IN ('act.apply.create_student', 'act.apply.correct_student')) x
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


@reads("application", "app_user")
def student_list(conn, within: tuple[str, list]) -> dict:
    """within：范围条件（学生的别名为 s）。"""
    cols = ("id", "name", "distinction", "created_on", "study_status", "applicant_type", "responsible_consultant", "applications")
    return {"students": _rows(conn, f"""
        SELECT s.id, s.name, s.distinction, s.created_on, s.study_status, s.applicant_type, u.login,
               (SELECT count(*) FROM application a WHERE a.student_id = s.id)
        FROM student s JOIN app_user u ON u.id = s.responsible_consultant_id WHERE {within[0]} ORDER BY s.created_at DESC""", within[1], cols)}


@reads("app_user")
def student_detail(conn, sid, categories: list[str]) -> dict | None:
    """背景事实按类别分组（类别顺序取模型的取值顺序），含更正记录；背景原文列表（新的在前）。
    申请列表经 application 模块的查询，工单 08 接入。"""
    head = _rows(conn, "SELECT s.id, s.name, s.distinction, s.created_on, s.study_status, s.applicant_type, s.surname_en, s.given_name_en, u.login, s.row_version FROM student s"
                       " JOIN app_user u ON u.id = s.responsible_consultant_id WHERE s.id = %s", (sid,),
                 ("id", "name", "distinction", "created_on", "study_status", "applicant_type", "surname_en", "given_name_en", "responsible_consultant", "row_version"))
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
    def students(ctx):
        out = student_list(ctx.conn, ctx.within(STUDENT, "s"))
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
