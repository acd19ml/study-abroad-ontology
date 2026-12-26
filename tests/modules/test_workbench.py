"""工作台事项（工单 14 第 1 段；画板“R1 工作台”）：只经接口操作和读取。"""
from .test_chains import env  # noqa: F401
from .test_ps import SIX_WORDS

LIMIT = {"ps_limit_certainty": "found", "ps_word_limit": 500}


def _items(env, category=None):
    r = env.get("/workbench-items")
    assert r["missing_sources"] == []
    return [x for x in r["items"] if category in (None, x["category"])]


def _final(env, aid, body=SIX_WORDS):
    vid = env.draft(aid, body)
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    return vid


def test_a_sent_checklist_is_listed_with_what_the_client_has_not_confirmed(env):  # noqa: F811
    aid, _, _ = env.application(**LIMIT)
    _final(env, aid)
    env.post(f"/applications/{aid}/mark-other-materials-final")
    assert _items(env, "checklist_unconfirmed") == []
    env.post(f"/applications/{aid}/send-checklist")
    [x] = _items(env, "checklist_unconfirmed")
    assert (x["title"], x["link"], x["data"]) == ("虚构学生 · 香港浸会大学 虚构项目", f"/applications/{aid}", {"waiting": ["PS"]})
    env.draft(aid)  # 出了新稿：清单里的 PS 要先等学生定稿，这时不是在等客户确认清单
    assert _items(env, "checklist_unconfirmed") == []


def test_the_current_draft_is_listed_as_failing_then_as_waiting_for_the_student_then_not_at_all(env):  # noqa: F811
    aid, _, _ = env.application(**LIMIT | {"ps_word_limit": 3})
    env.draft(aid)
    [x] = _items(env, "check_failed")
    assert x["link"] == f"/applications/{aid}/ps" and x["title"] == "虚构学生 · 香港浸会大学 虚构项目"
    assert (x["data"]["version_no"], x["data"]["origin"], x["data"]["word_count"]) == (1, "manual_upload", 6)
    assert x["data"]["basis"]["项目要求.PS 词数上限"] == 3
    vid = env.draft(aid, "two words")
    assert _items(env, "check_failed") == []
    [x] = _items(env, "awaiting_final")
    assert (x["data"]["version_no"], x["data"]["reviewed"]) == (2, False)
    env.post(f"/ps-versions/{vid}/record-student-review")
    assert _items(env, "awaiting_final")[0]["data"]["reviewed"] is True
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    assert _items(env, "awaiting_final") == []


def test_a_final_confirmation_lost_to_a_lower_limit_is_told_apart_from_an_ordinary_failure(env):  # noqa: F811
    aid, rid, _ = env.application(**LIMIT)
    _final(env, aid)
    env.correct(rid, 3)
    assert [x["data"]["version_no"] for x in _items(env, "final_voided")] == [1] and _items(env, "check_failed") == []


def test_a_draft_whose_confirmation_was_undone_by_hand_fails_as_an_ordinary_failure(env):  # noqa: F811
    aid, rid, _ = env.application(**LIMIT)
    vid = _final(env, aid)
    env.post(f"/ps-versions/{vid}/undo-final-confirmation")
    env.correct(rid, 3)
    assert _items(env, "final_voided") == [] and len(_items(env, "check_failed")) == 1


def test_an_abandoned_application_leaves_the_workbench(env):  # noqa: F811
    aid, _, _ = env.application(**LIMIT | {"ps_word_limit": 3})
    env.draft(aid)
    env.post(f"/applications/{aid}/abandon")
    assert _items(env) == []


def test_a_pending_requirement_says_whether_to_look_in_the_application_system_or_on_the_site(env):  # noqa: F811
    aid, rid, _ = env.application(pending=["curriculum", "rounds", "tuition_fee"])
    from .test_ps import NOW, _ins
    import psycopg
    with psycopg.connect(env.db_url, autocommit=True) as db:
        _ins(db, "pending_requirement_item", program_requirement_id=rid, item="ps_word_limit",
             reason="教务处项目页没写，请在网申系统核实", cause="unclear", source_page="https://example.test/p", found_at=NOW)
    pages = {x["item"]: x["data"]["page"] for x in _items(env, "requirement_pending")}
    assert pages == {"rounds": None, "ps_word_limit": "https://example.test/p"}
    assert {x["item"]: x["data"]["where"] for x in _items(env, "requirement_pending")} == {
        "rounds": "site", "ps_word_limit": "portal"}  # 课程、学费只在项目详情中显示（Q-266）
    fact = {}  # 问 AI 按同一口径算，结果与工作台一致
    from server import rules
    with psycopg.connect(env.db_url) as db:
        for pk, item in db.execute("SELECT id, item FROM pending_requirement_item").fetchall():
            fact[item] = rules.fact(env.projection, "fact.apply.pending_needs_consultant", ("待核对项", pk), db).value
    assert {k for k, v in fact.items() if v == "是"} == {"rounds", "ps_word_limit"}
    env.post(f"/applications/{aid}/abandon")
    assert _items(env, "requirement_pending") == []


def test_pending_items_of_a_programme_nobody_applies_to_stay_out_of_the_workbench(env):  # noqa: F811
    import psycopg
    from .test_ps import NOW, _ins
    with psycopg.connect(env.db_url, autocommit=True) as db:
        _, _, pid = env.application()
        rid = _ins(db, "program_requirement", program_id=pid, season="2028-09", stream="", ps_submission="upload", obtained_by="rule_parsed")
        _ins(db, "pending_requirement_item", program_requirement_id=rid, item="rounds", reason="项目页没写", cause="unclear", found_at=NOW)
    assert _items(env, "requirement_pending") == []


def test_pending_items_go_to_whoever_can_settle_them(env):  # noqa: F811
    """顾问只看到要对照官网判断的；其余的给运营，同一学校的同一原因合为一行（US-0402-AC8）。"""
    import psycopg
    from fastapi.testclient import TestClient
    from server.main import login
    from .test_ps import NOW, _ins
    with psycopg.connect(env.db_url, autocommit=True) as db:
        for name in ("甲项目", "乙项目"):
            _, rid, _ = env.application(name=name)
            for item, reason, cause, page in (("rounds", "暂时取不到", "unreadable", f"https://example.test/{name}"), ("materials", "暂时取不到", "unreadable", f"https://example.test/{name}"),
                                              ("ps_word_limit", "按页数写篇幅", "not_modeled", "https://example.test/all"), ("ps_points", "没写要点", "unclear", None)):
                _ins(db, "pending_requirement_item", program_requirement_id=rid, item=item, reason=reason, cause=cause, source_page=page, found_at=NOW)
    assert {x["item"] for x in _items(env, "requirement_pending")} == {"ps_points"}
    a, b = login(TestClient(env.app), "operator").get("/api/pending-causes").json()["causes"]
    assert (a["cause"], a["reason"], a["items"], a["page"]) == ("unreadable", "暂时取不到", ["materials", "rounds"], None)
    assert sorted(x["program_name"] for x in a["programs"]) == ["虚构项目乙项目", "虚构项目甲项目"] and {x["page"] for x in a["programs"]} == {"https://example.test/甲项目", "https://example.test/乙项目"}
    assert (b["cause"], b["items"], b["page"], len(b["programs"])) == ("not_modeled", ["ps_word_limit"], "https://example.test/all", 2)
    assert a["school_name"] == b["school_name"]


def _change(env, rid, item, days):
    """同步写下的一条差异记录，时间为现在起的第几天。"""
    import psycopg
    with psycopg.connect(env.db_url, autocommit=True) as db:
        db.execute("INSERT INTO requirement_change (program_requirement_id, item, old_value, new_value, synced_at, model_version)"
                   " VALUES (%s, %s, '旧', '新', now() + make_interval(days => %s), 'test')", (rid, item, days))


def test_changes_after_the_application_was_made_are_listed_once_per_application_until_acknowledged(env):  # noqa: F811
    aid, rid, _ = env.application()
    _change(env, rid, "curriculum", -1)  # 建立申请之前的
    assert _items(env, "requirement_changed") == []
    _change(env, rid, "ps_word_limit", 1)
    _change(env, rid, "rounds", 2)
    [x] = _items(env, "requirement_changed")
    assert x["title"] == "虚构学生 · 香港浸会大学 虚构项目" and x["record"] == aid
    assert [(c["item"], c["old_value"], c["new_value"]) for c in x["data"]["changes"]] == [("rounds", "旧", "新"), ("ps_word_limit", "旧", "新")]
    _change(env, rid, "materials", 3)  # 顾问看的时候又同步出来的
    env.post(f"/applications/{aid}/acknowledge-requirement-changes", {"seen_until": x["at"]})
    assert [c["item"] for x in _items(env, "requirement_changed") for c in x["data"]["changes"]] == ["materials"]
    env.post(f"/applications/{aid}/abandon")
    assert _items(env, "requirement_changed") == []


ACTIVE = "/applications?unsubmitted=true&mine=true&order=closing"  # 工作台的“进行中的申请”


def _row(env, aid):
    return next(a for a in env.get(ACTIVE)["applications"] if a["id"] == aid)


def test_the_next_step_follows_the_application_from_first_draft_to_submission(env):  # noqa: F811
    aid, rid, _ = env.application()

    def step():
        a = _row(env, aid)
        assert env.get(f"/applications/{aid}/ps")["next"] == a["next"]  # 稿件页与工作台同一个下一步
        return a["next"]["text"], (a["draft"] or {}).get("version_no")
    assert step() == ("先补充项目要求", None)
    env.correct(rid, 5)
    assert step() == ("上传第 1 稿", None)
    env.draft(aid)
    assert step() == ("等学生压缩后上传", 1)
    vid = env.draft(aid, "two words")
    assert step() == ("请学生核对，核对后记下", 2)
    env.post(f"/ps-versions/{vid}/record-student-review")
    assert step() == ("学生说定稿后记下", 2)
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    assert step() == ("确认其他材料已定稿", 2)
    env.post(f"/applications/{aid}/mark-other-materials-final")
    assert step() == ("发出申请材料清单", 2)
    env.post(f"/applications/{aid}/send-checklist")
    assert _row(env, aid)["next"] == {"text": "记录客户确认（还差 1 项）", "object": "obj.apply.application", "id": aid, "part": None}
    env.post(f"/applications/{aid}/checklist-confirmations")
    assert step() == ("记录已递交", 2)
    env.post(f"/applications/{aid}/record-submitted")
    assert env.get(ACTIVE)["applications"] == []
    assert env.get(f"/applications/{aid}/ps")["next"] is None


def test_active_applications_come_in_the_order_their_target_round_closes(env):  # noqa: F811
    import psycopg
    made = {}
    with psycopg.connect(env.db_url, autocommit=True) as db:
        for name, rounds in {"滚动": [(None, "yes")], "晚": [("2027-01-15", None)], "已截止": [("2026-12-10", None), ("2027-01-31", None)]}.items():
            aid, rid, pid = env.application(name=name)
            ids = [db.execute("INSERT INTO application_round (program_requirement_id, round_name, closes_on, rolling, model_version)"
                              " VALUES (%s, %s, %s, %s, 'test') RETURNING id", (rid, f"第{n}批", d, r)).fetchone()[0]
                   for n, (d, r) in enumerate(rounds, 1)]
            env.post(f"/applications/{aid}/change-target-round", {"target_round": str(ids[0])})
            made[aid] = name
    rows = env.get(ACTIVE)["applications"]
    assert [made[a["id"]] for a in rows] == ["已截止", "晚", "滚动"]
    assert [a["round_window"] for a in rows] == ["已截止", "开放中", "滚动录取"]
    assert rows[0]["next_round"]["closes_on"] == "2027-01-31" and rows[1]["next_round"] is None
    assert rows[1]["days_left"] == 25  # 香港的 12 月 21 日起算
