"""评价（模块设计 observe.md 3.1、3.2）：程序检查、提问人、抽查的判断存在一处，用来源区分。"""
from __future__ import annotations

from server import tasks, views

ASKER, SPOT, PROGRAM = "asker", "spot", "program"
CORRECT = "结论正确"
VERSION = 1  # 判断方法改变时加 1
CHECKS = {"工具出错": (views.FAILED, views.PAUSED), "重复查询": (views.REPEATED,), "达到步数上限": (views.LIMITED,)}
NO_DATA, NOT_BUILT = "没有数据", "功能未上线"
NORMAL = "正常追问"
# 返回的状态 -> 答不了的原因
REASONS = {views.NOT_FOUND: NO_DATA, views.UNDEFINED: "模型没有定义", views.NOT_RELEASED: NOT_BUILT, views.DENIED: "没有权限",
           views.FAILED: "查询故障", views.PAUSED: "查询故障"}
WRONG = f"(SELECT 1 FROM run_evaluation e WHERE e.run_id = r.id AND e.criterion = '{CORRECT}' AND NOT e.passed)"
DRAFT = "draft_attribution"


def _statuses(conn, run_id: str) -> list[tuple[int, str]]:
    return conn.execute("SELECT seq, output->>'status' FROM run_step WHERE run_id = %s AND kind = 'tool' AND output ? 'status' ORDER BY seq", (run_id,)).fetchall()


def unanswered(conn, run_id: str) -> str | None:
    """回答没有用到任何正常的返回时，答不了的原因；没有不正常的返回则不算。"""
    return next((REASONS[s] for _, s in reversed(_statuses(conn, run_id)) if s in REASONS), None)


def check(conn, run_id: str) -> None:
    """运行结束时的程序检查，与终态同一事务；不通过的才写。继续后又成功的，按最后保存的步骤重新判断。"""
    conn.execute("DELETE FROM run_evaluation WHERE run_id = %s AND source = %s", (run_id, PROGRAM))
    found = _statuses(conn, run_id)
    for criterion, bad in CHECKS.items():
        if hit := [str(seq) for seq, s in found if s in bad]:
            conn.execute("INSERT INTO run_evaluation (run_id, source, criterion, version, passed, note) VALUES (%s, %s, %s, %s, false, %s)",
                         (run_id, PROGRAM, criterion, VERSION, f"第 {'、'.join(hit)} 步"))


def judge(conn, run_id: str, source: str, user_id: str, passed: bool, note: str | None) -> str:
    """提问人或抽查对结论的判断，已有的更新。抽查每次运行只有一个判断，后来的人改的记他。"""
    own = "" if source == SPOT else " AND user_id = %(user)s"
    args = {"run": run_id, "source": source, "criterion": CORRECT, "version": VERSION, "passed": passed, "note": (note or "").strip() or None, "user": user_id}
    row = conn.execute("UPDATE run_evaluation SET passed = %(passed)s, note = %(note)s, user_id = %(user)s, updated_at = now() WHERE run_id = %(run)s"
                       f" AND source = %(source)s AND criterion = %(criterion)s AND version = %(version)s{own} RETURNING id::text", args).fetchone()
    return (row or conn.execute("INSERT INTO run_evaluation (run_id, source, criterion, version, passed, note, user_id)"
                                " VALUES (%(run)s, %(source)s, %(criterion)s, %(version)s, %(passed)s, %(note)s, %(user)s) RETURNING id::text", args).fetchone())[0]


def review(conn, run_id: str, user_id: str, handling: str) -> None:
    """前后两问相似的，查看后的处理：缺什么，或正常追问。可以改。"""
    conn.execute("INSERT INTO repeat_review (run_id, gap, reviewed_by) VALUES (%s, %s, %s) ON CONFLICT (run_id) DO UPDATE SET gap = excluded.gap,"
                 " reviewed_by = excluded.reviewed_by, reviewed_at = now()", (run_id, None if handling == NORMAL else handling, user_id))


def open_case(conn, run_id: str, draft: bool) -> None:
    """答错的运行进入归因；有大模型时登记起草，每个运行一次。"""
    conn.execute("INSERT INTO run_attribution (run_id) VALUES (%s) ON CONFLICT DO NOTHING", (run_id,))
    if draft:
        tasks.enqueue(conn, DRAFT, {"run": run_id}, f"{DRAFT}:{run_id}")


def drop_case(conn, run_id: str) -> bool:
    """判断改为对的：还没有归因、也没有别的归入它的撤销。已经归因的返回 False。"""
    if conn.execute("SELECT 1 FROM run_attribution WHERE run_id = %s", (run_id,)).fetchone() is None:
        return True
    return conn.execute("DELETE FROM run_attribution a WHERE run_id = %s AND confirmed_at IS NULL AND NOT EXISTS (SELECT 1 FROM run_attribution WHERE same_as = a.run_id)",
                        (run_id,)).rowcount == 1
