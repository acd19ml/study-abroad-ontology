"""学生与背景事实（工单 07 第 1 段，模块设计 student_profile.md）：建学生的唯一约束、学生列表与详情查询。
录入、更正背景事实的业务规则与后置结果由基于模型的测试检验，这里不写。数据直接写入测试库作为前提，结果只经接口读取。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server.db.migrate import migrate
from server.main import create_app, login

NOW = datetime(2026, 12, 20, 4, 0, tzinfo=timezone.utc)


@pytest.fixture
def client(empty_db):
    migrate(empty_db)
    return login(TestClient(create_app(empty_db, clock=lambda: NOW)), "consultant")


def test_creating_a_student_records_today_and_the_consultant_and_rejects_the_same_name_on_the_same_day(client):
    r = client.post("/api/students", json={"name": "林晓", "study_status": "undergraduate"})
    assert r.status_code == 200, r.text
    sid = r.json()["written"]["student"][0]
    d = client.get(f"/api/students/{sid}").json()
    assert (d["name"], d["created_on"], d["study_status"]) == ("林晓", "2026-12-20", "undergraduate")
    assert d["responsible_consultant"] == client.get("/api/me").json()["login"]
    again = client.post("/api/students", json={"name": "林晓", "study_status": "graduated"})
    assert again.status_code == 409
    assert "姓名" in again.json()["detail"]


def test_student_list_shows_newest_first_with_status_consultant_and_application_count(client):
    client.post("/api/students", json={"name": "周远", "study_status": "graduated"})
    client.post("/api/students", json={"name": "王一", "study_status": "undergraduate"})
    rows = client.get("/api/students").json()["students"]
    me = client.get("/api/me").json()["login"]
    assert [(s["name"], s["study_status"], s["created_on"], s["responsible_consultant"], s["applications"]) for s in rows] == [
        ("王一", "undergraduate", "2026-12-20", me, 0), ("周远", "graduated", "2026-12-20", me, 0)]


def test_student_detail_groups_facts_by_category_with_corrections_and_source_texts(client):
    sid = client.post("/api/students", json={"name": "林晓", "study_status": "undergraduate"}).json()["written"]["student"][0]
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        fid = db.execute("INSERT INTO background_fact (student_id, fact_no, category, content, source, provenance, model_version)"
                         " VALUES (%s, '1', 'experience', '做过 3 次访谈', 'student_verbal', '“我做过三次访谈”', 'test') RETURNING id",
                         (sid,)).fetchone()[0]
        db.execute("INSERT INTO background_fact (student_id, fact_no, category, score_type, content, score_item, score, test_date,"
                   " source, model_version) VALUES (%s, '2', 'grade', 'language_score', '雅思', 'IELTS Overall', 7, '2026-10-01',"
                   " 'student_file', 'test')", (sid,))
        db.execute("INSERT INTO background_fact_correction (background_fact_id, corrected_at, old_content, new_content, model_version)"
                   " VALUES (%s, %s, '做过 5 次访谈', '做过 3 次访谈', 'test')", (fid, NOW))
        db.execute("INSERT INTO background_source_text (student_id, pasted_at, text, source, model_version)"
                   " VALUES (%s, %s, '我做过三次访谈', 'student_verbal', 'test')", (sid, NOW))
    d = client.get(f"/api/students/{sid}").json()
    groups = {g["category"]: g["facts"] for g in d["facts"]}
    assert [f["fact_no"] for f in groups["experience"]] == ["1"]
    assert groups["experience"][0]["corrections"] == [
        {"corrected_at": "2026-12-20T04:00:00+00:00", "old_content": "做过 5 次访谈", "new_content": "做过 3 次访谈"}]
    assert groups["grade"][0]["score"] == 7 and groups["grade"][0]["test_date"] == "2026-10-01"
    assert [t["text"] for t in d["source_texts"]] == ["我做过三次访谈"]


def test_detail_of_a_missing_student_is_not_found(client):
    assert client.get("/api/students/00000000-0000-0000-0000-000000000000").status_code == 404
