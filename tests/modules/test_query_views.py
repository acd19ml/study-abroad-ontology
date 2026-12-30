"""预定义查询给大模型的一面（agent-tools.md 第 4、5、7 节）：每个查询的正常、没有找到、参数错误、超出数据范围。"""
import json
import re
from datetime import date, datetime, timezone

import psycopg
import pytest

from server import auth
from server.shapes import mismatches
from server.views import shown

from .test_chains import env  # noqa: F401
from .test_ps import NOW, _ins

LIMIT = {"ps_limit_certainty": "found", "ps_word_limit": 500}
ANY_ID = "00000000-0000-0000-0000-000000000009"


@pytest.fixture
def ask(env):  # noqa: F811
    q = env.app.state.query
    with psycopg.connect(env.db_url, autocommit=True) as db:
        uid = str(db.execute("SELECT id FROM app_user WHERE 'consultant' = ANY(roles)").fetchone()[0])
        other = str(auth.create_user(db, "second", "consultant", "pw-second-local"))

        def call(name, user=uid, **args):
            out = q.answer(name, args, auth.Subject(user, "x", ("consultant",)), db)
            _check(q.catalogue()[name], out)
            return out
        call.db, call.other = db, other
        yield call


def _check(view, out):
    """统一结构：只有这些字段；数据中只有登记过的返回内容。"""
    assert set(out) <= {"状态", "数据", "共", "已列出", "使用的条件", "可用的筛选", "错误", "候选", "目录", "说明"}
    if out["状态"] == "正常":
        rows = [r for r in out["数据"].get("列表", [])]
        said = {k for r in rows for k in r} | {k for k in out["数据"] if k != "列表"} if rows else set(out["数据"])
        assert said <= set(view.returns), said - set(view.returns)
    json.dumps(out, default=str)


def test_a_student_is_found_by_name_and_shows_the_same_next_step_as_the_page(env, ask):  # noqa: F811
    aid, _, pid = env.application(**LIMIT)
    [row] = ask("申请列表", 学生="虚构学生")["数据"]["列表"]
    page = env.get("/applications")["applications"][0]
    assert row["申请"]["id"] == aid and row["项目"] == {"类型": "申请项目", "id": pid, "名称": "香港浸会大学 · 虚构项目"}
    assert (row["状态"], row["下一步"], row.get("剩余天数")) == ("准备中", page["next"]["text"], page["days_left"])
    detail = ask("学生详情", 学生="虚构学生")["数据"]
    assert row["达标判断"] == "未知" == page["eligibility"]
    assert detail["申请"] == [{k: v for k, v in row.items()}] and detail["学业状态"] == "本科在读"
    assert ask("申请列表", 学生="没有这个人") == {"状态": "没有找到", "使用的条件": {"学生": "没有这个人"}}
    assert ask("学生详情")["错误"] == [{"参数": "学生", "原因": "没有填写"}]


def test_several_students_with_the_same_name_are_offered_instead_of_picking_one(env, ask):  # noqa: F811
    env.application(name="甲")
    env.application(name="乙")
    out = ask("学生详情", 学生="虚构学生")
    assert out["状态"] == "多个候选" and len(out["候选"]) == 2 and all(x["类型"] == "学生" and x["名称"] for x in out["候选"])


def test_students_of_the_same_name_are_told_apart_the_same_way_on_pages_and_in_answers(env, ask):  # noqa: F811
    aid, _, _ = env.application()
    first = env.get("/students")["students"][0]
    env.post("/students", {"name": first["name"], "study_status": "graduated", "distinction": "浙大新闻"})
    shown = f"{first['name']}（{first['created_on']} 建档）"
    assert env.get(f"/applications/{aid}")["student_name"] == shown == env.get("/applications?unsubmitted=true")["applications"][0]["student_name"]
    out = ask("学生详情", 学生=first["name"])
    assert out["状态"] == "多个候选" and {x["名称"] for x in out["候选"]} == {shown, f"{first['name']}（浙大新闻）"}
    assert ask("学生详情", 学生=f"{first['name']}（浙大新闻）")["数据"]["学业状态"] == "已毕业"  # 照候选的名称再问，找到唯一的一位
    [row] = ask("申请列表", 学生=shown)["数据"]["列表"]
    assert row["学生"]["名称"] == shown and row["申请"]["名称"].startswith(shown)


def test_a_wrong_filter_value_gives_the_choices_and_no_rows(env, ask):  # noqa: F811
    env.application()
    out = ask("申请列表", 状态="进行中")
    assert out["错误"] == [{"参数": "状态", "原因": "没有取值“进行中”", "可选值": ["准备中", "已递交", "已放弃"]}] and "数据" not in out
    assert ask("项目列表", 学校="没有这所")["错误"][0]["可选值"] == ["香港浸会大学"]
    assert ask("项目列表", 城市="香港")["错误"][0]["原因"] == "没有这个参数"
    assert ask("申请列表", 排序="PS 准备顺序")["错误"][0]["参数"] == "学生"
    assert ask("项目列表", 名称="没有这个项目")["状态"] == "没有找到"


def test_what_belongs_to_another_consultant_looks_exactly_like_what_does_not_exist(env, ask):  # noqa: F811
    aid, _, _ = env.application(**LIMIT)
    vid = env.draft(aid)
    sid = env.get("/students")["students"][0]["id"]
    for name, key, pk in (("申请详情", "申请", aid), ("申请的 PS", "申请", aid), ("PS 版本详情", "版本", vid), ("学生详情", "学生", sid), ("申请列表", "学生", sid)):
        assert ask(name, **{key: pk})["状态"] == "正常"
        theirs, none = ask(name, ask.other, **{key: pk}), ask(name, ask.other, **{key: ANY_ID})
        assert theirs["状态"] == "没有找到" and json.dumps(theirs).replace(pk, ANY_ID) == json.dumps(none)
    assert ask("学生详情", ask.other, 学生="虚构学生")["状态"] == ask("工作台待办", ask.other)["状态"] == "没有找到"


def test_an_application_says_what_can_be_done_now_and_what_is_missing(env, ask):  # noqa: F811
    aid, _, _ = env.application(**LIMIT)
    acts = {x["名称"]: x for x in ask("申请详情", 申请=aid)["数据"]["活动判断"]}
    submit = next(x for x in acts.values() if x["编号"] == "act.apply.record_submitted")
    assert submit["判定"] == "拒绝" and (submit.get("不满足的条件") or submit.get("命中的规则"))
    assert next(x for x in acts.values() if x["编号"] == "act.apply.abandon_application")["判定"] in ("允许", "需要补充信息")


def test_an_application_says_whether_the_materials_are_final(env, ask):  # noqa: F811
    """没有给出时，大模型会把其他材料的“最终版本”为空当成没有定稿（工单 55）。"""
    aid, _, _ = env.application(**LIMIT)
    d = ask("申请详情", 申请=aid)["数据"]
    assert (d["其他材料已定稿"], d["材料已全部定稿"]) == ("否", "否")
    env.post(f"/applications/{aid}/mark-other-materials-final")
    d = ask("申请详情", 申请=aid)["数据"]
    assert (d["其他材料已定稿"], d["材料已全部定稿"]) == ("是", "否")  # PS 还没有定稿
    with psycopg.connect(env.db_url, autocommit=True) as db:
        rid = db.execute("SELECT id FROM program_requirement").fetchone()[0]
        _ins(db, "requirement_material", program_requirement_id=rid, material="CV", category="other")
    env.post(f"/ps-versions/{env.draft(aid)}/record-final-confirmation")
    env.post(f"/applications/{aid}/send-checklist")
    d = ask("申请详情", 申请=aid)["数据"]
    assert d["材料已全部定稿"] == "是"
    [submit] = [x for x in d["活动判断"] if x["编号"] == "act.apply.record_submitted"]
    assert submit["不满足的条件"] == ["每个 申请材料清单.清单项 都满足（清单项.确认日期 已录入）：2 个中有 2 个不满足"]
    assert {i["材料"]: "最终版本" in i for i in d["材料清单"]} == {"PS": True, "CV": False}  # 其他材料没有版本，不写成空


def _blanks(x, at=""):
    if isinstance(x, dict):
        return [b for k, v in x.items() for b in _blanks(v, f"{at}.{k}")]
    if isinstance(x, list):
        return [b for v in x for b in _blanks(v, at)]
    return [at] if x is None or x == "" else []


def test_a_missing_value_says_it_is_not_filled_in_and_never_comes_as_null(env, ask):  # noqa: F811
    """都写成空时，大模型会把“还没填写”和“不适用”弄混（语义消费标准，问题 2）。"""
    aid, rid, pid = env.application(**LIMIT)
    vid = env.draft(aid)
    outs = {"项目详情": ask("项目详情", 项目=pid, 内容=["费用", "语言要求", "申请批次", "项目概况"]), "项目列表": ask("项目列表"),
            "申请详情": ask("申请详情", 申请=aid), "申请列表": ask("申请列表"), "学生详情": ask("学生详情", 学生="虚构学生"),
            "申请的 PS": ask("申请的 PS", 申请=aid), "PS 版本详情": ask("PS 版本详情", 版本=vid), "工作台待办": ask("工作台待办")}
    assert {name: b for name, out in outs.items() if (b := _blanks(out))} == {}
    [branch] = outs["项目详情"]["数据"]["按分支"]
    assert branch["费用"]["学费"] == "未填写" and "分支" not in branch  # 没有分支的项目不返回“分支”
    menu = {x["内容"]: x["有内容"] for x in ask("项目详情", 项目=pid)["数据"]["目录"]}
    assert menu["费用"] == "否"  # 只有“未填写”的不算有内容


def test_drafts_and_a_draft_give_their_check_and_the_body_only_when_asked(env, ask):  # noqa: F811
    aid, _, _ = env.application(**LIMIT | {"ps_word_limit": 3})
    vid = env.draft(aid)
    [v] = ask("申请的 PS", 申请=aid)["数据"]["版本"]
    assert (v["版本"]["id"], v["版本号"], v["状态"], v["是否当前版本"]) == (vid, 1, "检查不合格", "是")
    d = ask("PS 版本详情", 版本=vid)["数据"]
    assert d["是否超长"]["结果"] == "是" and d["是否超长"]["依据"]["项目要求.PS 词数上限"] == 3 and "正文" not in d
    assert len(ask("PS 版本详情", 版本=vid, 含正文=True)["数据"]["正文"].split()) == 6
    [item] = ask("工作台待办")["数据"]["列表"]
    assert (item["类别"], item["对象"]["id"]) == ("检查不合格", vid) and "超出上限" in item["说明"]
    assert "虚构项目" in item["对象"]["名称"] and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", item["发生时间"])


def test_values_read_like_the_page_shows_them():
    at = datetime(2026, 12, 23, 20, 15, tzinfo=timezone.utc)
    assert shown({"甲": True, "乙": [False, at, "2026-12-23T20:15:17.02+00:00"], "丙": date(2026, 1, 2), "丁": "2026-12-23", "戊": 1, "己": None, "庚": [{"辛": None}]}) == {
        "甲": "是", "乙": ["否", "2026-12-24 04:15", "2026-12-24 04:15"], "丙": "2026-01-02", "丁": "2026-12-23", "戊": 1, "庚": [{}]}  # 不适用的项不返回


def test_a_program_gives_its_contents_first_then_the_asked_parts_with_sources(env, ask):  # noqa: F811
    _, rid, pid = env.application(pending=["ps_word_limit"], language_requirement="须达到以下任一", tuition_fee="HK$ 1")
    _ins(ask.db, "language_score_requirement", program_requirement_id=rid, exam="雅思", min_score="6.5")
    for item in ("language_requirement", "language_scores:雅思"):
        _ins(ask.db, "requirement_item_source", program_requirement_id=rid, item=item, source_page="https://example.test/e", source_scope="school", verified_at=NOW)
    out = ask("项目详情", 项目="虚构项目")["数据"]
    assert {x["内容"]: (x["有内容"], x["待核对"]) for x in out["目录"]}["语言要求"] == ("是", "否")
    assert {x["内容"]: x["待核对"] for x in out["目录"]}["PS 要求"] == "是" and "按分支" not in out
    [branch] = ask("项目详情", 项目=pid, 内容=["语言要求", "PS 要求"])["数据"]["按分支"]
    lang = branch["语言要求"]
    assert lang["各考试"][0]["最低分"] == "6.5" and "待核对原因" not in lang and len(lang["出处"]) == 1
    assert lang["出处"][0]["来源页面"] == "https://example.test/e" and len(lang["出处"][0]["要求项"]) == 2
    assert branch["PS 要求"]["待核对原因"] == [{"要求项": "PS 词数上限", "原因": "教务处项目页没写", "原因类别": "官网没写或不明确"}]
    assert ask("项目详情", 项目=pid, 申请季="2020-09")["错误"][0]["可选值"] == ["2027-09"]


def test_fees_say_which_applicants_they_are_for(env, ask):  # noqa: F811
    _, _, pid = env.application(tuition_fee="Local: HK$1 Non-local: HK$2", application_fee="HK$3")
    part = ask("项目详情", 项目=pid, 内容=["费用"])["数据"]["按分支"][0]["费用"]
    assert part["学费"] == "Local: HK$1 Non-local: HK$2"
    assert part["按申请人身份"] == [{"要求项": "学费", "适用申请人": "本地申请人", "内容": "HK$1"}, {"要求项": "学费", "适用申请人": "非本地申请人", "内容": "HK$2"},
                               {"要求项": "申请费", "适用申请人": "不限", "内容": "整项"}]


def test_a_long_list_tells_the_total_and_how_to_narrow_it(env, ask):  # noqa: F811
    school = ask.db.execute("SELECT id FROM school").fetchone()[0]
    for i in range(25):
        _ins(ask.db, "program", school_id=school, program_name=f"项目{i}", program_page=[])
    out = ask("项目列表")
    assert (out["共"], out["已列出"], len(out["数据"]["列表"])) == (25, 20, 20) and "名称" in out["可用的筛选"]
    assert ask("项目列表", 名称="项目24")["共"] == 1 == ask("项目列表", 学校="香港浸会大学", 名称="项目24")["共"]


def test_too_much_in_one_answer_gives_the_contents_instead_of_cutting_it_off(env, ask, monkeypatch):  # noqa: F811
    from server import views
    _, _, pid = env.application(career_prospects="很长" * 200, tuition_fee="HK$ 1")
    monkeypatch.setattr(views, "SIZE_LIMIT", 500)
    out = ask("项目详情", 项目=pid, 内容=["项目概况", "费用"])
    assert out["状态"] == "内容过长" and {x["内容"] for x in out["目录"]} == {"项目概况", "费用"} and "数据" not in out


def test_ranking_follows_the_rule_or_says_why_it_cannot(env, ask):  # noqa: F811
    aid, _, _ = env.application()
    r = ask("申请列表", 学生="虚构学生", 排序="PS 准备顺序")["数据"]["排序结果"]
    assert r["结果"] == "未定义" and r["原因"]


def test_components_carry_what_the_page_shows_and_a_summary_for_the_model(env, ask):  # noqa: F811
    aid, _, pid = env.application(**LIMIT)
    ctx = env.app.state.query.context(auth.Subject(str(ask.db.execute("SELECT id FROM app_user WHERE 'consultant' = ANY(roles)").fetchone()[0]), "", ("consultant",)), ask.db)
    shown = {n: c.fn(ctx, a) for (n, c), a in zip(env.app.state.query.components().items(), ({"id": pid, "内容": ["PS 要求"]}, {"筛选": {"学校": "香港浸会大学"}}, {"id": aid}))}
    page = env.get("/applications?unsubmitted=true")["applications"][0]
    data, said = shown["申请"]
    assert json.loads(json.dumps(data, default=str)) == page and page["next"]["text"] in said
    data, said = shown["项目要求"]
    assert data["id"] == pid and data["requirements"][0]["ps_word_limit"] == 500 and [s["name"] for s in data["sections"]] == ["PS 要求"]
    data, said = shown["项目列表"]
    assert data["total"] == 1 and data["filters"] == {"school": "香港浸会大学"} and "1 个项目" in said


def test_the_query_interfaces_answer_what_their_documentation_says(env):  # noqa: F811
    """8 个查询接口的返回与 OpenAPI 中的说明逐项一致，字段名称是模型中的名称。"""
    doc = env.app.openapi()["paths"]

    def answers(path, pattern):
        shape = doc[pattern]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        out = env.get(path)
        assert mismatches(shape, out) == [], path
        return shape, out

    aid, rid, pid = env.application(pending=["ps_points"], **LIMIT)
    db = psycopg.connect(env.db_url, autocommit=True)
    _ins(db, "application_round", program_requirement_id=rid, round_name="第 1 批", closes_on="2026-01-31")
    _ins(db, "application_round", program_requirement_id=rid, round_name="第 2 批", closes_on="2027-01-31", rolling="yes")
    _ins(db, "min_condition_item", program_requirement_id=rid, score_item="GPA", min_value=3.5)
    _ins(db, "requirement_material", program_requirement_id=rid, material="CV", category="other")
    _ins(db, "language_score_requirement", program_requirement_id=rid, exam="IELTS", min_score="6.5")
    _ins(db, "document_requirement", program_requirement_id=rid, document_name="CV")
    _ins(db, "requirement_item_source", program_requirement_id=rid, item="rounds", source_page="https://example.test/p")
    _ins(db, "requirement_change", program_requirement_id=rid, item="ps_points", old_value="", new_value="x", synced_at=NOW.replace(year=2030))
    db.execute("UPDATE application SET target_round_id = (SELECT id FROM application_round WHERE round_name = '第 1 批')")
    env.correct(rid, 5)
    vid = env.draft(aid)
    env.correct(rid, 600)
    sid = env.get("/students")["students"][0]["id"]
    fact = env.post(f"/students/{sid}/background-facts", {"category": "experience", "content": "x", "source": "student_verbal"}).json()["written"]["background_fact"][0]
    env.post(f"/background-facts/{fact}/corrections", {"content": "y"})
    paths = [("/programs", "/api/programs"), (f"/programs/{pid}", "/api/programs/{id}"), (f"/students/{sid}", "/api/students/{id}"),
             ("/applications", "/api/applications"), (f"/applications/{aid}", "/api/applications/{id}"), (f"/applications/{aid}/ps", "/api/applications/{id}/ps"),
             (f"/ps-versions/{vid}", "/api/ps-versions/{id}"), ("/workbench-items", "/api/workbench-items")]
    for path, pattern in paths:
        answers(path, pattern)
    env.post(f"/ps-versions/{vid}/record-final-confirmation")
    env.post(f"/applications/{aid}/mark-other-materials-final")
    env.post(f"/applications/{aid}/send-checklist")
    for path, pattern in paths:
        shape, out = answers(path, pattern)
        if pattern == "/api/applications/{id}":
            assert out["checklist"] and out["next_round"] and out["requirement_changes"]
            assert shape["properties"]["status"]["title"] == "状态" and "准备中" in shape["properties"]["status"]["description"]
    db.close()


def test_a_student_and_a_draft_also_say_what_can_be_done_now(env, ask):  # noqa: F811
    aid, _, _ = env.application(**LIMIT)
    vid, sid = env.draft(aid), env.get("/students")["students"][0]["id"]
    acts = {x["编号"]: x for x in ask("学生详情", 学生=sid)["数据"]["活动判断"]}
    record = acts["act.apply.record_background_fact"]
    assert record["判定"] == "允许" and "rule.apply.score_needs_file" in [x["编号"] for x in record["提交时检查"]]
    assert "act.apply.create_student" not in acts  # 已经建好的学生不再新建
    assert "提交时检查" not in acts["act.apply.correct_student"]  # 这个活动不填同名时的区分说明
    versions = {x["编号"]: x for x in ask("PS 版本详情", 版本=vid)["数据"]["活动判断"]}
    confirm = versions["act.apply.record_final_confirmation"]
    assert confirm["判定"] in ("允许", "拒绝") and "提交时检查" not in confirm
    assert ask("学生详情", ask.other, 学生=sid)["状态"] == "没有找到"
