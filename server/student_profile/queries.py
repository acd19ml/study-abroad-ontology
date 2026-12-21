"""学生与背景事实的查询（模块设计 student_profile.md 第 3 节）。只读，不经业务活动入口。"""
from uuid import UUID

FACT_COLS = ("id", "fact_no", "category", "score_type", "content", "score_item", "score", "test_date", "report_issue_date",
             "report_number", "test_module", "source", "provenance", "row_version")


def _json(v):
    if isinstance(v, UUID):
        return str(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "is_integer"):  # numeric：整数分值不带小数
        return int(v) if v == int(v) else float(v)
    return v


def _rows(conn, sql, args, cols):
    return [{k: _json(v) for k, v in zip(cols, r)} for r in conn.execute(sql, args)]


def student_list(conn) -> dict:
    cols = ("id", "name", "created_on", "study_status", "responsible_consultant", "applications")
    return {"students": _rows(conn, """
        SELECT s.id, s.name, s.created_on, s.study_status, u.login,
               (SELECT count(*) FROM application a WHERE a.student_id = s.id)
        FROM student s JOIN app_user u ON u.id = s.responsible_consultant_id ORDER BY s.created_at DESC""", (), cols)}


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
