"""PS 稿件（模块设计 ps.md 第 2、3 节手写部分）：上传后由策略登记的检查在后台完成，结果经 GET /api/ps-versions/{id} 查看；
上传前预览不写库；版本差异。前提数据直接写入测试库，结果只经接口读取。前置条件、状态转换、约束由基于模型的测试覆盖。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
SIX_WORDS = "I want to study finance there."


def _ins(c, table, **cols):
    cols["model_version"] = "test"
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    return str(c.execute(f"INSERT INTO {table} ({names}) VALUES ({marks}) RETURNING id", list(cols.values())).fetchone()[0])


@pytest.fixture
def env(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, clock=lambda: NOW, data_dir=tmp_path)
    client = login(TestClient(app), "consultant")
    db = psycopg.connect(empty_db, autocommit=True)
    school = _ins(db, "school", school_name="香港浸会大学", region="中国香港")
    user = db.execute("SELECT id FROM app_user WHERE login = 'gate-consultant'").fetchone()[0]
    student = _ins(db, "student", name="虚构学生", distinction="", study_status="undergraduate", applicant_type="non_local", created_on="2026-12-01",
                   responsible_consultant_id=user)

    def application(**req):
        """建一个项目（无分支）、它的要求（req 为要求的列）和一份申请，返回申请 ID。"""
        pid = _ins(db, "program", school_id=school, program_name=f"项目{len(req)}{sorted(req.items())}", program_page=[])
        _ins(db, "program_stream", program_id=pid, stream="")
        _ins(db, "program_requirement", program_id=pid, season="2027-09", stream="", ps_submission="upload",
             obtained_by="rule_parsed", **req)
        r = client.post(f"/api/programs/{pid}/applications", json={"student": student, "season": "2027-09"})
        assert r.status_code == 200, r.text
        return r.json()["written"]["application"][0]

    def upload(app_id, body, kind="student-edits", **extra):
        r = client.post(f"/api/applications/{app_id}/ps/{kind}", json={"body": body, **extra})
        assert r.status_code == 200, r.text
        worker.drain(empty_db, app.state.projection, app.state.registry,  # 任务的到期时间取数据库当前时间
                     lambda: max(NOW, datetime.now(timezone.utc)), extra=app.state.task_kinds)
        return r.json()["written"]["ps_version"][0]

    yield type("Env", (), {"client": client, "application": staticmethod(application), "upload": staticmethod(upload),
                           "db": db})
    db.close()


def test_a_draft_over_the_word_limit_is_checked_as_over_with_the_limit_and_count_it_used(env):
    app_id = env.application(ps_word_limit=5, ps_limit_certainty="found")
    v = env.client.get(f"/api/ps-versions/{env.upload(app_id, SIX_WORDS)}").json()
    assert (v["word_count"], v["char_count"]) == (6, 30)
    assert v["status"] == "check_failed"
    assert v["over_limit"]["value"] == "是"
    assert v["over_limit"]["basis"]["项目要求.PS 词数上限"] == 5 and v["over_limit"]["basis"]["PS 版本.词数"] == 6


def test_a_draft_within_the_limit_passes_the_check(env):
    app_id = env.application(ps_word_limit=6, ps_limit_certainty="found")
    v = env.client.get(f"/api/ps-versions/{env.upload(app_id, SIX_WORDS)}").json()
    assert v["status"] == "check_passed" and v["over_limit"]["value"] == "否"


def test_without_a_usable_length_requirement_the_draft_stays_pending_check(env):
    app_id = env.application(ps_word_limit=5)  # 确定程度暂无记录：长度要求不可用
    v = env.client.get(f"/api/ps-versions/{env.upload(app_id, SIX_WORDS)}").json()
    assert v["status"] == "pending_check" and v["over_limit"]["value"] == "不判定"


def test_answers_are_counted_one_by_one_and_checked_against_the_per_answer_limit(env):
    app_id = env.application(ps_answer_mode="per_point", ps_point_word_limit=5, ps_limit_certainty="found",
                             ps_points="Why us?\nYour plan?")
    vid = env.upload(app_id, "Why us?\nGood fit.\nYour plan?\n" + SIX_WORDS,
                     answers=["Good fit.", SIX_WORDS])
    v = env.client.get(f"/api/ps-versions/{vid}").json()
    assert [(a["seq"], a["word_count"]) for a in v["answers"]] == [(1, 2), (2, 6)]
    assert v["word_count"] == 8  # 全文为各回答之和（BR-40）
    assert v["over_limit"]["value"] == "是"


def test_preview_splits_counts_and_predicts_over_limit_without_writing_anything(env):
    app_id = env.application(ps_answer_mode="per_point", ps_point_word_limit=5, ps_limit_certainty="found",
                             ps_points="1. Why us?\n2. Your plan?")
    r = env.client.post(f"/api/applications/{app_id}/ps/previews",
                        json={"body": "Why us?\nGood fit.\nYour plan?\n" + SIX_WORDS})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert [a["answer_text"] for a in pv["answers"]] == ["Good fit.", SIX_WORDS]
    assert [a["word_count"] for a in pv["answers"]] == [2, 6] and pv["word_count"] == 8
    assert pv["over_limit"]["value"] == "是" and pv["over_limit"]["basis"]["项目要求.每个回答的词数上限"] == 5
    assert pv["language"] == "英文"
    ps = env.client.get(f"/api/applications/{app_id}/ps").json()
    assert (ps["document"], ps["versions"]) == (None, [])


def test_preview_of_a_single_essay_keeps_it_whole(env):
    app_id = env.application(ps_word_limit=10, ps_limit_certainty="found")
    pv = env.client.post(f"/api/applications/{app_id}/ps/previews", json={"body": SIX_WORDS}).json()
    assert pv["answers"] == [] and (pv["word_count"], pv["over_limit"]["value"]) == (6, "否")


def test_diff_compares_word_by_word_with_the_previous_version_by_default(env):
    app_id = env.application(ps_word_limit=50, ps_limit_certainty="found")
    v1 = env.upload(app_id, "I like finance a lot.")
    v2 = env.upload(app_id, "I like data science a lot.", kind="manual-drafts")
    d = env.client.get(f"/api/ps-versions/{v2}/diff").json()
    assert d["against"] == v1
    assert d["changes"] == [{"op": "equal", "text": "I like"}, {"op": "delete", "text": "finance"},
                            {"op": "insert", "text": "data science"}, {"op": "equal", "text": "a lot."}]
    back = env.client.get(f"/api/ps-versions/{v1}/diff", params={"against": v2}).json()
    assert back["changes"][1:3] == [{"op": "delete", "text": "data science"}, {"op": "insert", "text": "finance"}]


def test_a_draft_written_by_the_consultant_keeps_its_answers_too(env):
    app_id = env.application(ps_answer_mode="per_point", ps_point_word_limit=50, ps_limit_certainty="found")
    v = env.client.get(f"/api/ps-versions/{env.upload(app_id, 'One two. Three.', kind='manual-drafts', answers=['One two.', 'Three.'])}").json()
    assert [(a["answer_text"], a["word_count"]) for a in v["answers"]] == [("One two.", 2), ("Three.", 1)]


def test_the_first_version_has_nothing_to_compare_with(env):
    app_id = env.application(ps_word_limit=50, ps_limit_certainty="found")
    v1 = env.upload(app_id, "I like finance a lot.")
    assert env.client.get(f"/api/ps-versions/{v1}/diff").json() == {"against": None, "changes": []}


def test_diff_keeps_the_paragraphs(env):
    app_id = env.application(ps_word_limit=50, ps_limit_certainty="found")
    env.upload(app_id, "First one.\n\nSecond one.")
    v2 = env.upload(app_id, "First one.\n\nSecond two.\nThird.")
    assert env.client.get(f"/api/ps-versions/{v2}/diff").json()["changes"] == [
        {"op": "equal", "text": "First one.\nSecond"}, {"op": "delete", "text": "one."}, {"op": "insert", "text": "two.\nThird."}]


def test_a_version_tells_which_file_it_came_from(env):
    app_id = env.application(ps_word_limit=50, ps_limit_certainty="found")
    pasted = env.upload(app_id, "I like finance.")
    fid = env.client.post("/api/files", params={"name": "虚构_PS.txt"}, content=b"I like data.", headers={"content-type": "text/plain"}).json()["id"]
    r = env.client.post(f"/api/applications/{app_id}/ps/student-edits", json={"body": "I like data.", "file": fid})
    vid = r.json()["written"]["ps_version"][0]
    assert env.client.get(f"/api/ps-versions/{vid}").json()["file"] == {"id": fid, "name": "虚构_PS.txt"}
    assert env.client.get(f"/api/ps-versions/{pasted}").json()["file"] is None
