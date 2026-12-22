"""申请的查询（模块设计 application.md 第 3 节）。只读，不经业务活动入口；“待递交”“目标批次窗口”等现算的口径由调用方经 rules 取。"""
from uuid import UUID

from server.student_profile.queries import _json, _rows

APP_COLS = ("id", "student_id", "student_name", "program_id", "program_name", "school_name", "season", "selected_stream",
            "status", "other_materials_final", "row_version")
APP_SQL = """
    SELECT a.id, a.student_id, st.name, a.program_id, p.program_name, s.school_name, a.season, a.selected_stream,
           a.status, a.other_materials_final, a.row_version
    FROM application a JOIN student st ON st.id = a.student_id JOIN program p ON p.id = a.program_id
    JOIN school s ON s.id = p.school_id"""


def application_list(conn, student: UUID | None = None, status: str | None = None, aid=None) -> list[dict]:
    where, args = [], []
    if student:
        where.append("a.student_id = %s")
        args.append(student)
    if status:
        where.append("a.status = %s")
        args.append(status)
    if aid:
        where.append("a.id = %s")
        args.append(aid)
    sql = APP_SQL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY a.created_at DESC"
    out = _rows(conn, sql, args, APP_COLS)
    for a in out:
        a["target_round"] = target_round(conn, a["id"])
    return out


def target_round(conn, aid) -> dict | None:
    r = _rows(conn, "SELECT r.id, r.round_name, r.opens_on, r.closes_on, r.rolling FROM application a"
                    " JOIN application_round r ON r.id = a.target_round_id WHERE a.id = %s", (aid,),
              ("id", "round_name", "opens_on", "closes_on", "rolling"))
    return r[0] if r else None


def application_detail(conn, aid) -> dict | None:
    head = _rows(conn, APP_SQL + " WHERE a.id = %s", (aid,), APP_COLS)
    if not head:
        return None
    out = head[0]
    out["target_round"] = target_round(conn, aid)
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


def active(conn, not_submitted, aid=None) -> list[dict]:
    """还没递交的申请（口径由调用方经 rules 给出：not_submitted(申请 ID)），供工作台：申请列表的各项，加 title、link、
    适用的要求 requirement_id。aid：只看这一个。"""
    out = []
    for a in application_list(conn, aid=aid):
        if not_submitted(a["id"]):
            rid = conn.execute("SELECT program_requirement_id FROM application WHERE id = %s", (a["id"],)).fetchone()[0]
            out.append({**a, "requirement_id": str(rid), "title": f"{a['student_name']} · {a['school_name']} {a['program_name']}",
                        "link": f"/applications/{a['id']}"})
    return out


def unseen_changes(conn, aid) -> list[dict]:
    """建立申请之后、上次“已知悉”之后，该申请适用的要求的变化，新的在前（Q-260）。"""
    return _rows(conn, "SELECT x.item, x.old_value, x.new_value, x.synced_at FROM requirement_change x"
                       " JOIN application a ON a.program_requirement_id = x.program_requirement_id"
                       " WHERE a.id = %s AND x.synced_at > coalesce(a.changes_seen_until, a.created_at)"
                       " ORDER BY x.synced_at DESC, x.item", (aid,), ("item", "old_value", "new_value", "synced_at"))


def next_round(conn, aid, today) -> dict | None:
    """还没截止的最早一批，目标批次截止时提示改选用。"""
    r = _rows(conn, "SELECT r.id, r.round_name, r.closes_on FROM application a JOIN application_round r"
                    " ON r.program_requirement_id = a.program_requirement_id WHERE a.id = %s AND r.closes_on >= %s"
                    " ORDER BY r.closes_on, r.round_name LIMIT 1", (aid, today), ("id", "round_name", "closes_on"))
    return r[0] if r else None


def next_step(a: dict, draft: dict | None, limit_usable: bool, sent: bool, waiting: int) -> dict:
    """接下来做什么（只是建议，不拦任何操作；画板“进行中的申请”）。步骤的说法由页面写。"""
    status = draft and draft["status"]
    if status in (None, "pending_check"):
        return {"step": "fix_limit" if not limit_usable else "upload_first" if draft is None else "wait_check"}
    if status == "check_failed":
        return {"step": "upload_shorter"}
    if status == "check_passed":
        return {"step": "record_final" if draft and draft["reviewed"] else "record_review"}
    if a["other_materials_final"] != "yes":
        return {"step": "mark_other_materials"}
    if not sent:
        return {"step": "send_checklist"}
    return {"step": "record_confirmations", "count": waiting} if waiting else {"step": "record_submitted"}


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


def offered_materials(conn, aid) -> list[dict]:
    """发出清单前供顾问勾选的材料（PS 由稿件生成，不在内）：项目自己写的在前，全校统一的在后。"""
    rows = conn.execute("""
        SELECT m.material, m.necessity, m.note, coalesce(o.source_scope, l.source_scope) IS NOT DISTINCT FROM 'school' AS school_wide
        FROM requirement_material m JOIN application a ON a.program_requirement_id = m.program_requirement_id
        LEFT JOIN requirement_item_source o ON o.program_requirement_id = m.program_requirement_id AND o.item = 'materials:' || m.material
        LEFT JOIN requirement_item_source l ON l.program_requirement_id = m.program_requirement_id AND l.item = 'materials'
        WHERE a.id = %s AND m.category <> 'ps' ORDER BY school_wide, m.material""", (aid,)).fetchall()
    return [dict(zip(("material", "necessity", "note", "school_wide"), r)) for r in rows]


def has_materials(conn, aid) -> bool:
    return conn.execute("SELECT 1 FROM requirement_material m JOIN application a ON a.program_requirement_id = m.program_requirement_id"
                        " WHERE a.id = %s", (aid,)).fetchone() is not None


__all__ = ["application_list", "application_detail", "has_materials", "offered_materials", "_json"]
