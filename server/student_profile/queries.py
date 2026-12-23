"""学生与背景事实的查询（模块设计 student_profile.md 第 3 节）。只读；读取其他模块的表都写在本文件，并用 reads 登记。"""
from server import control
from server.db.rows import rows as _rows
from server.registration import By, Of, Within, reads

STUDENT = "学生"

FACT_COLS = ("id", "fact_no", "category", "score_type", "content", "score_item", "score", "test_date", "report_issue_date",
             "report_number", "test_module", "source", "provenance", "row_version")


@reads("application", "app_user")
def student_list(conn, within: tuple[str, list]) -> dict:
    """within：范围条件（学生的别名为 s）。"""
    cols = ("id", "name", "created_on", "study_status", "responsible_consultant", "applications")
    return {"students": _rows(conn, f"""
        SELECT s.id, s.name, s.created_on, s.study_status, u.login,
               (SELECT count(*) FROM application a WHERE a.student_id = s.id)
        FROM student s JOIN app_user u ON u.id = s.responsible_consultant_id WHERE {within[0]} ORDER BY s.created_at DESC""", within[1], cols)}


@reads("app_user")
def student_detail(conn, sid, categories: list[str]) -> dict | None:
    """背景事实按类别分组（类别顺序取模型的取值顺序），含更正记录；背景原文列表（新的在前）。
    申请列表经 application 模块的查询，工单 08 接入。"""
    head = _rows(conn, "SELECT s.id, s.name, s.created_on, s.study_status, u.login, s.row_version FROM student s"
                       " JOIN app_user u ON u.id = s.responsible_consultant_id WHERE s.id = %s", (sid,),
                 ("id", "name", "created_on", "study_status", "responsible_consultant", "row_version"))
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
        return student_list(ctx.conn, ctx.within(STUDENT, "s"))

    @q.query("student_detail", Of(STUDENT))
    def detail(ctx, id):
        d = student_detail(ctx.conn, id, categories)
        assert d is not None  # 入口已确认存在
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
        names = {str(i): n for i, n in ctx.conn.execute(f"SELECT s.id, s.name FROM student s WHERE {cond}", args)}
        out = []
        for x in control.pending(ctx.conn, extract):
            if x["object_pk"] in names:
                left = sum(i["status"] == "pending" for i in control.get(ctx.p, ctx.conn, x["id"])["content"]["items"])
                out.append({"source": "student_profile", "category": "facts_draft", "name": "草稿待确认", "about": [STUDENT, x["object_pk"]],
                            "note": f"提取出的背景事实还有 {left} 条没处理", "kind": extract, "record": x["id"], "at": x["created_at"],
                            "title": names[x["object_pk"]], "link": f"/students/{x['object_pk']}/background", "data": {"count": left}})
        return out
