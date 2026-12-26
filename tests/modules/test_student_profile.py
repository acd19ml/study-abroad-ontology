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


def _create(client, name, status="undergraduate", **more):
    return client.post("/api/students", json={"name": name, "study_status": status, **more})


def _id(r):
    assert r.status_code == 200, r.text
    return r.json()["written"]["student"][0]


def test_creating_a_student_records_today_and_the_consultant(client):
    d = client.get(f"/api/students/{_id(_create(client, '林晓'))}").json()
    assert (d["name"], d["shown_name"], d["created_on"], d["study_status"]) == ("林晓", "林晓", "2026-12-20", "undergraduate")
    assert d["responsible_consultant"] == client.get("/api/me").json()["login"]


def test_a_second_student_of_the_same_name_needs_a_distinction_whenever_the_first_was_created(client):
    """基于模型的测试给不出“同名学生数”（接口算出），在这里覆盖（Q-294）。"""
    first = _id(_create(client, "林晓"))
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        db.execute("UPDATE student SET created_on = '2026-11-01' WHERE id = %s", (first,))
    refused = _create(client, " 林晓 ", distinction="  ")
    assert (refused.status_code, refused.json()["kind"]) == (409, "duplicate")  # 两位都没有区分说明：唯一约束先拦下
    second = _id(_create(client, "林晓", distinction=" 浙大新闻 "))
    assert _create(client, "林晓", distinction="浙大新闻").json()["kind"] == "duplicate"
    assert {s["id"]: s["shown_name"] for s in client.get("/api/students").json()["students"]} == {
        first: "林晓（2026-11-01 建档）", second: "林晓（浙大新闻）"}
    _id(_create(client, "周远", distinction="人大"))
    refused = _create(client, "周远")
    assert (refused.status_code, refused.json()["rule_id"]) == (422, "rule.apply.same_name_needs_distinction")


def test_retrying_a_creation_with_the_same_key_returns_the_first_receipt(client):
    key = {"Idempotency-Key": "k1"}
    body = {"name": "林晓", "study_status": "undergraduate"}
    first = client.post("/api/students", json=body, headers=key)
    again = client.post("/api/students", json=body, headers=key)
    assert (again.status_code, again.json()) == (200, first.json())


def test_another_consultants_student_of_the_same_name_neither_blocks_nor_shows(client):
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        other = db.execute("INSERT INTO app_user (login, password_hash, roles) VALUES ('other', 'x', '{consultant}') RETURNING id").fetchone()[0]
        db.execute("INSERT INTO student (name, distinction, created_on, study_status, applicant_type, responsible_consultant_id, model_version)"
                   " VALUES ('林晓', '', '2026-12-20', 'undergraduate', 'non_local', %s, 't')", (other,))
    sid = _id(_create(client, "林晓"))
    assert [(s["id"], s["shown_name"]) for s in client.get("/api/students").json()["students"]] == [(sid, "林晓")]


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


def test_the_observatory_shows_a_code_instead_of_a_students_name(client):
    """建成的和没建成的都隐去；建成的用同一个代号，便于把几次运行对上。"""
    made = _id(_create(client, "周测甲"))
    assert _create(client, "周测乙", status="没有这个取值").status_code == 422
    operator = login(TestClient(client.app), "operator")
    runs = operator.get("/api/runs").json()["runs"]
    seen = [operator.get(f"/api/runs/{r['id']}").json() for r in runs]
    names = [d["request"]["inputs"]["姓名"] for d in seen if (d["request"] or {}).get("inputs", {}).get("姓名")]
    assert f"学生-{made[:6]}" in names and all(n.startswith("学生-") for n in names)
    assert "周测" not in str(runs) + str(seen)


def test_a_new_student_is_non_local_unless_said_otherwise(client):
    d = client.get(f"/api/students/{_id(_create(client, '林晓'))}").json()
    assert (d["applicant_type"], d["surname_en"], d["given_name_en"]) == ("non_local", None, None)


def test_correcting_a_student_replaces_the_three_values_together(client):
    sid = _id(_create(client, "林晓", applicant_type="local", surname_en=" Lin ", given_name_en="Xiao"))
    d = client.get(f"/api/students/{sid}").json()
    assert (d["applicant_type"], d["surname_en"], d["given_name_en"]) == ("local", "Lin", "Xiao")
    r = client.post(f"/api/students/{sid}/corrections", json={"applicant_type": "non_local", "surname_en": "Lam", "given_name_en": " "})
    assert r.status_code == 200, r.text
    d = client.get(f"/api/students/{sid}").json()
    assert (d["applicant_type"], d["surname_en"], d["given_name_en"]) == ("non_local", "Lam", None)


def test_two_people_with_one_english_name_are_not_told_apart(client):
    from server.mask import mask_of
    _create(client, "王宇桐", surname_en="Wang", given_name_en="Yutong")
    _create(client, "王雨桐", surname_en="Wang", given_name_en="Yutong")
    with psycopg.connect(client.app.state.db_url) as db:
        assert mask_of(client.app.state.registry, db)("I am Wang Yutong.") == "I am 学生."


def test_every_english_name_ever_entered_is_hidden_in_either_order(client):
    """改掉的旧写法在运行记录中还有，也要隐去（模块设计 2.3）。"""
    from server.mask import mask_of
    sid = _id(_create(client, "林晓", surname_en="Lin", given_name_en="Xiao Yu"))
    client.post(f"/api/students/{sid}/corrections", json={"applicant_type": "non_local", "surname_en": "Lam", "given_name_en": "Hiu"})
    code = f"学生-{sid[:6]}"
    with psycopg.connect(client.app.state.db_url) as db:
        hide = mask_of(client.app.state.registry, db)
    assert hide("I am Xiaoyu Lin. LAM Hiu wrote this. 林晓") == f"I am {code}. {code} wrote this. {code}"
