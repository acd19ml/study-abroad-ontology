"""PS 稿件的查询（模块设计 ps.md 第 3 节）。只读。"""
from __future__ import annotations

import difflib
import re

VERSION_COLS = ("id", "version_no", "origin", "language", "status", "word_count", "char_count", "student_reviewed_on",
                "created_at")


def _dicts(cur):
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def ps_of(conn, application_id) -> dict:
    doc = conn.execute("SELECT id FROM ps_document WHERE application_id = %s", (application_id,)).fetchone()
    if doc is None:
        return {"document": None, "versions": []}
    versions = _dicts(conn.execute(
        f"SELECT {', '.join(VERSION_COLS)} FROM ps_version WHERE ps_document_id = %s ORDER BY version_no DESC", (doc[0],)))
    for n, v in enumerate(versions):
        v["is_current"] = n == 0
    return {"document": str(doc[0]), "versions": versions}


def version(conn, vid) -> dict | None:
    rows = _dicts(conn.execute(
        f"SELECT {', '.join(VERSION_COLS)}, body, ps_document_id FROM ps_version WHERE id = %s", (vid,)))
    if not rows:
        return None
    v = rows[0]
    v["answers"] = _dicts(conn.execute(
        "SELECT seq, answer_text, word_count FROM ps_answer WHERE ps_version_id = %s ORDER BY seq", (vid,)))
    src = conn.execute("SELECT s.id, s.file_name FROM ps_version v JOIN stored_file s ON s.id = v.source_file_id WHERE v.id = %s", (vid,)).fetchone()
    v["file"] = None if src is None else {"id": str(src[0]), "name": src[1]}
    f = conn.execute("SELECT value, basis, computed_at FROM fact_ps_over_limit WHERE ps_version_id = %s", (vid,)).fetchone()
    v["over_limit"] = None if f is None else {"value": f[0], "basis": f[1], "computed_at": f[2]}
    return v


def previous_version(conn, vid):
    r = conn.execute(
        "SELECT p.id FROM ps_version v JOIN ps_version p ON p.ps_document_id = v.ps_document_id AND p.version_no < v.version_no"
        " WHERE v.id = %s ORDER BY p.version_no DESC LIMIT 1", (vid,)).fetchone()
    return None if r is None else r[0]


def _words(text: str) -> list[str]:
    """按空白切成词，段落之间的换行自成一个（连着的空行算一个），比较后还能看出分段。"""
    return ["\n" if "\n" in t and not t.strip() else t for t in re.findall(r"\S+|[^\S\n]*\n\s*", text.strip())]


def _text(words: list[str]) -> str:
    return re.sub(r" ?\n ?", "\n", " ".join(words))


def diff(old: str, new: str) -> list[dict]:
    """按词比较（difflib）：[{op: equal/delete/insert, text}]，替换拆成删除加插入。"""
    a, b = _words(old), _words(new)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op in ("equal", "delete", "replace") and i2 > i1:
            out.append({"op": "equal" if op == "equal" else "delete", "text": _text(a[i1:i2])})
        if op in ("insert", "replace") and j2 > j1:
            out.append({"op": "insert", "text": _text(b[j1:j2])})
    return out


def current_draft(conn, application_id, voided: tuple[str, str]) -> dict | None:
    """申请的当前稿件，供工作台。voided：(事件 ID, 原因)，据此看出最终确认是不是因重新检查而作废。"""
    rows = _dicts(conn.execute("""
        SELECT v.id, v.version_no, v.origin, v.status, v.word_count, v.char_count, v.student_reviewed_on IS NOT NULL AS reviewed,
               v.created_at, f.basis, (SELECT max(e.occurred_at) FROM event e WHERE e.object_pk = v.id::text
                                       AND e.event_id = %s AND e.payload->>'原因' = %s) AS voided_at
        FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id LEFT JOIN fact_ps_over_limit f ON f.ps_version_id = v.id
        WHERE d.application_id = %s ORDER BY v.version_no DESC LIMIT 1""", (*voided, application_id)))
    return rows[0] if rows else None
