"""项目知识库的查询（模块设计 program_knowledge.md 第 3 节；列表的列与排序属于界面，Q-229）。
数据直接写入测试库作为前提，结果只经接口读取。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server.db.migrate import migrate
from server.main import create_app, login

NOW = datetime(2026, 12, 20, 4, 0, tzinfo=timezone.utc)


def _ins(c, table, **cols):
    cols["model_version"] = "test"
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    return c.execute(f"INSERT INTO {table} ({names}) VALUES ({marks}) RETURNING id", list(cols.values())).fetchone()[0]


def _school(c, name, region):
    return _ins(c, "school", school_name=name, region=region)


def _program(c, school, name, seasons, pending=0):
    """seasons: {申请季: [(批次, 截止日期或 None)]}；待核对项挂在最新一季。"""
    pid = _ins(c, "program", school_id=school, program_name=name, program_page=[])
    _ins(c, "program_stream", program_id=pid, stream="")
    rid = None
    for season, rounds in seasons.items():
        rid = _ins(c, "program_requirement", program_id=pid, season=season, stream="", ps_submission="upload",
                   obtained_by="rule_parsed")
        for rname, closes in rounds:
            _ins(c, "application_round", program_requirement_id=rid, round_name=rname, closes_on=closes)
    for i in range(pending):
        _ins(c, "pending_requirement_item", program_requirement_id=rid, item=f"item{i}", reason="页面改版", cause="unclear", found_at=NOW)
    return str(pid)


@pytest.fixture
def seeded(empty_db):
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        hk, uk = _school(c, "香港浸会大学", "中国香港"), _school(c, "伦敦大学学院", "英国")
        ids = {
            "传理": _program(c, hk, "传理学硕士", {"2026-09": [("第一轮", "2026-03-01")],
                                                  "2027-09": [("第一轮", "2026-12-01"), ("第二轮", "2027-03-01"), ("第三轮", "2027-01-15")]}, pending=1),
            "新闻": _program(c, hk, "新闻学硕士", {"2027-09": [("唯一批次", "2026-12-19")]}, pending=3),
            "教育": _program(c, uk, "教育学硕士", {"2027-09": [("第一轮", "2026-12-20")]}),
        }
    client = TestClient(create_app(empty_db, clock=lambda: NOW))
    return login(client, "consultant"), ids


def test_list_groups_by_region_and_school_with_latest_season_deadline_and_pending_count(seeded):
    c, ids = seeded
    r = c.get("/api/programs")
    assert r.status_code == 200
    assert r.json()["groups"] == [
        {"region": "中国香港", "schools": [{"school_name": "香港浸会大学", "programs": [
            {"id": ids["新闻"], "program_name": "新闻学硕士", "program_name_en": None, "college": None, "season": "2027-09", "next_deadline": None, "has_rounds": True, "all_closed": True, "pending": 3},
            {"id": ids["传理"], "program_name": "传理学硕士", "program_name_en": None, "college": None, "season": "2027-09", "next_deadline": "2027-01-15", "has_rounds": True, "all_closed": False, "pending": 1},
        ]}]},
        {"region": "英国", "schools": [{"school_name": "伦敦大学学院", "programs": [
            {"id": ids["教育"], "program_name": "教育学硕士", "program_name_en": None, "college": None, "season": "2027-09", "next_deadline": "2026-12-20", "has_rounds": True, "all_closed": False, "pending": 0},
        ]}]},
    ]


def test_list_gives_the_college_of_each_program_without_its_department(seeded, empty_db):
    c, ids = seeded
    with psycopg.connect(empty_db, autocommit=True) as db:
        db.execute("UPDATE program SET offering_unit = '学院甲 · 学系乙' WHERE id = %s", (ids["新闻"],))
        db.execute("UPDATE program SET offering_unit = '学院甲' WHERE id = %s", (ids["传理"],))
    rows = [p for g in c.get("/api/programs", params={"school": "香港浸会大学"}).json()["groups"] for s in g["schools"] for p in s["programs"]]
    assert [p["college"] for p in rows] == ["学院甲", "学院甲"]


def test_list_filters_by_region_and_school(seeded):
    c, ids = seeded
    only_uk = c.get("/api/programs", params={"country": "英国"}).json()["groups"]
    assert [g["region"] for g in only_uk] == ["英国"]
    by_school = c.get("/api/programs", params={"school": "香港浸会大学"}).json()["groups"]
    assert [p["id"] for g in by_school for s in g["schools"] for p in s["programs"]] == [ids["新闻"], ids["传理"]]


def test_detail_shows_each_season_and_stream_with_sources_pending_corrections_conflicts_and_changes(seeded):
    c, ids = seeded
    with psycopg.connect(c.app.state.db_url, autocommit=True) as db:
        rid = db.execute("SELECT id FROM program_requirement WHERE program_id = %s AND season = '2027-09'", (ids["传理"],)).fetchone()[0]
        db.execute("UPDATE program_requirement SET ps_word_limit = 500 WHERE id = %s", (rid,))
        user = db.execute("SELECT id FROM app_user LIMIT 1").fetchone()[0]
        _ins(db, "requirement_material", program_requirement_id=rid, material="PS", category="ps")
        _ins(db, "requirement_item_source", program_requirement_id=rid, item="ps_word_limit", source_page="https://x.test/p", verified_at="2026-12-01")
        _ins(db, "manual_correction", program_requirement_id=rid, corrected_item="ps_word_limit", corrected_value="450",
             source="online_application", corrected_by_id=user, corrected_at=NOW)
        _ins(db, "requirement_conflict", program_requirement_id=rid, item="ps_word_limit", found_at=NOW, official_value="500",
             manual_value="450", sources_and_times="官网 2026-12-01；网申 2026-12-20")
        _ins(db, "requirement_conflict", program_requirement_id=rid, item="ps_char_limit", found_at=NOW, official_value="1",
             manual_value="2", sources_and_times="", human_confirmation="确认原值 2")
        _ins(db, "requirement_change", program_requirement_id=rid, item="ps_word_limit", old_value="600", new_value="500", synced_at=NOW)
    r = c.get(f"/api/programs/{ids['传理']}")
    assert r.status_code == 200
    d = r.json()
    assert (d["program_name"], d["school_name"], d["region"]) == ("传理学硕士", "香港浸会大学", "中国香港")
    assert [(q["season"], q["stream"]) for q in d["requirements"]] == [("2027-09", ""), ("2026-09", "")]  # 新的一季在前
    q = d["requirements"][0]
    assert q["ps_word_limit"] == 500 and [(m["material"], m["category"]) for m in q["materials"]] == [("PS", "ps")]
    assert [x["round_name"] for x in q["rounds"]] == ["第一轮", "第三轮", "第二轮"]  # 按截止日期
    assert q["sources"] == [{"item": "ps_word_limit", "source_page": "https://x.test/p", "source_scope": None, "quote": None, "verified_at": "2026-12-01", "verified_by": None}]
    assert [(p["item"], p["reason"]) for p in q["pending"]] == [("item0", "页面改版")]
    assert [(m["corrected_item"], m["corrected_value"]) for m in q["manual_corrections"]] == [("ps_word_limit", "450")]
    # 人工确认后仍保留（BA-L1 冲突记录），由界面区分未确认的
    assert sorted((x["item"], x["human_confirmation"]) for x in q["conflicts"]) == [
        ("ps_char_limit", "确认原值 2"), ("ps_word_limit", None)]
    assert [(x["item"], x["old_value"], x["new_value"]) for x in q["changes"]] == [("ps_word_limit", "600", "500")]


def test_detail_of_a_missing_program_is_not_found(seeded):
    c, _ = seeded
    assert c.get("/api/programs/00000000-0000-0000-0000-000000000000").status_code == 404


def test_deadlines_are_judged_by_the_date_where_the_school_is(seeded):
    c, ids = seeded
    late_evening_utc = datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)  # 香港已是 12 月 20 日
    other = login(TestClient(create_app(c.app.state.db_url, clock=lambda: late_evening_utc)), "consultant")
    progs = {p["id"]: p for g in other.get("/api/programs").json()["groups"] for s in g["schools"] for p in s["programs"]}
    assert progs[ids["新闻"]]["all_closed"] is True  # 浸大按香港日期：12-19 截止的已过
    assert progs[ids["教育"]]["next_deadline"] == "2026-12-20"  # 没有配置的学校按 UTC


def test_list_and_detail_carry_what_the_consultant_can_do_on_each_instance(seeded):
    """按钮可不可用由后端按授权和前置条件判断（界面约定 Q-138），页面不另写判断。"""
    c, ids = seeded
    assert c.get("/api/programs").json()["actions"] == {"act.apply.request_resync": {"ok": True}}
    with psycopg.connect(c.app.state.db_url, autocommit=True) as db:
        rid = db.execute("SELECT id FROM program_requirement WHERE program_id = %s AND season = '2027-09'", (ids["传理"],)).fetchone()[0]
        db.execute("UPDATE pending_requirement_item SET item = 'ps_word_limit' WHERE program_requirement_id = %s", (rid,))
        _ins(db, "requirement_conflict", program_requirement_id=rid, item="ps_word_limit", found_at=NOW, official_value="500",
             manual_value="450", sources_and_times="")
    q = c.get(f"/api/programs/{ids['传理']}").json()["requirements"][0]
    assert q["actions"]["act.apply.record_manual_correction"] == {"ok": True}
    assert q["actions"]["act.apply.verify_ai_requirement"]["ok"] is False  # 规则解析取得的，不是 AI 抽取待核对
    assert q["actions"]["act.apply.verify_ai_requirement"]["kind"] == "precondition"
    assert q["pending"][0]["actions"] == {"act.apply.verify_requirement_item": {"ok": True}}
    assert q["conflicts"][0]["actions"] == {"act.apply.confirm_conflict": {"ok": True}}


def test_workbench_lists_unconfirmed_conflicts_with_a_link_to_the_program(seeded):
    """工作台事项（web.md 第 3 节）：未确认的冲突；已确认的冲突不再列出。"""
    c, ids = seeded
    with psycopg.connect(c.app.state.db_url, autocommit=True) as db:
        rid = db.execute("SELECT id FROM program_requirement WHERE program_id = %s AND season = '2027-09'", (ids["传理"],)).fetchone()[0]
        open_id = _ins(db, "requirement_conflict", program_requirement_id=rid, item="ps_word_limit", found_at=NOW,
                       official_value="500", manual_value="450", sources_and_times="")
        _ins(db, "requirement_conflict", program_requirement_id=rid, item="ps_char_limit", found_at=NOW, official_value="1",
             manual_value="2", sources_and_times="", human_confirmation="确认原值 2")
    r = c.get("/api/workbench-items").json()
    assert r["missing_sources"] == []
    mine = [x for x in r["items"] if x["source"] == "program_knowledge"]
    conflicts = [x for x in mine if x["kind"] == "obj.apply.requirement_conflict"]
    assert [(x["record"], x["item"], x["link"]) for x in conflicts] == [(str(open_id), "ps_word_limit", f"/programs/{ids['传理']}")]
    assert conflicts[0]["title"] == "香港浸会大学 · 传理学硕士"
    # 没有学生申请的项目，待核对项只在项目详情中显示（Q-266）；有申请的见 test_workbench.py
    assert [x for x in mine if x["kind"] == "obj.apply.pending_requirement_item"] == []


def test_a_requirement_carries_its_structured_minimum_conditions(seeded, empty_db):
    c, ids = seeded
    with psycopg.connect(empty_db, autocommit=True) as db:
        rid = db.execute("SELECT id FROM program_requirement WHERE program_id = %s", (ids["教育"],)).fetchone()[0]
        _ins(db, "min_condition_item", program_requirement_id=rid, score_item="雅思总分", min_value=6.5)
    [q] = c.get(f"/api/programs/{ids['教育']}").json()["requirements"]
    assert [(x["score_item"], x["min_value"]) for x in q["min_conditions"]] == [("雅思总分", 6.5)]
