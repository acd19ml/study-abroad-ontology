"""AI 抽取项目要求（模块设计 2.4，Q-266、Q-270）：引文由程序核对，对不上的不采用；项目没写的用全校的；
两校的同步链用假模型和虚构页面。大模型抽得准不准不在这里测，由实网样例核对。"""
import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login
from server.program_knowledge import extracted, site

A, B = "https://a.test/p", "https://a.test/p/admission"
PAGES = [(A, "Tuition Fee\nHK$180,000 for the whole programme\nPersonal statement of no more than 800 words\nIELTS overall 6.5"),
         (B, "2027/28 intake\nMain round: 1 March 2027 (Non-local)\n截止日期：2027年1月15日\nTranscript is required")]


def checked(raw, pages=PAGES, seasons=("2027-09",)):
    return extracted.check(raw, pages, list(seasons))


def q(text, page="P1"):
    return {"page": page, "quote": text}


def test_a_value_is_the_quoted_text_and_is_kept_with_its_page():
    out = checked({"items": [{"item": "tuition_fee", "quotes": [q("HK$180,000  for the whole\nprogramme")]}]})
    assert out.values["tuition_fee"] == "HK$180,000  for the whole\nprogramme"  # 空白与换行不影响核对
    assert out.sources["tuition_fee"] == A and out.quotes["tuition_fee"]


def test_a_quote_that_is_not_on_any_page_is_not_used_and_the_item_waits_for_checking():
    out = checked({"items": [{"item": "tuition_fee", "quotes": [q("HK$200,000 for the whole programme")]}]})
    assert "tuition_fee" not in out.values and out.pending["tuition_fee"] == (extracted.UNSUPPORTED, A, site.UNCLEAR)


def test_a_quote_attributed_to_the_wrong_page_gets_the_page_it_is_really_on():
    out = checked({"items": [{"item": "tuition_fee", "quotes": [q("HK$180,000", "P2")]}]})
    assert out.sources["tuition_fee"] == A


@pytest.mark.parametrize("row,kept", [
    ({"closes_on": "2027-03-01", **q("Main round: 1 March 2027 (Non-local)", "P2")}, True),
    ({"closes_on": "2027-01-15", **q("截止日期：2027年1月15日", "P2")}, True),
    ({"closes_on": "2027-04-01", **q("Main round: 1 March 2027 (Non-local)", "P2")}, False),   # 月份与引文不符
    ({"closes_on": "2028-03-01", **q("Main round: 1 March 2027 (Non-local)", "P2")}, False),   # 年份页面上没有
    ({"closes_on": "2027-02-30", **q("Main round: 1 March 2027 (Non-local)", "P2")}, False),   # 不是日期
])
def test_a_deadline_must_be_the_date_in_its_quote(row, kept):
    out = checked({"rounds": [{"name": "Main round", "intake": "2027-09", **row}]})
    assert ([r["closes_on"] for r in out.rounds] == [row["closes_on"]]) is kept
    assert ("rounds" in out.pending) is not kept


def test_rounds_of_an_intake_out_of_scope_are_left_out():
    row = {"name": "Main round", "closes_on": "2027-03-01", **q("Main round: 1 March 2027 (Non-local)", "P2")}
    assert checked({"rounds": [{**row, "intake": "2026-09"}]}).rounds == []


def test_a_word_limit_must_be_the_number_in_its_quote():
    good = checked({"ps": {"word_limit": 800, "quotes": [q("Personal statement of no more than 800 words")]}})
    assert good.values["ps_word_limit"] == 800 and good.values["ps_limit_certainty"] == "found"
    bad = checked({"ps": {"word_limit": 1000, "quotes": [q("Personal statement of no more than 800 words")]}})
    assert "ps_word_limit" not in bad.values and bad.pending["ps_word_limit"][0] == extracted.UNSUPPORTED


def test_malformed_answers_do_not_break_the_check():
    out = checked({"items": [None, {"item": "nope", "quotes": [q("HK$180,000")]}, {"item": "credits", "quotes": "x"}], "rounds": "x",
                   "language_scores": [{"exam": None}], "materials": [3], "documents": None, "ps": []})
    assert out.values == {} and out.rounds == []


# ---------- 申请季 ----------

@pytest.mark.parametrize("intake,opens,closes,season", [
    ("2027-01", "2026-08-01", "2027-06-30", "2027-09"),  # 标的那季在截止之前就入学了：按日期只对得上 9 月
    (None, "2026-08-01", "2027-06-30", "2027-09"),
    (None, "2027-06-16", "2027-10-15", "2028-01"),
    ("2027-01", "2026-06-16", "2026-10-31", "2027-01"),
    (None, "2026-06-16", "2026-10-31", "2027-01"),
    (None, "2026-09-01", "2026-11-30", None),  # 1 月、9 月都有可能
    ("2027-09", "2027-06-16", "2028-03-01", None),  # 一季都对不上
])
def test_the_intake_of_a_round_agrees_with_its_dates_or_waits_for_checking(intake, opens, closes, season):
    text = f"Application Period: {opens} to {closes}"
    out = checked({"rounds": [{"name": None, "intake": intake, "opens_on": opens, "closes_on": closes, **q(text)}]}, [(A, text)],
                  ("2027-01", "2027-09", "2028-01"))
    assert [r["season"] for r in out.rounds] == ([season] if season else [])
    assert ("rounds" in out.pending) == (season is None) and (season or out.pending["rounds"][0] == extracted.NO_INTAKE)


def test_a_later_intake_is_asked_about_only_where_the_pages_mention_it():
    cfg = {"seasons": ["2027-01", "2027-09"], "later_seasons": {"2028-01": "Term 2, 2027/28"}}
    assert extracted.seasons_of(cfg, [(A, "1 Aug 2027 (Term 2, 2027/28 Intake)")]) == ["2027-01", "2027-09", "2028-01"]
    assert extracted.seasons_of(cfg, [(A, "Term 1, 2027/28")]) == ["2027-01", "2027-09"]


# ---------- 收集页面 ----------

W = "https://www.ln.edu.hk/x"


def collected(html, start, cfg=None):
    return extracted.collect({"follow": [r"^https://www\.ln\.edu\.hk/"], "strip_slash": True, **(cfg or {})}, [start], html.__getitem__)


def test_a_site_entered_at_its_home_page_is_read_with_the_pages_beside_it():
    html = {W + "/ma/home": f'<p>Welcome</p><a href="{W}/ma/admission/fee">Tuition fee</a><a href="{W}/other">x</a>', W + "/ma/admission/fee": "<p>HK$1</p>"}
    pages, failed = collected(html, W + "/ma/home")
    assert [u for u, _ in pages] == [W + "/ma/home", W + "/ma/admission/fee"] and failed == {}


def test_a_page_that_only_points_to_the_chinese_version_is_replaced_by_it():
    html = {W + "/ma": f'<p>Programme</p><a href="{W}/ma/fees">Fees</a>', W + "/ma/fees": "<p>Please refer to Chinese version.</p>",
            W + "/tc/ma/fees": "<p>學費港幣十八萬元</p>"}
    pages, _ = collected(html, W + "/ma", {"chinese_version": ["/x/", "/x/tc/"]})
    assert pages[1] == (W + "/tc/ma/fees", "學費港幣十八萬元")


def test_a_long_page_is_read_to_its_end_and_one_that_is_cut_is_told():
    long = "<p>" + "x" * 50_000 + "</p><p>Tuition fee HK$1</p>"
    pages, failed = collected({W: long}, W)
    assert pages[0][1].endswith("Tuition fee HK$1") and failed == {}
    pages, failed = collected({W: long * 2}, W)
    assert failed == {W: extracted.CUT}


# ---------- 同步链：假模型、虚构页面 ----------

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
SGS, SITE = "https://www.ln.edu.hk/sgs/programmes-on-offer", "https://www.ln.edu.hk/x/ma"
COMMON = "https://www.ln.edu.hk/sgs/apply"


def listing(name, unit, period="1 Sep 2026 – 15 May 2027"):
    return (f'<table class="filter-with-table-listing-table"><thead><tr><th>{unit}</th></tr></thead><tbody><tr><td>Programme Name</td></tr>'
            f'<tr><td><span class="filter-with-table-listing-table__mtitle">Programme Name:</span><a href="/sgs/programmes-on-offer/ma">{name}</a></td>'
            f'<td>{period}</td><td><a href="{SITE}/">Visit Website</a></td></tr></tbody></table>')


HTML = {
    SGS: listing("Master of Arts in Testing", "Faculty of Arts"),
    "https://www.ln.edu.hk/chs/sgs/programmes-on-offer": listing("测试文学硕士", "文学院").replace("/sgs/programmes-on-offer/ma", "/chs/sgs/programmes-on-offer/ma"),
    SGS + "/ma": "<p>Application Period: 1 Sep 2026 – 15 May 2027</p>",
    SITE: f'<p>Tuition Fee HK$175,000</p><a href="{SITE}/admission/">Admission</a><a href="{SITE}/staff">Staff</a><a href="https://other.test/">x</a>',
    SITE + "/admission": "<p>Personal statement of no more than 500 words</p><p>Portfolio is required</p>",
    COMMON: "<p>Application fee: HK$400</p><p>IELTS 6.0 is required</p><p>Official transcripts</p>",
}
CFG = {"code": "lingnan", "school_name": "测试大学", "school_en": "Test University", "region": "中国香港", "timezone": "Asia/Hong_Kong",
       "parser": "lingnan", "extract": "ai", "seasons": ["2027-09"], "list_page": SGS, "source_priority": "项目网站优先", "strip_slash": True,
       "chinese_list_page": "https://www.ln.edu.hk/chs/sgs/programmes-on-offer", "common_pages": [COMMON],
       "follow": [r"^https://www\.ln\.edu\.hk/"], "crawl": {"skip": "staff", "max_pages": 5, "depth": 2}}


class FakeLlm:
    """按页面文字作答：只返回页面上确有的句子；calls 记次数。"""
    def __init__(self):
        self.calls, self.tuition = [], "HK$175,000"

    def structured(self, task, messages, schema, run_id, names=None):
        text = messages[-1]["content"]
        self.calls.append(text)

        def page(s):
            head = text[:text.index(s)]
            return head[head.rindex("=== P") + 4:].split(" ")[0]
        out = {"items": [], "rounds": [], "language_scores": [], "materials": [], "documents": []}
        for item, s in (("tuition_fee", f"Tuition Fee {self.tuition}"), ("application_fee", "Application fee: HK$400"),
                        ("language_requirement", "IELTS 6.0 is required")):
            if s in text:
                out["items"].append({"item": item, "quotes": [{"page": page(s), "quote": s}]})
        if "15 May 2027" in text:
            s = "1 Sep 2026 – 15 May 2027"
            out["rounds"].append({"name": None, "intake": "2027-09", "opens_on": "2026-09-01", "closes_on": "2027-05-15", "page": page(s), "quote": s})
        if "500 words" in text:
            s = "Personal statement of no more than 500 words"
            out["ps"] = {"word_limit": 500, "quotes": [{"page": page(s), "quote": s}]}
            out["materials"].append({"material": "Portfolio", "category": "document", "necessity": "required", "page": page("Portfolio is"), "quote": "Portfolio is required"})
        if "Official transcripts" in text:
            s = "Official transcripts"
            out["materials"].append({"material": s, "category": "other", "page": page(s), "quote": s})
            out["materials_complete"] = True
            out["language_scores"].append({"exam": "IELTS", "min_score": "6.0", "min_value": 6.0, "page": page("IELTS 6.0"), "quote": "IELTS 6.0 is required"})
        return out, None


@pytest.fixture
def env(empty_db, tmp_path):
    migrate(empty_db)
    model, html = FakeLlm(), dict(HTML)
    source = {"pages": html}
    app = create_app(empty_db, clock=lambda: NOW, fetch=lambda url: source["pages"][url], llm_client=model, data_dir=tmp_path, schools={"测试大学": CFG})
    client = login(TestClient(app), "consultant")

    def drain(minutes=0.5):
        later = max(NOW, datetime.now(timezone.utc)) + timedelta(minutes=minutes)
        worker.drain(empty_db, app.state.projection, app.state.registry, lambda: later)

    def resync():
        client.post("/api/programs/resync").raise_for_status()
        drain()
        return programs()

    def programs():
        rows = [p for g in client.get("/api/programs").json()["groups"] for s in g["schools"] for p in s["programs"]]
        return [client.get(f"/api/programs/{p['id']}").json() for p in rows]
    return type("Env", (), {"resync": staticmethod(resync), "drain": staticmethod(drain), "programs": staticmethod(programs),
                            "use": staticmethod(lambda pages: source.update(pages=pages)), "model": model, "html": html, "client": client, "db": empty_db, "projection": app.state.projection})


def test_a_new_programme_is_extracted_from_its_pages_and_waits_for_checking(env):
    [d] = env.resync()
    assert (d["program_name"], d["program_name_en"], d["offering_unit"]) == ("测试文学硕士", "Master of Arts in Testing", "文学院")
    [r] = d["requirements"]
    assert (r["season"], r["obtained_by"]) == ("2027-09", "ai_unverified")
    assert r["tuition_fee"] == "Tuition Fee HK$175,000" and r["ps_word_limit"] == 500
    assert [(x["opens_on"], x["closes_on"]) for x in r["rounds"]] == [("2026-09-01", "2027-05-15")]
    src = {s["item"]: s for s in r["sources"]}
    assert src["ps_word_limit"]["quote"] == "Personal statement of no more than 500 words"
    assert src["ps_word_limit"]["source_page"] == SITE + "/admission" and src["ps_word_limit"]["verified_at"] is None
    assert (src["application_fee"]["source_scope"], src["tuition_fee"]["source_scope"]) == ("school", "programme")
    assert sorted(m["material"] for m in r["materials"]) == ["Official transcripts", "Portfolio"]  # 项目另要的并入全校清单
    assert not any("/staff" in c for c in env.model.calls)


def test_syncing_again_without_changes_asks_the_model_nothing_and_changes_nothing(env):
    [before] = env.resync()
    n = len(env.model.calls)
    [after] = env.resync()
    assert len(env.model.calls) == n
    assert before["requirements"][0]["sources"] == after["requirements"][0]["sources"]
    assert before["requirements"][0]["pending"] == after["requirements"][0]["pending"] and after["requirements"][0]["changes"] == []


@pytest.mark.parametrize("page", [SITE, SITE + "/admission", COMMON])
def test_a_page_that_is_down_for_now_is_tried_again_instead_of_recording_half_a_programme(env, page):
    from server.program_knowledge.fetch import FetchFailed
    class Down(dict):
        def __getitem__(self, url):
            if url == page and self.get("down"):
                raise FetchFailed(url, "network", "HTTP 500")
            return super().__getitem__(url)
    env.pages = Down(env.html, down="1")
    env.html.clear()
    env.use(env.pages)
    assert env.resync() == []
    sync = env.client.get("/api/programs/sync").json()
    assert sync["running"] and [s["retrying"] for s in sync["schools"]] == [1]
    env.drain(minutes=10)
    env.drain(minutes=30)
    [f] = env.client.get("/api/programs/sync").json()["failures"]
    assert f["program_name"] == "Master of Arts in Testing" and page in f["reason"]  # 还没入库，是列表上的名称
    env.pages["down"] = ""
    env.client.post(f"/api/tasks/{f['task']}/retry").raise_for_status()
    env.drain(minutes=31)
    assert len(env.programs()) == 1 and env.programs()[0]["requirements"][0]["tuition_fee"]


def test_a_change_on_the_site_waits_for_checking_while_the_recorded_value_stays(env):
    env.resync()
    env.model.tuition = "HK$190,000"
    env.html[SITE] = env.html[SITE].replace("175,000", "190,000")
    [d] = env.resync()
    [r] = d["requirements"]
    assert r["tuition_fee"] == "Tuition Fee HK$175,000" and r["obtained_by"] == "ai_unverified"
    [p] = [x for x in r["pending"] if x["item"] == "tuition_fee"]
    assert "HK$190,000" in p["reason"]


def test_a_school_language_rule_for_english_taught_programmes_is_not_applied_to_a_chinese_taught_one():
    cfg = {**CFG, "common_language_for": "English"}
    own, school = site.Parsed(), site.Parsed()
    own.set("teaching_language", "Chinese (mainly Putonghua)", A)
    school.set("language_requirement", "IELTS 6.0", COMMON)
    out = extracted.combine(cfg, own, school, A)
    assert "language_requirement" not in out.values and "language_requirement" in out.pending


def test_the_consultant_checks_the_whole_extraction(env):
    [d] = env.resync()
    r = d["requirements"][0]
    res = env.client.post(f"/api/requirements/{r['id']}/verify", json={"fixes": {"min_requirements": "学士学位"}},
                          headers={"If-Match": str(r["row_version"])})
    assert res.status_code == 200, res.text
    after = env.client.get(f"/api/programs/{d['id']}").json()["requirements"][0]
    assert after["obtained_by"] == "ai_verified" and after["min_requirements"] == "学士学位"
    assert {s["verified_at"] for s in after["sources"]} == {"2026-12-21"}


def test_checking_the_whole_extraction_clears_the_quote_of_a_corrected_item_only(env):
    [d] = env.resync()
    r = d["requirements"][0]
    env.client.post(f"/api/requirements/{r['id']}/verify", json={"fixes": {"tuition_fee": "HK$180,000", "ps_word_limit": 500}},
                    headers={"If-Match": str(r["row_version"])}).raise_for_status()
    quotes = {s["item"]: s["quote"] for s in env.client.get(f"/api/programs/{d['id']}").json()["requirements"][0]["sources"]}
    assert quotes["tuition_fee"] is None and quotes["ps_word_limit"]  # 值没变的，引文照留


def test_both_ways_of_obtaining_requirements_are_bound_by_the_same_rules(env):
    bound = {(c["id"], c["applies_to"]) for c in env.projection.constraints()}
    for rule in ("rule.apply.official_source_only", "rule.apply.no_fabrication"):
        assert {(rule, "act.apply.query_requirement"), (rule, "act.apply.ai_extract_requirement")} <= bound


def test_without_a_model_the_programme_task_fails_with_the_reason(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, clock=lambda: NOW, fetch=HTML.__getitem__, llm_client=None, data_dir=tmp_path, schools={"测试大学": CFG})
    login(TestClient(app), "consultant").post("/api/programs/resync").raise_for_status()
    worker.drain(empty_db, app.state.projection, app.state.registry, lambda: datetime.now(timezone.utc) + timedelta(minutes=1))
    with psycopg.connect(empty_db) as c:
        assert "没有配置大模型" in json.dumps(c.execute("SELECT error FROM task WHERE error IS NOT NULL").fetchall(), ensure_ascii=False)


def test_the_programme_table_tells_the_taught_language_and_keeps_programmes_after_an_unclosed_tag():
    from server.program_knowledge.extensions.site_parsers import eduhk
    html = """<details class="programme-section"><summary><strong>Offered by Faculty of Testing (FT)</strong></summary>
      <a href="/a">Master of Arts in A [MAA] / Medium of Instruction: Chinese (mainly Putonghua) <sup>#</sup><br/>甲文學碩士 / 授課語言: 中文 <sup>#</sup><svg><path></a>
      <a href="/a">Master of Arts in A [MAA] /
        Medium of Instruction: English<br/>甲文學碩士 / 授課語言: 英語</a>
      <a href="/b">Master of Science in B [MSc(B)] <sup>#</sup> <br/>乙理學碩士 <sup>#</sup></a>
      <a href="/c">Doctor of C</a></details>"""
    rows = [(r[1], r[2], r[3], r[4]) for r in eduhk._rows(html, "https://a.test/")]
    assert rows == [
        ("Master of Arts in A (Medium of Instruction: Chinese)", "甲文學碩士（中文授課）", "Faculty of Testing", "Chinese (mainly Putonghua)"),
        ("Master of Arts in A (Medium of Instruction: English)", "甲文學碩士（英語授課）", "Faculty of Testing", "English"),
        ("Master of Science in B", "乙理學碩士", "Faculty of Testing", "Chinese (mainly Putonghua)")]


def test_a_programme_that_waives_language_scores_does_not_get_the_school_scores():
    own, school = site.Parsed(), site.Parsed()
    own.set("language_need", "not_required", A)
    school.set("language_scores", [{"exam": "IELTS", "min_score": "6.0"}], COMMON)
    school.set("min_conditions", {"雅思总分": 6.0}, COMMON)
    school.set("language_exemption", "…", COMMON)
    out = extracted.combine(CFG, own, school, A)
    assert out.language_scores == [] and out.min_conditions == {} and not out.values.get("language_exemption")
    assert "language_requirement" not in out.pending


def test_a_round_with_a_fixed_deadline_is_not_marked_rolling():
    row = {"name": None, "intake": "2027-09", "rolling": True, **q("Main round: 1 March 2027 (Non-local)", "P2")}
    [dated] = checked({"rounds": [{**row, "closes_on": "2027-03-01"}]}).rounds
    [open_ended] = checked({"rounds": [row]}).rounds
    assert (dated["rolling"], open_ended["rolling"]) == (None, "yes")


def test_a_material_whose_name_was_shortened_takes_the_quote_as_its_name():
    pages = [(A, "申請人須提供：\n學位證書（原件掃描）及六個月內有效的驗證報告；以及\n成績單。")]
    out = checked({"materials_complete": True, "materials": [
        {"material": "學位證書及驗證報告", "category": "other", **q("學位證書（原件掃描）及六個月內有效的驗證報告；以及")},
        {"material": "成績單", "category": "other", **q("成績單。")}]}, pages)
    assert [m["material"] for m in out.materials] == ["學位證書（原件掃描）及六個月內有效的驗證報告", "成績單"]


def test_what_cannot_be_checked_is_reported_even_when_the_rest_is_kept():
    raw = {"rounds": [{"name": None, "intake": "2027-09", "closes_on": "2027-03-01", **q("Main round: 1 March 2027 (Non-local)", "P2")},
                      {"name": None, "intake": "2027-09", "closes_on": "2027-05-01", **q("Final round: 1 May 2027", "P2")}]}
    own = checked(raw)
    out = extracted.combine(CFG, own, site.Parsed(), A)
    assert len(out.rounds) == 1 and out.pending["rounds"][0] == extracted.PARTIAL


@pytest.mark.parametrize("text,limit", [
    ("一份個人陳述（中文不超過1,500字，或英文不超過1,000字）", None),  # 按语言分别写：不能挑一个
    ("一份以中文撰寫的1,000字陳述及一份以英文撰寫的800字陳述", None),
    ("a personal statement of 500-1,000 words", 1000),
    ("a personal statement between 500 words and 1,000 words", 1000),
])
def test_a_limit_that_differs_by_language_is_left_to_the_consultant(text, limit):
    out = checked({"ps": {"word_limit": 1000, "quotes": [q(text)]}}, [(A, text)])
    assert out.values.get("ps_word_limit") == limit and ("ps_word_limit" in out.pending) == (limit is None)
    assert out.values.get("ps_limit_certainty") == ("found" if limit else None)


def test_a_score_written_on_two_lines_is_kept():
    text = "TOEFL (internet-based test)#:\nScore of 80 (before 21 January 2026)\nScore of 4.0 (from 21 January 2026)\nBand 6 in the CET# with a total score of 430"
    out = checked({"language_scores": [
        {"exam": "TOEFL", "min_score": "Score of 80 (before 21 January 2026) / Score of 4.0 (from 21 January 2026)", **q("Score of 80 (before 21 January 2026)")},
        {"exam": "CET-6", "min_score": "Band 6 in the CET with a total score of 430", **q("Band 6 in the CET# with a total score of 430")}]}, [(A, text)])
    assert [s["min_score"] for s in out.language_scores] == ["Score of 80 (before 21 January 2026)；Score of 4.0 (from 21 January 2026)",
                                                             "Band 6 in the CET with a total score of 430"]


def test_a_quote_with_a_corrected_typo_becomes_the_sentence_on_the_page():
    line = "From 2027-28 there is no English entrance requirement for the Global Chinese Studie Programme."
    row = q(line.replace("Studie ", "Studies "))
    out = checked({"items": [{"item": "language_requirement", "quotes": [row]}]}, [(A, "Other\n" + line)])
    assert out.values["language_requirement"] == line
    other = q(line.replace("2027-28", "2026-27").replace("Studie ", "Studies "))
    assert "language_requirement" in checked({"items": [{"item": "language_requirement", "quotes": [other]}]}, [(A, line)]).pending


def test_a_tuition_fee_that_was_not_found_waits_for_checking():
    out = extracted.combine(CFG, site.Parsed(), site.Parsed(), A)
    assert out.pending["tuition_fee"] == (extracted.NOT_FOUND, A, site.UNCLEAR)


def test_school_scores_do_not_fill_in_for_a_language_rule_that_could_not_be_checked():
    own = checked({"language_need": {"value": "not_required", **q("no English needed at all")}})
    school = site.Parsed()
    school.set("language_scores", [{"exam": "IELTS", "min_score": "6.0"}], COMMON)
    school.set("language_requirement", "IELTS 6.0", COMMON)
    out = extracted.combine(CFG, own, school, A)
    assert out.language_scores == [] and "language_requirement" not in out.values
    assert out.pending["language_requirement"][0] == extracted.UNSUPPORTED


def test_a_corrected_item_no_longer_shows_the_old_quote(env):
    [d] = env.resync()
    r = d["requirements"][0]
    [src] = [s for s in r["sources"] if s["item"] == "tuition_fee"]
    assert src["quote"]
    with psycopg.connect(env.db, autocommit=True) as c:
        c.execute("INSERT INTO pending_requirement_item (program_requirement_id, item, reason, cause, found_at, model_version)"
                  " SELECT id, 'tuition_fee', '测试', 'unclear', now(), model_version FROM program_requirement WHERE id = %s", (r["id"],))
    env.client.post(f"/api/requirements/{r['id']}/pending-items/verify",
                    json={"item": "tuition_fee", "mode": "更正", "value": "HK$180,000", "page": A}).raise_for_status()
    [after] = [s for s in env.client.get(f"/api/programs/{d['id']}").json()["requirements"][0]["sources"] if s["item"] == "tuition_fee"]
    assert after["quote"] is None and after["verified_at"] == "2026-12-21"


def test_an_answer_in_the_wrong_shape_is_asked_again_and_never_kept(tmp_path):
    from server.llm import LlmError
    from server.program_knowledge.extensions import ai_extract_requirement as ai
    good = {"items": [{"item": "tuition_fee", "quotes": [q("HK$180,000")]}]}
    asked = {"项目名称": "甲", "申请季": ["2027-09"], "官网页面": [{"网址": A, "文字": "HK$180,000"}]}
    answers = [{"items": [{"item": "tuition_fee：约十八万"}]}, good]

    class Llm:
        def structured(self, *a):
            return answers.pop(0), None
    ask = ai.provider(Llm(), tmp_path)
    assert ask(asked) == good and ask(asked) == good and answers == []
    [kept] = tmp_path.glob("*.json")
    kept.write_text('{"items": ["旧的坏答案"]}', encoding="utf-8")
    answers[:] = [{"items": "坏"}] * 3
    with pytest.raises(LlmError):
        ask(asked)


def test_the_faculty_tables_give_the_chinese_name_the_site_and_the_application_period():
    from server.program_knowledge.extensions.site_parsers import lingnan

    def table(unit, name, path):
        return f"""<table class="filter-with-table-listing-table"><thead><tr><th>{unit}</th></tr></thead><tbody><tr>
          <td><a href="{path}/programmes-on-offer/ma-a">{name}</a> Application Period: 1 Sep 2026</td>
          <td><a href="/dept/ma-a">Visit Website</a></td></tr></tbody></table>"""
    pages = {"https://a.test/list": table("Faculty of Arts", "Master of Arts in A", ""), "https://a.test/zh": table("文学院", "甲文学硕士", "/chs")}
    cfg = {"list_page": "https://a.test/list", "chinese_list_page": "https://a.test/zh"}
    assert lingnan.list_programs(pages["https://a.test/list"], "https://a.test/list") == {"Master of Arts in A": "https://a.test/programmes-on-offer/ma-a"}
    got = lingnan.about(cfg, "Master of Arts in A", pages.__getitem__)
    assert got["values"] == {"offering_unit": "文学院", "program_name": "甲文学硕士"} and got["sites"] == ["https://a.test/dept/ma-a"]
    assert "Application Period: 1 Sep 2026" in got["listed"][1]


def test_pages_about_admission_are_read_before_the_others_when_pages_are_limited():
    home = "https://a.test/ma"
    links = [f"news-{i}" for i in range(5)] + ["scholarships", "faqs", "preparatory-course", "admission-requirements"]
    pages = {home: "<body><p>Home</p>" + "".join(f'<a href="{home}/{x}">{x}</a>' for x in links) + "</body>",
             **{f"{home}/{x}": f"<body><p>{x} text</p></body>" for x in links}}
    got, _ = extracted.collect({"follow": ["^https://a\\.test/"], "crawl": {"max_pages": 5}}, [home], pages.__getitem__)
    assert {u.rsplit("/", 1)[1] for u, _ in got[1:]} == {"scholarships", "faqs", "preparatory-course", "admission-requirements"}


def test_materials_mentioned_only_on_a_school_page_are_not_marked_as_the_programmes_own():
    own, school = site.Parsed(), site.Parsed()
    school.extra("materials", [{"material": "Transcript", "category": "other"}], COMMON)
    out = extracted.combine(CFG, own, school, A)
    assert out.scopes["materials"] == "school" and "materials" in out.pending
