"""归因、考题、改正（模块设计 observe.md 3.4、3.7）。每个答错的运行一条，依次确认；归入同类的跟随所归入的那一条。"""
from __future__ import annotations

from psycopg.types.json import Jsonb

OPEN, INVALID, SETTLED, FIXED = "open", "invalid", "settled", "fixed"
# 从上往下排查，停在第一个成立的一层（US-1902-AC3、AC6）。tell：给提问人看的结论
LAYERS = [
    {"key": "invalid", "name": "反馈不成立", "does": "回答其实是对的，结案", "tell": "核对后，原来的回答是对的"},
    {"key": "data", "name": "业务数据", "does": "资料没录或录错，改数据", "tell": "系统里的资料不对或没有录"},
    {"key": "model", "name": "业务语义模型", "does": "规则或口径没写、写错，改模型", "tell": "业务规则没有写全"},
    {"key": "meta", "name": "元模型", "does": "模型没有办法表达，改表达方式", "tell": "系统还表达不了这种情形"},
    {"key": "service", "name": "查询服务", "does": "工具返回不对，改工具", "tell": "查询结果不对"},
    {"key": "retrieval", "name": "AI 查找", "does": "有依据但没查到，改提示或工具说明", "tell": "AI 没有查到已有的依据"},
    {"key": "writing", "name": "AI 表述", "does": "查到了但说错，改提示", "tell": "AI 查到了，但说错了"},
    {"key": "other", "name": "其他", "does": "以上都不是，写明情况", "tell": "其他原因"}]
IMPACTS = [
    {"key": "high", "name": "高", "means": "照着做会做错、误了期限，或把错误的结论告诉别人"},
    {"key": "medium", "name": "中", "means": "要自己再查或返工，但不影响最后的结果"},
    {"key": "low", "name": "低", "means": "结论没错，只是说得不清楚或不完整"}]
BEHAVIORS = [{"key": "answer", "name": "回答"}, {"key": "decline", "name": "说明答不了"}, {"key": "choose", "name": "请提问人选择"}]
CHOICES = {"layers": LAYERS, "impacts": IMPACTS, "behaviors": BEHAVIORS}
KEYS = {k: {x["key"] for x in v} for k, v in CHOICES.items()}

STATE = (f"CASE WHEN h.fixed_at IS NOT NULL THEN '{FIXED}' WHEN h.layer = 'invalid' THEN '{INVALID}'"
         f" WHEN h.confirmed_at IS NOT NULL THEN '{SETTLED}' ELSE '{OPEN}' END")
HEAD = "run_attribution a JOIN run_attribution h ON h.run_id = coalesce(a.same_as, a.run_id)"  # h：所归入的那一条，没有归入的是它自己


class Refused(Exception):
    """不能提交：kind、说明、状态码。"""

    def __init__(self, kind: str, detail: str, status: int = 409):
        super().__init__(detail)
        self.kind, self.detail, self.status = kind, detail, status


def bad(detail: str) -> Refused:
    return Refused("input", detail, 422)


def _lock(conn, run_id: str) -> dict | None:
    cur = conn.execute("SELECT run_id::text, layer, same_as::text, confirmed_at, fixed_at, draft FROM run_attribution WHERE run_id = %s FOR UPDATE", (run_id,))
    row = cur.fetchone()
    return row and dict(zip([d.name for d in cur.description], row))


def question(run: str) -> str:
    """一次运行的问题，SQL；内容到期删除后没有。"""
    return f"CASE WHEN {run}.expired_at IS NULL THEN {run}.detail->>'question' END"


def same(conn, run_id: str) -> list[dict]:
    return [{"run_id": i, "question": q} for i, q in conn.execute(
        f"SELECT a.run_id::text, {question('r')} FROM run_attribution a JOIN run r ON r.id = a.run_id WHERE a.same_as = %s ORDER BY a.created_at", (run_id,))]


def load(conn, run_id: str) -> dict | None:
    cur = conn.execute(f"SELECT {STATE} AS state, a.draft, a.layer, a.topic, a.impact, a.note, a.same_as::text, a.change, a.missed, a.fixed_model, a.fixed_app, a.fixed_at"
                       f" FROM {HEAD} WHERE a.run_id = %s", (run_id,))
    row = cur.fetchone()
    if row is None:
        return None
    out = dict(zip([d.name for d in cur.description], row))
    if out["draft"]:
        found = dict(conn.execute(f"SELECT r.id::text, {question('r')} FROM run r WHERE r.id = ANY(%s::uuid[])", (out["draft"]["same"],)).fetchall())
        out["draft"]["same"] = [{"run_id": i, "question": found.get(i)} for i in out["draft"]["same"]]
    cur = conn.execute("SELECT question, behavior, conclusion, must, must_not, variants, basis, settled, exported_at FROM exam_case WHERE run_id = %s", (run_id,))
    exam = cur.fetchone()
    out["exam"] = exam and dict(zip([d.name for d in cur.description], exam))
    again = conn.execute("SELECT id::text, coalesce(detail->>'status', 'generating') FROM run WHERE recheck_of = %s ORDER BY started_at DESC LIMIT 1", (run_id,)).fetchone()
    out["recheck"] = again and {"run_id": again[0], "status": again[1]}
    out["same"] = same(conn, run_id)
    return out


def _editable(conn, run_id: str) -> dict | None:
    row = _lock(conn, run_id)
    if row and row["fixed_at"]:
        raise Refused("fixed", "已经标为已改正，先撤销再修改")
    return row


def attribute(conn, run_id: str, user_id: str, topics, given: dict, missed) -> bool:
    """确认停在哪一层，或归入同类。没有这个运行的归因时返回 False。missed(应该找到的)：没有找到的原因，没有这个编号时为 None。"""
    if _editable(conn, run_id) is None:
        return False
    layer, impact, note, lead, topic = (given.get(k) or None for k in ("layer", "impact", "note", "same_as", "topic"))
    note, why = (note or "").strip() or None, None
    if lead:
        to = _lock(conn, lead)
        if to is None or lead == run_id:
            raise bad("没有这一条同类")
        if to["same_as"] or same(conn, run_id):
            raise Refused("joined", "只能归入没有归入别人的一条，并且没有别的归入这一条")
        layer = impact = topic = note = None
    else:
        if layer not in KEYS["layers"]:
            raise bad("没有写明停在哪一层")
        if layer in ("invalid", "other") and not note:
            raise bad("选这一项时要写明情况")
        if layer != "invalid" and impact not in KEYS["impacts"]:
            raise bad("没有写明影响")
        if topic and topic not in topics.capabilities:
            raise bad("没有这个问题类型")
        if layer == "retrieval":
            if not given.get("want"):
                raise bad("写明应该找到哪个定义；要找的是业务数据的，也写明")
            if (why := missed(given["want"])) is None:
                raise bad("业务语义模型中没有这个定义：原因应为“业务语义模型”")
    conn.execute("UPDATE run_attribution SET layer = %s, impact = %s, note = %s, topic = %s, same_as = %s, missed = %s, confirmed_by = %s, confirmed_at = now() WHERE run_id = %s",
                 (layer, impact, note, topic, lead, why and Jsonb(why), user_id, run_id))
    return True


def _settled(row: dict | None) -> bool:
    return bool(row and row["layer"] and row["layer"] != "invalid")


def write_exam(conn, run_id: str, user_id: str, given: dict, leaks) -> bool:
    """确认标准答案。leaks(内容)：其中还有代号或登记的名称。"""
    row = _editable(conn, run_id)
    if row is None:
        return False
    if not _settled(row):
        raise Refused("not_settled", "先确认停在哪一层，再写考题")
    said = {k: (given.get(k) or "").strip() for k in ("question", "behavior", "conclusion")}
    lists = {k: [x.strip() for x in given.get(k) or [] if x.strip()] for k in ("must", "must_not", "variants")}
    if not said["question"] or not said["conclusion"] or said["behavior"] not in KEYS["behaviors"]:
        raise bad("问题、怎样回应和正确的结论都要写")
    if not lists["must"]:
        raise bad("至少写一条必须说到的")
    if leaks([said, lists]):
        raise bad("还有代号或真实名称，换成虚构的再确认")
    settled = bool(given.get("settled"))
    if (row["draft"] or {}).get("business_fact") and not settled:
        raise bad("涉及业务事实，要先由业务方裁定")
    basis = [i for (i,) in conn.execute("SELECT n->>'id' FROM run, jsonb_array_elements(detail->'graph'->'nodes') n WHERE id = %s AND (n->>'used')::boolean", (run_id,))]
    conn.execute("INSERT INTO exam_case (run_id, question, behavior, conclusion, must, must_not, variants, basis, settled, confirmed_by, confirmed_at)"
                 " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp()) ON CONFLICT (run_id) DO UPDATE SET question = excluded.question, behavior = excluded.behavior,"
                 " conclusion = excluded.conclusion, must = excluded.must, must_not = excluded.must_not, variants = excluded.variants, settled = excluded.settled,"
                 " confirmed_by = excluded.confirmed_by, confirmed_at = excluded.confirmed_at",
                 (run_id, said["question"], said["behavior"], said["conclusion"], lists["must"], lists["must_not"], lists["variants"], basis, settled, user_id))
    return True


def ready(conn, run_id: str) -> bool:
    """能再问一次、能标为已改正：已归因，考题已确认，还没有改正。没有这条归因时返回 False。"""
    row = _editable(conn, run_id)
    if row is None:
        return False
    if not _settled(row) or conn.execute("SELECT 1 FROM exam_case WHERE run_id = %s", (run_id,)).fetchone() is None:
        raise Refused("no_exam", "先确认考题")
    return True


def fix(conn, run_id: str, fixed: bool, change: str | None, now_version: tuple[str, str]) -> bool:
    """标为已改正，版本取自再问一次的运行；记录内容已删除的不能再问，记当前版本。fixed=False：撤销。"""
    if not fixed:
        return conn.execute("UPDATE run_attribution SET fixed_at = NULL, fixed_model = NULL, fixed_app = NULL WHERE run_id = %s", (run_id,)).rowcount == 1
    if not ready(conn, run_id):
        return False
    if not (change or "").strip():
        raise bad("写明改了什么，提问人会看到")
    again = conn.execute("SELECT model_version, app_version FROM run WHERE recheck_of = %s AND outcome = 'ok' ORDER BY started_at DESC LIMIT 1", (run_id,)).fetchone()
    if again is None and conn.execute("SELECT 1 FROM run WHERE id = %s AND expired_at IS NULL", (run_id,)).fetchone():
        raise Refused("not_asked", "先用原问题再问一次")
    conn.execute("UPDATE run_attribution SET fixed_at = now(), change = %s, fixed_model = %s, fixed_app = %s WHERE run_id = %s",
                 ((change or "").strip(), *(again or now_version), run_id))
    return True


def save_draft(conn, run_id: str, draft: dict) -> bool:
    return conn.execute("UPDATE run_attribution SET draft = %s WHERE run_id = %s", (Jsonb(draft), run_id)).rowcount == 1

