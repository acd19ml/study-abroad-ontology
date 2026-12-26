"""业务链路（Q-256）：几个活动经策略和后台任务串起来的结果，只经接口操作和读取。
单个活动的前置条件、转换、约束由基于模型的测试覆盖，这里只看串起来之后顾问看到什么。"""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login

from .test_ps import NOW, SIX_WORDS, _ins


@pytest.fixture
def env(empty_db):
    migrate(empty_db)
    at = [NOW]
    app = create_app(empty_db, clock=lambda: at[0])
    client = login(TestClient(app), "consultant")
    db = psycopg.connect(empty_db, autocommit=True)
    school = _ins(db, "school", school_name="香港浸会大学", region="中国香港")

    class Env:
        db_url = empty_db
        projection = app.state.projection

        def post(self, path, body=None, ok=True):
            r = client.post(f"/api{path}", json=body or {})
            assert not ok or r.status_code == 200, r.text
            worker.drain(empty_db, app.state.projection, app.state.registry,
                         lambda: max(NOW, datetime.now(timezone.utc)), extra=app.state.task_kinds)
            return r

        def get(self, path):
            return client.get(f"/api{path}").json()

        def application(self, pending=(), name="", **req):
            student = self.post("/students", {"name": f"虚构学生{name}", "study_status": "undergraduate"}).json()["written"]["student"][0]
            pid = _ins(db, "program", school_id=school, program_name=f"虚构项目{name}", program_page=[])
            _ins(db, "program_stream", program_id=pid, stream="")
            rid = _ins(db, "program_requirement", program_id=pid, season="2027-09", stream="", ps_submission="upload",
                       obtained_by="rule_parsed", **req)
            for item in pending:
                _ins(db, "pending_requirement_item", program_requirement_id=rid, item=item, reason="教务处项目页没写", cause="unclear", found_at=NOW)
            aid = self.post(f"/programs/{pid}/applications", {"student": student, "season": "2027-09"}).json()["written"]["application"][0]
            return aid, rid, pid

        def draft(self, aid, body=SIX_WORDS):
            return self.post(f"/applications/{aid}/ps/manual-drafts", {"body": body}).json()["written"]["ps_version"][0]

        def correct(self, rid, value, item="ps_word_limit"):
            at[0] += timedelta(minutes=1)  # 先后两次修正不在同一时刻
            return self.post(f"/requirements/{rid}/manual-corrections", {"item": item, "value": value})

        def ps(self, vid):
            v = self.get(f"/ps-versions/{vid}")
            return v["status"], v["over_limit"]["value"]

        def pending(self, pid):
            return sorted(x["item"] for q in self.get(f"/programs/{pid}")["requirements"] for x in q["pending"])

    e = Env()
    e.app = app
    yield e
    db.close()


def test_a_limit_found_in_the_application_system_makes_the_waiting_draft_checkable_and_confirmable(env):
    """官网没写上限 → 顾问在网申系统核实后录入 → 在等的稿件自动检查 → 可以最终确认（Q-254）。"""
    aid, rid, pid = env.application(pending=["ps_word_limit", "ps_limit_certainty", "ps_points"])
    vid = env.draft(aid)
    assert env.ps(vid) == ("pending_check", "不判定")
    env.correct(rid, 500)
    assert env.ps(vid) == ("check_passed", "否")
    assert env.pending(pid) == ["ps_points"]
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    assert env.ps(vid)[0] == "student_final_confirmed"


def test_a_draft_that_fits_again_after_the_limit_is_raised_can_be_finalised_again(env):
    """上限录小了、定稿作废 → 改回来 → 稿件恢复合格，核对还在，定稿要重新记（Q-261）。"""
    aid, rid, _ = env.application()
    env.correct(rid, 10)
    vid = env.draft(aid)
    env.post(f"/ps-versions/{vid}/record-student-review")
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    env.correct(rid, 5)
    assert env.ps(vid) == ("check_failed", "是")
    env.correct(rid, 10)
    assert env.ps(vid) == ("check_passed", "否")
    assert env.get(f"/ps-versions/{vid}")["student_reviewed_on"] is not None
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    assert env.ps(vid)[0] == "student_final_confirmed"


def test_the_application_system_having_no_limit_also_makes_the_draft_checkable(env):
    aid, rid, _ = env.application(pending=["ps_word_limit"])
    vid = env.draft(aid)
    env.correct(rid, "没有限制")
    assert env.ps(vid) == ("check_passed", "否")


def test_a_corrected_limit_applies_even_when_the_official_site_says_unlimited(env):
    aid, rid, _ = env.application(ps_limit_certainty="officially_unlimited")
    vid = env.draft(aid)
    assert env.ps(vid) == ("check_passed", "否")
    env.correct(rid, 3)
    assert env.ps(vid) == ("check_failed", "是")


def test_correcting_a_mistaken_submission_rechecks_the_draft_against_the_current_limit(env):
    """误记已递交 → 期间上限改小 → 改正 → 最终确认作废，不能再记已递交（Q-255）。"""
    aid, rid, _ = env.application(ps_limit_certainty="found", ps_word_limit=500)
    vid = env.draft(aid)
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    for step in ("mark-other-materials-final", "send-checklist", "checklist-confirmations", "record-submitted"):
        env.post(f"/applications/{aid}/{step}")
    env.correct(rid, 3)
    assert env.ps(vid)[0] == "student_final_confirmed"  # 已递交的不重查
    env.post(f"/applications/{aid}/correct-submitted", {"reason": "手误"})
    assert env.ps(vid) == ("check_failed", "是")
    assert env.post(f"/applications/{aid}/record-submitted", ok=False).status_code == 409


def test_a_value_outside_the_fixed_choices_is_refused_as_bad_input(env):
    """有固定取值的要求项，填了别的内容要提示输入有误，不是程序错误。"""
    _, rid, _ = env.application(pending=["ps_limit_certainty"])
    r = env.post(f"/requirements/{rid}/pending-items/verify", {"item": "ps_limit_certainty", "mode": "更正", "value": "随便写的",
                                                               "page": "https://example.edu/a"}, ok=False)
    assert (r.status_code, r.json()["kind"]) == (422, "input")


def test_dates_default_to_the_consultants_today_not_the_utc_day(env):
    """北京时间 12 月 21 日凌晨 2 点（UTC 还是 20 日）记的，日期是 21 日。"""
    aid, _, _ = env.application(ps_limit_certainty="found", ps_word_limit=500)
    vid = env.draft(aid)
    env.post(f"/ps-versions/{vid}/record-student-review")
    assert env.get(f"/ps-versions/{vid}")["student_reviewed_on"] == "2026-12-21"
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    for step in ("mark-other-materials-final", "send-checklist", "checklist-confirmations"):
        env.post(f"/applications/{aid}/{step}")
    assert {i["confirmed_on"] for i in env.get(f"/applications/{aid}")["checklist"]} == {"2026-12-21"}
