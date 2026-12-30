"""对接（模块设计 2.1、第 4 节）：同步经任务执行，用录下的浸大页面，结果只经接口读取。
两种触发方式结果一致、重复同步不重复建项、发现新项目、缺页列待核对且下次成功时解除。
差异、冲突等后置结果由基于模型的测试覆盖，不在这里手写。"""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import tasks, worker
from server.activity import ADAPTER
from server.db.migrate import migrate
from server.main import create_app, login

from .recorded import fetcher

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)  # 香港已是 12 月 21 日
R05 = "影视与新媒体制片管理文学硕士"
R06 = "传播学文学硕士"
R07 = "传媒管理社会科学硕士"
CHINESE = "中国文学、语言及文化文学硕士"


@pytest.fixture
def env(empty_db):
    migrate(empty_db)
    page = {"edit": None, "now": NOW}
    base = fetcher("hkbu")
    app = create_app(empty_db, clock=lambda: page["now"], fetch=lambda url: page["edit"](url, base(url)) if page["edit"] else base(url))
    client = login(TestClient(app), "consultant")

    def drain(limit=10_000):
        # 任务登记时间取数据库的当前时间：取任务按真实时间，业务日期仍按 NOW（固定时钟早于今天时任务不到期）
        return worker.drain(empty_db, app.state.projection, app.state.registry, lambda: max(page["now"], datetime.now(timezone.utc)), limit)

    def resync():
        with psycopg.connect(empty_db, autocommit=True) as c:  # 没有录下网页的学校还在等自动重试：当作已经失败，上一次同步才算结束
            c.execute("UPDATE task SET status = 'failed' WHERE status = 'pending'")
        assert client.post("/api/programs/resync").status_code == 200
        return drain()

    def monthly():
        with psycopg.connect(empty_db, autocommit=True) as c:
            tasks.schedule_due(c, app.state.projection, datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc))
        return drain()

    def programs():
        return {p["program_name"]: p for g in client.get("/api/programs").json()["groups"] for s in g["schools"] for p in s["programs"]}

    def detail(name):
        return client.get(f"/api/programs/{programs()[name]['id']}").json()

    return type("Env", (), {"resync": staticmethod(resync), "drain": staticmethod(drain), "monthly": staticmethod(monthly), "programs": staticmethod(programs),
                            "detail": staticmethod(detail), "page": page, "client": client, "db": empty_db})


@pytest.mark.parametrize("trigger", ["resync", "monthly"])
def test_sync_on_an_empty_knowledge_base_discovers_and_records_the_school_programs(env, trigger):
    getattr(env, trigger)()
    groups = env.client.get("/api/programs").json()["groups"]
    assert [(g["region"], [s["school_name"] for s in g["schools"]]) for g in groups] == [("中国香港", ["香港浸会大学"])]
    progs = env.programs()
    assert set(progs) == {R05, R06, R07, CHINESE}
    assert progs[R05]["season"] == "2027-09" and progs[R05]["next_deadline"] == "2027-06-07" and progs[R05]["pending"] == 0
    assert progs[CHINESE]["pending"] >= 1  # 教务处页和项目网站都没写 PS 写作要点
    r05 = env.detail(R05)["requirements"]
    assert [(q["season"], q["stream"]) for q in r05] == [("2027-09", "")]
    assert [(x["round_name"], x["closes_on"]) for x in r05[0]["rounds"]] == [("non-local", "2027-06-07"), ("local", "2027-07-23")]
    assert {s["item"]: s["verified_at"] for s in r05[0]["sources"]}["ps_word_limit"] == "2026-12-21"  # 学校所在地的日期
    assert r05[0]["obtained_by"] == "rule_parsed" and r05[0]["ps_word_limit"] == 500
    assert [m["category"] for m in r05[0]["materials"] if m["material"].startswith("Personal statement")] == ["ps"]  # Q-241
    assert [q["stream"] for q in env.detail(R06)["requirements"]] == ["Interactive Media Concentration", "不选方向"]


def test_progress_names_each_school_and_what_failed_and_a_second_sync_waits_for_the_first(env):
    get = lambda: env.client.get("/api/programs/sync").json()  # noqa: E731
    assert get() is None
    assert env.client.post("/api/programs/resync").status_code == 200
    assert get()["running"] and get()["schools"] == []
    refused = env.client.post("/api/programs/resync")
    assert (refused.status_code, refused.json()["kind"]) == (409, "running")
    env.drain(3)  # 分到各校、浸大读完项目列表
    [hkbu] = [s for s in get()["schools"] if s["school_name"] == "香港浸会大学"]
    assert get()["running"] and hkbu["listing"] and hkbu["done"] == 0
    env.drain()
    done = get()
    [hkbu] = [s for s in done["schools"] if s["school_name"] == "香港浸会大学"]
    assert hkbu == {"school_name": "香港浸会大学", "listing": False, "total": 4, "done": 4, "failed": 0, "retrying": 0}
    assert done["finished_at"] is not None or done["running"]


def test_resync_corrects_the_category_of_a_material_recorded_before_categories(env):
    """迁移前入库的材料要求都记为“其他”（Q-241）：下次同步按解析规则改正类别，不算差异。"""
    env.resync()
    with psycopg.connect(env.db, autocommit=True) as c:
        c.execute("UPDATE requirement_material SET category = 'other'")
    env.resync()
    q = env.detail(R05)["requirements"][0]
    assert [m["category"] for m in q["materials"] if m["material"].startswith("Personal statement")] == ["ps"]
    assert q["changes"] == []


def test_details_are_recorded_with_the_level_of_their_source_and_with_scores_and_copies(env):
    """补充信息入库（US-0401-AC10、AC11）：项目写了的标项目，没写的取全校的并标全校。"""
    env.resync()
    d = env.detail(CHINESE)
    q = d["requirements"][0]
    assert d["offering_unit"] == "文学及社会科学院" and q["study_mode"] and q["teaching_language"] and q["tuition_fee"].startswith("HK$")
    scope = {s["item"]: s["source_scope"] for s in q["sources"]}
    assert (scope["tuition_fee"], scope["application_fee"], scope["language_requirement"]) == ("programme", "school", "school")
    assert {x["exam"] for x in q["language_scores"]} >= {"IELTS", "TOEFL"}
    assert [m["copies"] for m in q["materials"] if m["material"] == "Confidential Reference Form"] == [2]
    assert [x["applicant_scope"] for x in env.detail(R05)["requirements"][0]["rounds"]] == ["non_local", "local"]


def test_details_new_to_programmes_already_recorded_are_filled_in_without_differences(env):
    """模型加成员以前入库的项目：第一次取到只是补上，不算官网有变化；以后变了才记。"""
    env.resync()
    with psycopg.connect(env.db, autocommit=True) as c:
        c.execute("UPDATE program_requirement SET tuition_fee = NULL, study_mode = NULL")
        c.execute("UPDATE program SET offering_unit = NULL")
        c.execute("UPDATE requirement_material SET necessity = NULL, copies = NULL")
        c.execute("DELETE FROM language_score_requirement")
        c.execute("DELETE FROM requirement_item_source WHERE item IN ('tuition_fee', 'study_mode', 'language_scores')")
    env.resync()
    d = env.detail(R05)
    q = d["requirements"][0]
    assert d["offering_unit"] and q["tuition_fee"] and q["study_mode"] and q["language_scores"] and q["changes"] == []
    env.page["edit"] = lambda url, html: html.replace("HK$", "HKD ") if "on-offer" in url else html
    env.resync()
    assert [c["item"] for c in env.detail(R05)["requirements"][0]["changes"]] == ["tuition_fee"]


def test_syncing_again_fills_in_documents_scores_and_the_source_policy_that_are_missing(env):
    """再次同步也写文书要求、最低条件和学校来源策略，不只在第一次入库时写。"""
    env.resync()
    def recorded():
        with psycopg.connect(env.db) as c:
            return [c.execute(q).fetchall() for q in ("SELECT document_name, length_limit, points FROM document_requirement ORDER BY 1, 2, 3",
                    "SELECT score_item, min_value FROM min_condition_item ORDER BY 1, 2", "SELECT priority, common_pages FROM school_source_policy")]
    before = recorded()
    assert all(before)
    with psycopg.connect(env.db, autocommit=True) as c:
        for table in ("document_requirement", "min_condition_item", "school_source_policy"):
            c.execute(f"DELETE FROM {table}")
    env.resync()
    assert recorded() == before


def test_discovered_program_uses_the_official_chinese_name_in_the_catalogue(env):
    env.resync()
    english = "Master of Arts (MA) in Chinese Literature, Language and Culture"
    assert env.detail(CHINESE)["program_name_en"] == english
    env.resync()
    assert english not in env.programs()


def test_a_programme_recorded_under_its_english_name_gets_the_simplified_chinese_one(env):
    """项目名称统一为简体中文（Q-267）：以前按英文名入库的，下次同步改过来，不另建一个，也不算官网有变化。"""
    env.resync()
    with psycopg.connect(env.db, autocommit=True) as c:
        c.execute("UPDATE program SET program_name = program_name_en, program_name_en = NULL")
    env.resync()
    assert set(env.programs()) == {R05, R06, R07, CHINESE}
    assert env.programs()[CHINESE]["program_name_en"] == "Master of Arts (MA) in Chinese Literature, Language and Culture"
    assert env.detail(CHINESE)["requirements"][0]["changes"] == []


def test_syncing_again_creates_nothing_new_and_records_no_differences(env):
    env.resync()
    first = env.programs()
    env.resync()
    assert env.programs() == first
    for name in first:
        assert all(q["changes"] == [] for q in env.detail(name)["requirements"])


def test_unreachable_page_keeps_the_value_lists_it_pending_and_next_success_clears_it(env):
    env.resync()
    before = env.detail(R07)["requirements"][0]["curriculum"]
    env.page["edit"] = lambda url, html: (_ for _ in ()).throw(TimeoutError()) if "mmgt" in url else html
    env.resync()
    q = env.detail(R07)["requirements"][0]
    assert q["curriculum"] == before and [p["item"] for p in q["pending"]] == ["curriculum"]
    env.page["edit"] = None
    env.resync()
    assert env.detail(R07)["requirements"][0]["pending"] == []


def test_math_course_tables_that_need_a_browser_are_left_for_manual_check(empty_db, tmp_path):
    """数学系课程表要浏览器渲染，学校配置声明 fetch: render；生产只用 HTTP，不取，课程列待核对（Q-251）。"""
    programmes = {
        "Master of Science (MSc) in Mathematical Finance": (
            "master-of-science-msc-in-mathematical-finance", "mfin", "Financial Mathematics"),
        "Master of Science (MSc) in Operational Research & Business Statistics": (
            "master-of-science-msc-in-operational-research-and-business-statistics", "orbs", "Actuarial Statistics"),
    }
    catalog = "https://ar.hkbu.edu.hk/tpg-admissions/programmes"
    pages = {catalog: ""}
    for name, (slug, path, course) in programmes.items():
        entry = f"{catalog}/{slug}"
        pages[catalog] += f'<a href="{entry}">{name.replace("&", "&amp;")}</a>'
        pages[entry] = """<main><div class="rte-field-row">
          <p><span class="rte-field-row__title">Year of Entry</span>2027 September</p>
        </div></main>"""
        pages[f"https://www.math.hkbu.edu.hk/{path}/course-offerings"] = f"""<main><table>
          <tr><th>Core Courses (Required Units: 15 Units)</th></tr>
          <tr><td>{course}</td><td>3</td></tr>
          <tr><th>Elective Courses (Required Units: 15 Units)</th></tr>
        </table></main>"""

    migrate(empty_db)
    fetched = []
    app = create_app(empty_db, fetch=lambda url: fetched.append(url) or pages[url], data_dir=tmp_path)
    client = login(TestClient(app), "consultant")

    def sync():
        client.post("/api/programs/resync").raise_for_status()
        worker.drain(empty_db, app.state.projection, app.state.registry, lambda: datetime.now(timezone.utc) + timedelta(minutes=1))  # 数据库时钟可能略快于本机
        return {p["id"]: client.get(f"/api/programs/{p['id']}").json()
                for g in client.get("/api/programs").json()["groups"] for s in g["schools"] for p in s["programs"]}

    first = sync()
    assert len(first) == 2
    for detail in first.values():
        _, path, course = programmes[detail["program_name_en"]]
        [requirement] = detail["requirements"]
        assert not requirement["curriculum"]
        [pending] = [x for x in requirement["pending"] if x["item"] == "curriculum"]
        assert pending["reason"] == "页面需浏览器渲染，人工核对"
        assert pending["source_page"] == f"https://www.math.hkbu.edu.hk/{path}/course-offerings"
    assert not any("course-offerings" in url for url in fetched)
    # 每次取页都留快照索引，页面落在数据盘（Q-251）
    from server import page_store as snapshots
    store = snapshots.Store(tmp_path, empty_db)
    assert {r["outcome"] for r in store.history("https://www.math.hkbu.edu.hk/mfin/course-offerings")} == {"render"}
    entry = store.history(f"{catalog}/master-of-science-msc-in-mathematical-finance")
    assert entry and all(r["outcome"] == "ok" and (tmp_path / r["path"]).is_file() for r in entry)
    assert store.history(catalog)[0]["outcome"] == "ok"




PSYCHOLOGY_URL = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-social-sciences-msocsc-in-psychology"
PSYCHOLOGY = "心理学社会科学硕士"


def _list_psychology(url, html):
    if url.endswith("/tpg-admissions/programmes"):
        link = f'<li><a href="{PSYCHOLOGY_URL}">Master of Social Sciences (MSocSc) in Psychology</a></li>'
        return html.replace("</ul>", f"{link}</ul>")
    return html


def test_one_page_discovers_and_updates_two_seasons_independently(env):
    def windows():
        return {
            q["season"]: [(r["round_name"], r["opens_on"], r["closes_on"]) for r in q["rounds"]]
            for q in env.detail(PSYCHOLOGY)["requirements"]
        }

    env.page["edit"] = _list_psychology
    env.resync()
    for req in env.detail(PSYCHOLOGY)["requirements"]:
        assert "IELTS (Academic)" in req["language_requirement"]
        assert any(item["item"] == "min_conditions" for item in req["pending"])
    assert windows() == {
        "2027-01": [("Full-time", "2026-09-01", "2026-09-30")],
        "2027-09": [("Full-time", "2026-10-01", "2027-01-31")],
    }

    def change_september(url, html):
        if url == PSYCHOLOGY_URL:
            return html.replace("31 Jan 2027", "15 Feb 2027")
        return _list_psychology(url, html)

    env.page["edit"] = change_september
    env.resync()
    assert windows() == {
        "2027-01": [("Full-time", "2026-09-01", "2026-09-30")],
        "2027-09": [("Full-time", "2026-10-01", "2027-02-15")],
    }


def test_a_missing_cutoff_only_flags_its_own_intake(env):
    env.page["edit"] = _list_psychology
    env.resync()

    def missing_september_cutoff(url, html):
        if url == PSYCHOLOGY_URL:
            return html.replace("31 Jan 2027", "To be announced")
        return _list_psychology(url, html)

    env.page["edit"] = missing_september_cutoff
    env.resync()
    reqs = {q["season"]: q for q in env.detail(PSYCHOLOGY)["requirements"]}
    assert not any(x["item"] == "rounds" for x in reqs["2027-01"]["pending"])
    assert any(x["item"] == "rounds" for x in reqs["2027-09"]["pending"])
    assert [r["closes_on"] for r in reqs["2027-09"]["rounds"]] == ["2027-01-31"]


def test_sync_adds_a_new_season_to_an_existing_program(env):
    def september_only(url, html):
        if url != PSYCHOLOGY_URL:
            return _list_psychology(url, html)
        return """<main><div class="rte-field-row">
<p><span class="rte-field-row__title">Year of Entry</span>2027 September</p>
<p><span class="rte-field-row__title">Application Start Date</span>1 Oct 2026 (2027 September Intake)</p>
<p><span class="rte-field-row__title">Application Deadline</span>31 Jan 2027 (Full-time 2027 September Intake)</p>
</div></main>"""

    env.page["edit"] = september_only
    env.resync()
    [first] = env.detail(PSYCHOLOGY)["requirements"]
    assert first["season"] == "2027-09"
    assert [r["closes_on"] for r in first["rounds"]] == ["2027-01-31"]

    env.page["edit"] = _list_psychology
    env.resync()
    reqs = {q["season"]: q for q in env.detail(PSYCHOLOGY)["requirements"]}
    assert set(reqs) == {"2027-01", "2027-09"}
    assert reqs["2027-09"]["id"] == first["id"]
    assert [r["closes_on"] for r in reqs["2027-01"]["rounds"]] == ["2026-09-30"]


def test_a_school_whose_list_page_cannot_be_read_is_reported_until_a_later_sync_succeeds(env):
    """官网列表页打不开时，顾问在工作台看到、运营在观测台看到；以后同步成功即消失（Q-256）。"""
    from datetime import timedelta

    def give_up():
        """重试的等待时间都已过：一直执行到这一批任务有结论。"""
        app = env.client.app
        for hours in range(1, 4):
            at = max(NOW, datetime.now(timezone.utc)) + timedelta(hours=hours)
            worker.drain(env.db, app.state.projection, app.state.registry, lambda: at)

    def failures():
        """录下的页面只有浸大的，另两校的列表页始终取不到，只看浸大。"""
        return [(x["title"], x["link"]) for x in env.client.get("/api/workbench-items").json()["items"]
                if x["kind"] == "act.apply.sync_official_site" and x["title"].startswith("香港浸会大学")]

    env.page["edit"] = lambda url, html: (_ for _ in ()).throw(TimeoutError())
    top = env.client.post("/api/programs/resync").json()["tasks"][0]
    give_up()
    assert failures() == [("香港浸会大学 · 项目列表", "/programs")]
    assert env.client.get(f"/api/tasks/{top}").json()["status"] == "failed"
    runs = login(TestClient(env.client.app), "operator").get("/api/runs", params={"view": "failed"}).json()["runs"]
    assert {r["activity_id"] for r in runs} == {"act.apply.sync_official_site"}

    env.page["edit"] = None
    env.client.post("/api/programs/resync")
    give_up()
    assert failures() == []


def test_a_correction_made_while_pages_are_being_fetched_is_neither_blocked_nor_overwritten(env):
    env.resync()
    q = env.detail(R05)["requirements"][0]
    page, seen = env.detail(R05)["program_page"][0], []

    def edit(url, html):
        with psycopg.connect(env.db) as c:  # 抓任何一页时都没有锁着项目
            c.execute("SELECT 1 FROM program FOR UPDATE NOWAIT")
        if url == page and not seen:
            seen.append(url)
            r = env.client.post(f"/api/requirements/{q['id']}/manual-corrections", json={"item": "ps_word_limit", "value": 450})
            assert r.status_code == 200, r.text
        return html

    env.page["edit"] = edit
    env.resync()
    after = env.detail(R05)["requirements"][0]
    assert seen and after["ps_word_limit"] == 450
    assert after["pending"] == []  # 每次都取到了
    assert [(x["official_value"], x["manual_value"]) for x in after["conflicts"]] == [("500", "450")]


def test_a_conflict_stays_on_the_workbench_until_the_consultant_gives_the_verified_value(env):
    """核实到的值与原修正值相同即确认原值，不另记一条修正；不同则按它更新修正（Q-281）。"""
    env.resync()
    q = env.detail(R05)["requirements"][0]
    assert env.client.post(f"/api/requirements/{q['id']}/manual-corrections", json={"item": "ps_word_limit", "value": 450}).status_code == 200
    env.resync()

    def conflicts():
        return [x["record"] for x in env.client.get("/api/workbench-items").json()["items"]
                if x["kind"] == "obj.apply.requirement_conflict"]

    def requirement():
        return env.detail(R05)["requirements"][0]
    first = conflicts()
    assert len(first) == 1
    empty = env.client.post(f"/api/conflicts/{first[0]}/confirm", json={})
    assert empty.status_code in (409, 422) and conflicts() == first  # 没有核实到的值，仍在待处理
    assert env.client.post(f"/api/conflicts/{first[0]}/confirm", json={"value": 450}).status_code == 200
    assert conflicts() == [] and requirement()["ps_word_limit"] == 450 and len(requirement()["manual_corrections"]) == 1

    env.page["now"] = NOW + timedelta(hours=1)
    env.resync()  # 官网仍不同：下次同步再记一条
    again = conflicts()
    assert len(again) == 1 and again != first
    assert env.client.post(f"/api/conflicts/{again[0]}/confirm", json={"value": 500}).status_code == 200
    assert conflicts() == [] and requirement()["ps_word_limit"] == 500 and len(requirement()["manual_corrections"]) == 2
    assert len(requirement()["conflicts"]) == 2  # 冲突记录保留


def test_one_round_of_sync_fetches_each_page_once_and_the_next_round_fetches_again(env):
    env.resync()
    seen = []
    env.page["edit"] = lambda url, html: seen.append(url) or html
    env.resync()
    first = list(seen)
    assert first and len(first) == len(set(first))
    env.resync()
    assert sorted(seen[len(first):]) == sorted(first)


def test_a_score_the_site_no_longer_asks_for_is_removed_and_recorded_once(env):
    """解析规则读出的最低条件少了一项（浸大的规则两项分数一起读，页面上造不出来，在扩展点处去掉一项）。"""
    from server.program_knowledge.site import SITE_PARSER
    env.resync()
    reg = env.client.app.state.registry
    real = reg.extension(SITE_PARSER)

    def fewer(inputs):
        out = real(inputs)
        return {**out, "最低申请条件项": [c for c in out["最低申请条件项"] if c["成绩项"] != "雅思总分"]}

    reg.provides(SITE_PARSER, ADAPTER)(fewer)
    for _ in range(2):  # 第二次不再有变化：已经移除
        env.resync()
    changes = [(c["old_value"], c["new_value"]) for c in env.detail(R05)["requirements"][0]["changes"] if c["item"] == "min_conditions:雅思总分"]
    assert len(changes) == 1 and changes[0][0] and not changes[0][1]


def test_a_change_tells_which_requirements_changed_and_the_first_record_tells_none(env):
    env.resync()
    env.page["edit"] = lambda url, html: html.replace("HK$", "HKD ") if "on-offer" in url else html
    env.resync()
    with psycopg.connect(env.db) as c:
        payloads = [r[0] for r in c.execute("SELECT payload FROM event WHERE event_id = 'evt.apply.requirement_changed'")]
    assert {} in payloads and [x for x in payloads if x and x != {"要求项": ["tuition_fee"]}] == []
    assert {"要求项": ["tuition_fee"]} in payloads


def test_school_short_names_come_from_the_school_configuration_and_follow_it(env):
    env.resync()
    with psycopg.connect(env.db, autocommit=True) as c:
        names = "SELECT short_names FROM school"
        assert c.execute(names).fetchone()[0] == ["浸大", "HKBU"]
        c.execute("UPDATE school SET short_names = NULL")
        env.resync()
        assert c.execute(names).fetchone()[0] == ["浸大", "HKBU"]
