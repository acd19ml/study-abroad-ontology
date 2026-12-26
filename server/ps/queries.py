"""PS 稿件的查询（模块设计 ps.md 第 3 节）。只读；读取其他模块的表都写在本文件，并用 reads 登记。"""
from __future__ import annotations

import difflib
import re

from server.registration import Of, Within, reads
from server.scope import NotVisible

APP, VERSION = "申请", "PS 版本"

NAMES = {"final_voided": "定稿作废", "check_failed": "检查不合格", "awaiting_final": "待学生确认"}  # 工作台事项的类别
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


@reads("stored_file")
def version(conn, vid) -> dict | None:
    rows = _dicts(conn.execute(
        f"SELECT {', '.join(VERSION_COLS)}, body, ps_document_id FROM ps_version WHERE id = %s", (vid,)))
    if not rows:
        return None
    v = rows[0]
    v["answers"] = _dicts(conn.execute(
        "SELECT seq, answer_text, word_count FROM ps_answer WHERE ps_version_id = %s ORDER BY seq", (vid,)))
    v["application_id"] = str(conn.execute("SELECT application_id FROM ps_document WHERE id = %s", (v["ps_document_id"],)).fetchone()[0])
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


@reads("event")
def current_draft(conn, application_id, voided: tuple[str, str]) -> dict | None:
    """申请的当前稿件，供工作台。voided：(事件 ID, 原因)，据此看出最终确认是不是因重新检查而作废。"""
    rows = _dicts(conn.execute("""
        SELECT v.id, v.version_no, v.origin, v.status, v.word_count, v.char_count, v.student_reviewed_on IS NOT NULL AS reviewed,
               v.created_at, f.basis, (SELECT max(e.occurred_at) FROM event e WHERE e.object_pk = v.id::text
                                       AND e.event_id = %s AND e.payload->>'原因' = %s) AS voided_at
        FROM ps_version v JOIN ps_document d ON d.id = v.ps_document_id LEFT JOIN fact_ps_over_limit f ON f.ps_version_id = v.id
        WHERE d.application_id = %s ORDER BY v.version_no DESC LIMIT 1""", (*voided, application_id)))
    return rows[0] if rows else None


@reads("application", "program_requirement")
def answer_format(conn, application_id) -> tuple:
    """适用的要求规定的作答方式、写作要点。"""
    return conn.execute(
        "SELECT r.ps_answer_mode, r.ps_points FROM application a JOIN program_requirement r ON r.id = a.program_requirement_id"
        " WHERE a.id = %s", (application_id,)).fetchone()


@reads("application")
def lock_application(conn, application_id) -> None:
    conn.execute("SELECT 1 FROM application WHERE id = %s FOR UPDATE", (application_id,))


# ---------- 登记 ----------

def register(q, over_limit: str, voided: tuple[str, str]) -> None:
    names = q.p.fact_by_id(over_limit).values  # 取值编号 -> 名称

    @q.query("ps_of_application", Of(APP))
    def of_application(ctx, id):
        return {**ps_of(ctx.conn, id), "editable": ctx.mine(APP, id), "next": ctx.query("application_card", id=id)["next"] if ctx.can("application_card") else None}

    @q.query("current_draft", Of(APP, "application"))
    def draft(ctx, application):
        """申请当前使用的稿件及其状态。"""
        return current_draft(ctx.conn, application, voided)

    @q.query("ps_version_detail", Of(VERSION))
    def detail(ctx, id):
        v = version(ctx.conn, id)
        assert v is not None  # 入口已确认存在
        if v["over_limit"]:
            v["over_limit"]["value"] = names.get(v["over_limit"]["value"], v["over_limit"]["value"])
        return v

    @q.query("ps_version_diff", Of(VERSION))
    def compare(ctx, id, against=None):
        """与另一版本的差异，按词比较；默认与上一版比。"""
        v = version(ctx.conn, id)
        assert v is not None  # 入口已确认存在
        other = against or previous_version(ctx.conn, id)
        if other is None:
            return {"against": None, "changes": []}
        o = version(ctx.conn, other)
        if o is None or o["ps_document_id"] != v["ps_document_id"]:
            raise NotVisible()
        return {"against": str(other), "changes": diff(o["body"], v["body"])}

    @q.query("ps_items", Within(APP), workbench="ps")
    def items(ctx):
        """工作台：还没递交的申请中，当前稿件检查不合格（其中最终确认因此作废的另列）、合格而等学生定稿的。"""
        out = []
        for a in ctx.query("unsubmitted_applications"):
            v = draft(ctx, a["id"])
            if v is None or v["status"] not in ("check_failed", "check_passed"):
                continue
            category = "awaiting_final" if v["status"] == "check_passed" else "final_voided" if v["voided_at"] else "check_failed"
            what = f"第 {v['version_no']} 稿" + {"awaiting_final": "检查合格，" + ("学生已核对，等学生说定稿" if v["reviewed"] else "等学生核对"),
                                             "final_voided": f"重新检查超出上限，最终确认作废：{v['word_count']} 词",
                                             "check_failed": f"超出上限：{v['word_count']} 词"}[category]
            out.append({"source": "ps", "category": category, "name": NAMES[category], "about": [VERSION, str(v["id"])], "note": what, "kind": ctx.p.object(VERSION).id, "record": str(v["id"]),
                        "at": (v["voided_at"] if category == "final_voided" else v["created_at"]).isoformat(),
                        "title": a["title"], "link": f"{a['link']}/ps",
                        "data": {k: v[k] for k in ("version_no", "origin", "word_count", "char_count", "reviewed", "basis")}})
        return out
