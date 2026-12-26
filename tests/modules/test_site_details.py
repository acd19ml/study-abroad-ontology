"""补充信息的解析（US-0401-AC10、AC11，Q-266），用录下的官网片段。期望值取自人工核对过引文的样例
（.scratch/release1-delivery/site-probe/sample.yaml）和官网原页，不取自解析结果。"""
from functools import cache

import pytest

from server.program_knowledge import site

from .recorded import fetcher


AIDM_PAGE = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-science-msc-in-ai-and-digital-media"


@cache
def parsed(code, tail):
    cfg = next(c for c in site.load_schools().values() if c["code"] == code)
    fetch = fetcher(code)
    found = {**site.list_programs(cfg, fetch), "AI and Digital Media": AIDM_PAGE}
    name, entry = next((n, u) for n, u in found.items() if u.endswith(tail))
    return site.parse_program(cfg, name, entry, fetch)


AIBD, SCM, MDES = ("polyu", "/62037-fai-pai"), ("polyu", "/44089-sfm-sfp-gpm-spp"), ("polyu", "/73035-ibd-ibp-isd-isp-ssd-ssp-ted-tep")
P79, P07, P94 = ("cityu", "/p79"), ("cityu", "/p07"), ("cityu", "/p94")
AIDM = ("hkbu", "/master-of-science-msc-in-ai-and-digital-media")


@pytest.mark.parametrize(("page", "item", "expected", "scope"), [
    (AIBD, "programme_code", "62037", "programme"),
    (AIBD, "offering_unit", "计算机及数学科学学院", "programme"),
    (AIBD, "study_mode", "1 year (Full-time)", "programme"),
    (AIBD, "credits", "31", "programme"),
    (AIBD, "tuition_fee", "HK$13,500 per credit", "programme"),
    (AIBD, "non_local_limits", "must be registered as full-time students", "programme"),
    (AIBD, "contact_email", "dsai.tpg@polyu.edu.hk", "programme"),
    (AIBD, "language_requirement", "Overall Band score of 6.0", "school"),
    (P79, "programme_code", "P79", "programme"),
    (P79, "offering_unit", "计算学院 · 数据科学系", "programme"),
    (("cityu", "/p81"), "offering_unit", "创意媒体学院", "programme"),
    (AIDM, "offering_unit", "传理学院", "programme"),
    (P79, "study_mode", "Full-time: 1 year", "programme"),
    (P79, "credits", "30", "programme"),
    (P79, "contact_email", "ds.go@cityu.edu.hk", "programme"),
    (P79, "language_requirement", "overall band score of 6.0", "programme"),
    (P79, "teaching_language", "English is the University's medium of instruction", "school"),
    (P79, "application_fee", "HK$600", "school"),
    (P79, "admission_deposit", "pay the acceptance fee in full", "school"),
    (P79, "career_prospects", "pursue diverse roles", "programme"),
    (AIDM, "study_mode", "1 year (Full-time) / 2 years (Part-time)", "programme"),
    (AIDM, "teaching_language", "English", "programme"),
    (AIDM, "credits", "30 units", "programme"),
    (AIDM, "tuition_fee", "HK$180,000", "programme"),
    (AIDM, "application_fee", "HK$450", "school"),
    (AIDM, "interview", "Short-listed applicants may be interviewed", "programme"),
    (AIDM, "contact_email", "aidm@hkbu.edu.hk", "programme"),
])
def test_details_come_with_the_level_of_the_page_that_states_them(page, item, expected, scope):
    r = parsed(*page)
    cfg = next(c for c in site.load_schools().values() if c["code"] == page[0])
    value = site.unit_name(cfg, r.values[item]) if item == "offering_unit" else r.values[item]
    assert expected in value and r.scopes[item] == scope


def test_what_the_site_does_not_state_is_recorded_as_such_and_not_listed_for_checking():
    r = parsed(*AIBD)
    assert r.values["teaching_language"] is None and "teaching_language" not in r.pending


def scores(r):
    return {x["exam"]: x for x in r.language_scores}


def test_a_programmes_own_language_scores_replace_the_schools_higher_ones():
    s = scores(parsed(*AIDM))
    assert set(s) == {"IELTS", "TOEFL", "CET-6"}
    assert "6.0" in s["IELTS"]["min_score"] and "74" in s["TOEFL"]["min_score"] and "450" in s["CET-6"]["min_score"]
    assert "two years" in s["IELTS"]["validity"] and "Home Edition" in s["TOEFL"]["not_accepted"]


def test_both_toefl_scales_are_kept_with_their_test_dates():
    toefl = scores(parsed(*P79))["TOEFL"]["min_score"]
    assert "79" in toefl and "prior to 21 January 2026" in toefl and "4 (for tests taken from 21 January 2026" in toefl
    assert "450" in scores(parsed(*P79))["CET-6"]["min_score"]


def test_a_programme_without_its_own_scores_takes_the_school_ones():
    r = parsed(*AIBD)
    assert "6.0" in scores(r)["IELTS"]["min_score"] and "80" in scores(r)["TOEFL"]["min_score"] and "4.5" in scores(r)["TOEFL"]["min_score"]
    assert r.scopes["language_scores"] == "school" and "Home Edition" in scores(r)["IELTS"]["not_accepted"]


def test_documents_other_than_the_ps_keep_their_length_and_format():
    [d] = parsed(*P79).documents
    assert d["document_name"] == "Track Selection Statement" and d["necessity"] == "required"
    assert "one-page" in d["length_limit"] and d["format"] == "PDF" and "Chosen track" in d["points"]
    letter, portfolio = parsed(*AIDM).documents
    assert "letter of interest" in letter["document_name"].lower() and "500-word" in letter["length_limit"]
    assert "portfolio" in portfolio["document_name"].lower()
    assert ["Design Portfolio Guideline"] == [d["document_name"] for d in parsed(*MDES).documents]


def test_programme_documents_join_the_school_list_with_copies():
    r = parsed(*AIDM)
    names = [m["material"] for m in r.materials]
    assert not any(n.endswith((" ii", " iii")) or " ii " in n for n in names)
    assert any("identity document" in n for n in names) and any("letter of interest" in n.lower() for n in names)
    assert {m["copies"] for m in r.materials if "reference" in m["material"].lower() and m.get("copies")} == {2}
    assert r.scopes["materials"] == "school"
    assert any("official degree certificate" in m["material"] for m in parsed(*P79).materials)


def test_materials_say_whether_they_are_required():
    m = {x["material"]: x for x in parsed(*AIBD).materials}
    assert m["Employer's Recommendation"]["necessity"] == "optional" and "not compulsory" in m["Employer's Recommendation"]["note"]
    assert m["Transcript / Certificate"]["necessity"] == "required"


def test_a_personal_statement_limit_written_in_the_materials_list_is_read():
    r = parsed(*SCM)
    assert r.values["ps_word_limit"] == 200 and r.values["ps_limit_certainty"] == "found"
    assert "5-year career aspiration" in r.values["ps_points"]


def test_a_limit_per_question_is_not_taken_as_the_limit_of_the_whole_statement():
    r = parsed(*P07)
    assert r.values["ps_answer_mode"] == "per_point" and r.values["ps_point_word_limit"] == 200
    assert r.values.get("ps_word_limit") is None and r.values["ps_limit_certainty"] == "found"


def test_a_limit_written_below_the_heading_is_read_with_all_the_questions():
    r = parsed(*P94)
    assert r.values["ps_word_limit"] == 300 and len(r.values["ps_points"].splitlines()) >= 6
    assert "video" in r.values["ps_extra"].lower()


def test_rounds_say_which_applicants_they_are_for_only_when_the_dates_differ():
    assert [(x["round_name"], x["closes_on"], x.get("applicant_scope")) for x in parsed(*AIBD).rounds] == [
        ("Early Round", "2026-10-20", None), ("Main Round", "2027-02-25", None)]
    assert [(x["opens_on"], x["closes_on"], x.get("applicant_scope")) for x in parsed(*P79).rounds] == [("2026-09-15", "2027-03-31", None)]
    assert [(x["closes_on"], x.get("applicant_scope")) for x in parsed(*AIDM).rounds] == [("2027-06-07", "non_local"), ("2027-07-23", "local")]


def test_a_statement_the_site_does_not_describe_is_left_for_the_application_system():
    for page in (P79, AIBD):
        asked = parsed(*page).pending["ps_points"]
        assert "请在网申系统核实" in asked.reason and asked.cause == site.UNCLEAR


def test_doctorates_and_certificates_on_the_list_are_not_followed():
    cfg = {**next(c for c in site.load_schools().values() if c["code"] == "polyu")}
    url = "https://www.polyu.edu.hk/study/pg/tpg/2027/"
    html = "".join(f'<a class="programme" href="{url}{n}"><span class="title">{t}</span></a>' for n, t in (
        ("1", "Optometry - X - Doctor"), ("2", "Optometry - X - Master of Science")))
    assert list(site.list_programs(cfg, lambda _: html)) == ["Master of Science in Optometry"]


def test_a_statement_with_only_a_page_limit_has_no_points():
    r = parsed(*MDES)
    assert "excellent fit" in r.values["ps_points"] and "没写词数" in r.pending["ps_word_limit"].reason and r.pending["ps_word_limit"].cause == site.NOT_MODELED


@pytest.mark.parametrize(("deadline", "rounds", "reason"), [
    ("Sept 2027 Entry 25-Feb-2027", [("Application Deadline", "2027-02-25")], None),
    ("Sept 2027 Entry<br>For applications and enquiries, please refer to https://www.polyu.edu.hk/igds.", [], "https://www.polyu.edu.hk/igds"),
])
def test_a_single_unnamed_deadline_is_read_and_a_referral_elsewhere_is_named(deadline, rounds, reason):
    from server.program_knowledge.extensions.site_parsers import polyu
    out = site.Parsed()
    box = f'<span class="deadline">{deadline}</span>'
    polyu.study_programme(f'<div class="local">{box}</div><div class="non-local">{box}</div>', "https://www.polyu.edu.hk/x", out)
    assert [(x["round_name"], x["closes_on"]) for x in out.rounds] == rounds
    assert reason is None or reason in out.pending["rounds"][0]


def test_a_page_blocked_by_site_verification_is_not_asked_for_again_in_the_same_round():
    from server.program_knowledge.fetch import FetchFailed
    asked = []
    pages = site.Pages(lambda url: asked.append(url) or "请验证 marker")
    cfg = {"code": "x", "verification_markers": ["marker"]}
    for _ in range(2):
        with pytest.raises(FetchFailed) as failed:
            site.acquire(cfg, "https://example.test/a", pages)
        assert failed.value.kind == "verification"
    assert len(asked) == 1
    pages.clear()  # 新一轮重新取
    with pytest.raises(FetchFailed):
        site.acquire(cfg, "https://example.test/a", pages)
    assert len(asked) == 2


@pytest.mark.parametrize(("page", "expected"), [
    (AIBD, "人工智能及大数据计算理学硕士学位"), (P79, None), (("cityu", "/p81"), "文学硕士（创意媒体）"), (AIDM, "人工智能与数码媒体理学硕士")])
def test_the_programme_name_is_the_official_chinese_one_in_simplified_characters(page, expected):
    from types import SimpleNamespace
    r = parsed(*page)
    cfg = next(c for c in site.load_schools().values() if c["code"] == page[0])
    name = site.programme_name(cfg, r, "English name")
    assert name == expected if expected else name.startswith("理学硕士（") and "學" not in name
    assert site.programme_name({}, SimpleNamespace(entry=None, values={}), "English name") == "English name"  # 官网没有中文名


def test_the_faculty_comes_from_the_breadcrumb_not_from_the_site_menu():
    from server.program_knowledge.extensions.site_parsers import polyu
    out = site.Parsed()
    polyu.study_programme("""<a href="/cus">College of Undergraduate Studies (CUS)</a>
      <nav aria-labelledby="system-breadcrumb"><ol><li>Programmes</li><li>Our Faculty and Schools</li><li>Graduate School</li></ol></nav>""",
                          "https://www.polyu.edu.hk/x", out)
    assert out.values["offering_unit"] == "Graduate School"
