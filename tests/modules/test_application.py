"""申请（模块设计 application.md 第 2 节、第 5 节手写部分）：建立申请时目标批次的默认值、申请材料清单的生成（Q-241）、
清单中 PS 项随 PS 版本变化的更新（策略触发，两种情形）。
前提数据直接写入测试库，结果只经接口读取。前置条件、状态转换、约束和其余后置结果由基于模型的测试覆盖。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)  # 香港已是 12 月 21 日
SCHOOL = "香港浸会大学"  # 学校配置中的时区为香港


def _ins(c, table, **cols):
    cols["model_version"] = "test"
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    row = c.execute(f"INSERT INTO {table} ({names}) VALUES ({marks}) RETURNING *", list(cols.values())).fetchone()
    return str(row[0])


@pytest.fixture
def env(empty_db):
    migrate(empty_db)
    app = create_app(empty_db, clock=lambda: NOW)
    client = login(TestClient(app), "consultant")
    db = psycopg.connect(empty_db, autocommit=True)
    school = _ins(db, "school", school_name=SCHOOL, region="中国香港")
    user = db.execute("SELECT id FROM app_user WHERE login = 'gate-consultant'").fetchone()[0]
    student = _ins(db, "student", name="虚构学生", distinction="", study_status="undergraduate", applicant_type="non_local", created_on="2026-12-01",
                   responsible_consultant_id=user)

    def program(name, streams=("",), rounds=(), materials=()):
        """rounds：[(批次, 截止日期)]；materials：[(官网原文, 类别)]。返回 (项目, {分支: 项目要求})。"""
        pid = _ins(db, "program", school_id=school, program_name=name, program_page=[])
        reqs = {}
        for s in streams:
            _ins(db, "program_stream", program_id=pid, stream=s)
            rid = reqs[s] = _ins(db, "program_requirement", program_id=pid, season="2027-09", stream=s,
                                 ps_submission="upload", obtained_by="rule_parsed")
            for rname, closes in rounds:
                _ins(db, "application_round", program_requirement_id=rid, round_name=rname, closes_on=closes)
            for m, k in materials:
                _ins(db, "requirement_material", program_requirement_id=rid, material=m, category=k)
        return pid, reqs

    def apply(pid, **body):
        return client.post(f"/api/programs/{pid}/applications", json={"student": student, "season": "2027-09", **body})

    def ready(app_id):
        """PS 当前版本已学生最终确认、其他材料已定稿：可以发清单。返回当前版本。"""
        doc = _ins(db, "ps_document", application_id=app_id)
        _ins(db, "ps_version", ps_document_id=doc, version_no=1, language="en", origin="manual_upload", body="v1",
             word_count=1, char_count=2, status="check_passed")
        v2 = _ins(db, "ps_version", ps_document_id=doc, version_no=2, language="en", origin="student_edit", body="v2",
                  word_count=1, char_count=2, status="student_final_confirmed")
        db.execute("UPDATE application SET other_materials_final = 'yes' WHERE id = %s", (app_id,))
        return v2

    def drain():
        worker.drain(empty_db, app.state.projection, app.state.registry,  # 任务的到期时间取数据库当前时间
                     lambda: max(NOW, datetime.now(timezone.utc)), extra=app.state.task_kinds)

    yield type("Env", (), {"client": client, "program": staticmethod(program), "apply": staticmethod(apply),
                           "ready": staticmethod(ready), "drain": staticmethod(drain), "db": db})
    db.close()


def _created(r):
    assert r.status_code == 200, r.text
    return r.json()["written"]["application"][0]


def test_new_application_targets_the_earliest_round_not_yet_closed_in_the_school_local_date(env):
    pid, _ = env.program("甲项目", rounds=[("第一批", "2026-12-20"), ("第二批", "2026-12-21"), ("第三批", "2027-01-15")])
    app_id = _created(env.apply(pid))
    d = env.client.get(f"/api/applications/{app_id}").json()
    assert d["target_round"]["round_name"] == "第二批"  # 香港今天 12 月 21 日：截止当天仍算开放
    assert d["status"] == "preparing" and d["round_window"] == "开放中"


def test_chosen_target_round_is_kept(env):
    pid, reqs = env.program("乙项目", rounds=[("第一批", "2027-01-15"), ("第二批", "2027-03-01")])
    later = env.db.execute("SELECT id FROM application_round WHERE round_name = '第二批'").fetchone()[0]
    app_id = _created(env.apply(pid, target_round=str(later)))
    assert env.client.get(f"/api/applications/{app_id}").json()["target_round"]["round_name"] == "第二批"


@pytest.mark.parametrize("rounds", [[("第一批", "2026-11-01"), ("第二批", "2026-12-20")], []])
def test_target_round_is_empty_when_every_round_has_closed_or_there_are_none(env, rounds):
    pid, _ = env.program("丙项目", rounds=rounds)
    app_id = _created(env.apply(pid))
    assert env.client.get(f"/api/applications/{app_id}").json()["target_round"] is None


@pytest.mark.parametrize("dated, rolling, want", [
    ([], [("滚动甲", "2026-11-01"), ("滚动乙", "2026-10-01")], "滚动乙"),
    ([], [("滚动甲", "2026-11-01"), ("滚动乙", None)], "滚动乙"),  # 没有开放日期的按已开放
    ([("第一批", "2027-01-15")], [("滚动甲", "2026-10-01")], "第一批"),
    ([("第一批", "2026-11-01")], [("滚动甲", "2026-10-01")], "滚动甲")])
def test_a_rolling_round_is_the_default_target_only_when_no_dated_round_is_still_open(env, dated, rolling, want):
    pid, reqs = env.program("丁项目", rounds=dated)
    for name, opens in rolling:
        _ins(env.db, "application_round", program_requirement_id=reqs[""], round_name=name, opens_on=opens, rolling="yes")
    app_id = _created(env.apply(pid))
    assert env.client.get(f"/api/applications/{app_id}").json()["target_round"]["round_name"] == want


def test_one_program_and_season_takes_one_stream_and_one_application(env):
    """基于模型的测试给不出“所选分支数”（接口按请求算出），在这里覆盖（config/untestable.yaml）。"""
    pid, _ = env.program("戊项目", streams=("甲方向", "乙方向"))
    refused = env.apply(pid)
    assert refused.status_code == 409 and refused.json()["kind"] in ("precondition", "constraint"), refused.text
    _created(env.apply(pid, selected_stream="甲方向"))
    again = env.apply(pid, selected_stream="乙方向")
    assert (again.status_code, again.json()["kind"]) == (409, "duplicate")


def test_checklist_lists_the_ps_version_the_other_materials_and_the_selected_stream(env):
    pid, _ = env.program("丁项目", streams=("方向甲", "方向乙"), rounds=[("第一批", "2027-01-15")],
                         materials=[("Personal statement in English", "ps"), ("CV", "other"), ("Two references", "other")])
    app_id = _created(env.apply(pid, selected_stream="方向乙"))
    current = env.ready(app_id)
    r = env.client.post(f"/api/applications/{app_id}/send-checklist")
    assert r.status_code == 200, r.text
    assert "hint" not in r.json()
    items = env.client.get(f"/api/applications/{app_id}").json()["checklist"]
    assert [(i["kind"], i["material"], i["final_version"], i["confirmed_on"]) for i in items] == [
        ("ps", "PS", current, None), ("other", "CV", None, None), ("other", "Two references", None, None),
        ("branch", "方向乙", None, None)]


def test_the_consultant_leaves_out_materials_that_do_not_apply_before_sending_the_checklist(env):
    """Q-274：发出前勾选；没勾选的不进清单，PS 和所选分支总是列入。"""
    pid, reqs = env.program("辛项目", streams=("方向甲", "方向乙"), rounds=[("第一批", "2027-01-15")],
                            materials=[("Personal statement", "ps"), ("CV", "other"), ("Mainland report", "other"), ("Local report", "other")])
    _ins(env.db, "requirement_item_source", program_requirement_id=reqs["方向乙"], item="materials:Local report", source_page="https://a.test/", source_scope="school")
    app_id = _created(env.apply(pid, selected_stream="方向乙"))
    env.ready(app_id)
    offered = env.client.get(f"/api/applications/{app_id}").json()["materials"]
    assert [(m["material"], m["school_wide"]) for m in offered] == [("CV", False), ("Mainland report", False), ("Local report", True)]
    send = lambda left_out: env.client.post(f"/api/applications/{app_id}/send-checklist", json={"left_out": left_out})
    for wrong in (["没有这一项"], ["Personal statement"]):
        assert send(wrong).status_code == 422
    assert send(["Local report"]).status_code == 200
    d = env.client.get(f"/api/applications/{app_id}").json()
    assert [i["material"] for i in d["checklist"]] == ["PS", "CV", "Mainland report", "方向乙"] and d["materials"] == []


def test_checklist_without_known_materials_lists_only_the_ps_and_asks_to_check_the_official_site(env):
    pid, _ = env.program("戊项目", rounds=[("第一批", "2027-01-15")])
    app_id = _created(env.apply(pid))
    env.ready(app_id)
    r = env.client.post(f"/api/applications/{app_id}/send-checklist")
    assert r.status_code == 200, r.text
    assert "请按官网核对" in r.json()["hint"]
    assert [i["kind"] for i in env.client.get(f"/api/applications/{app_id}").json()["checklist"]] == ["ps"]


def _confirmed_checklist(env):
    """清单已发出、各项都已确认的申请（官网明确不限长度：新版本检查即合格）。返回 (申请, 当前版本)。"""
    pid, reqs = env.program("己项目", rounds=[("第一批", "2027-01-15")], materials=[("CV", "other")])
    env.db.execute("UPDATE program_requirement SET ps_limit_certainty = 'officially_unlimited' WHERE program_id = %s", (pid,))
    app_id = _created(env.apply(pid))
    current = env.ready(app_id)
    assert env.client.post(f"/api/applications/{app_id}/send-checklist").status_code == 200
    r = env.client.post(f"/api/applications/{app_id}/checklist-confirmations", json={"confirmed_on": "2026-12-21"})
    assert r.status_code == 200, r.text
    return app_id, current


def _items(env, app_id):
    return {i["kind"]: (i["final_version"], i["confirmed_on"])
            for i in env.client.get(f"/api/applications/{app_id}").json()["checklist"]}


def test_a_new_ps_version_voids_the_ps_item_until_it_is_finally_confirmed_and_then_the_item_points_to_it(env):
    app_id, v2 = _confirmed_checklist(env)
    r = env.client.post(f"/api/applications/{app_id}/ps/student-edits", json={"body": "A new draft from the student."})
    assert r.status_code == 200, r.text
    v3 = r.json()["written"]["ps_version"][0]
    env.drain()
    assert _items(env, app_id) == {"ps": (v2, None), "other": (None, "2026-12-21")}  # 其他项的确认保留
    r = env.client.post(f"/api/ps-versions/{v3}/record-final-confirmation")
    assert r.status_code == 200, r.text
    env.drain()
    assert _items(env, app_id) == {"ps": (v3, None), "other": (None, "2026-12-21")}


def test_replacing_a_material_voids_only_the_confirmation_of_that_item(env):
    app_id, v2 = _confirmed_checklist(env)
    [other] = [i["id"] for i in env.client.get(f"/api/applications/{app_id}").json()["checklist"] if i["kind"] == "other"]
    assert env.client.post(f"/api/checklist-items/{other}/replace-material").status_code == 200
    assert _items(env, app_id) == {"ps": (v2, "2026-12-21"), "other": (None, None)}


def test_undoing_the_final_confirmation_voids_the_ps_item_which_keeps_its_version(env):
    app_id, v2 = _confirmed_checklist(env)
    r = env.client.post(f"/api/ps-versions/{v2}/undo-final-confirmation")
    assert r.status_code == 200, r.text
    env.drain()
    assert _items(env, app_id) == {"ps": (v2, None), "other": (None, "2026-12-21")}


@pytest.mark.parametrize("missed, change", [
    ("否", None), ("是", "INSERT INTO requirement_change (program_requirement_id, item, old_value, new_value, synced_at, model_version) SELECT id, 'rounds', '', '2027-02-01', now(), 't' FROM program_requirement"),
    ("是", "INSERT INTO background_fact (student_id, fact_no, category, content, source, model_version) SELECT id, '1', 'experience', '实习', 'student_verbal', 't' FROM student")])
def test_restoring_an_application_tells_whether_anything_changed_while_it_was_abandoned(env, missed, change):
    pid, _ = env.program("辛项目")
    app_id = _created(env.apply(pid))
    assert env.client.post(f"/api/applications/{app_id}/abandon").status_code == 200
    if change:
        env.db.execute(change)
    assert env.client.post(f"/api/applications/{app_id}/restore").status_code == 200
    assert env.db.execute("SELECT payload FROM event WHERE event_id = 'evt.apply.application_restored'").fetchone()[0] == {"放弃期间有变化": missed}


def _scoped(env, pid_reqs, *rounds):
    """rounds：(批次, 适用申请人, 截止日期)。返回 {批次: id}。"""
    return {name: _ins(env.db, "application_round", program_requirement_id=pid_reqs[1][""], round_name=name, applicant_scope=scope, closes_on=closes)
            for name, scope, closes in rounds}


def test_the_default_round_is_chosen_among_those_open_to_the_student(env):
    made = env.program("壬项目")
    ids = _scoped(env, made, ("本地", "local", "2027-01-10"), ("非本地", "non_local", "2027-02-10"), ("不限", None, "2027-03-10"))
    app_id = _created(env.apply(made[0]))
    d = env.client.get(f"/api/applications/{app_id}").json()
    assert (d["target_round"]["round_name"], d["target_round"]["suits"]) == ("非本地", True)  # 学生为非本地
    assert {r["round_name"]: r["suits"] for r in d["rounds"]} == {"本地": False, "非本地": True, "不限": True}
    r = env.client.post(f"/api/applications/{app_id}/change-target-round", json={"target_round": ids["本地"]})
    assert r.status_code == 200 and r.json()["flags"] == ["rule.apply.round_for_applicant"]


def test_a_closed_target_offers_only_a_round_open_to_the_student(env):
    made = env.program("癸项目")
    ids = _scoped(env, made, ("已过", "non_local", "2026-12-01"), ("本地", "local", "2027-01-10"), ("不限", None, "2027-03-10"))
    d = env.client.get(f"/api/applications/{_created(env.apply(made[0], target_round=ids['已过']))}").json()
    assert (d["round_window"], d["next_round"]["round_name"]) == ("已截止", "不限")


def test_the_impact_of_another_identity_lists_what_would_change_and_changes_nothing(env):
    split, plain, done = env.program("子项目"), env.program("丑项目", rounds=[("第一批", "2027-01-15")]), env.program("寅项目", rounds=[("第一批", "2027-01-15")])
    _scoped(env, split, ("本地", "local", "2027-01-10"), ("非本地", "non_local", "2027-02-10"))
    a, b, c = (_created(env.apply(x[0])) for x in (split, plain, done))
    env.db.execute("UPDATE application SET status = 'submitted' WHERE id = %s", (c,))
    sid = env.client.get("/api/students").json()["students"][0]["id"]
    out = {x["id"]: x for x in env.client.get(f"/api/students/{sid}/applicant-type-impact?applicant_type=local").json()["applications"]}
    assert set(out) == {a, b}
    assert (out[a]["target_suits"], out[a]["suggested_round"]["round_name"]) == (False, "本地")
    assert (out[b]["target_suits"], out[b]["suggested_round"]) == (True, None)
    assert env.client.get(f"/api/applications/{a}").json()["target_round"]["round_name"] == "非本地"
