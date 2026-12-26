"""官网同步的步骤契约（模块设计 2.0，Q-251）：解析的完备性、页面定位的优先级、归并的来源优先。不用真实页面。"""
from types import SimpleNamespace

import pytest

from server.program_knowledge import site

SILENT = "解析规则没有给出结论"


def fake_parser(monkeypatch, parse, items, required=()):
    mod = SimpleNamespace(PARSERS={"entry": parse}, ITEMS={"entry": items}, REQUIRED=list(required))
    monkeypatch.setattr(site, "parser", lambda cfg: mod)


CFG = {"school_name": "甲校", "entry_parser": "entry", "follow": [r"^https://a\.test/p/\w+$"], "programs": []}


def test_every_item_a_page_is_responsible_for_gets_a_verdict(monkeypatch):
    def parse(html, url, out):
        out.set("season", "2027-09", url)
        out.set("ps_points", "1. 为什么", url)
        out.none("ps_extra", url)            # 官网明确没有
        out.miss("ps_word_limit", "没写", url)
        # ps_submission：什么都没说
    fake_parser(monkeypatch, parse, ["season", "ps_points", "ps_extra", "ps_word_limit", "ps_submission"])
    r = site.parse_program(CFG, "一号", "https://a.test/p/one", lambda url: "<html/>")
    assert r.values["ps_points"] == "1. 为什么"
    assert "ps_extra" in r.values and r.values["ps_extra"] is None and r.sources["ps_extra"] == "https://a.test/p/one"
    assert r.pending["ps_word_limit"] == ("没写", "https://a.test/p/one", site.UNREADABLE)
    assert r.pending["ps_submission"] == (SILENT, "https://a.test/p/one", site.UNREADABLE)


def test_a_deadline_after_the_intake_begins_is_kept_as_written_and_waits_for_checking(monkeypatch):
    def parse(html, url, out):
        out.set("season", "2026-09", url)
        out.set("rounds", [{"round_name": "local", "applicant_scope": "local", "opens_on": None, "closes_on": "2027-07-30"}], url)
    fake_parser(monkeypatch, parse, ["season", "rounds"])
    r = site.parse_program(CFG, "一号", "https://a.test/p/one", lambda url: "")
    assert r.season == "2026-09" and r.rounds and r.sources["rounds"]
    assert r.pending["rounds"] == (site.LATE, "https://a.test/p/one", site.UNCLEAR)


def test_a_school_default_counts_as_the_verdict_when_the_page_is_silent(monkeypatch):
    def parse(html, url, out):
        out.set("season", "2027-09", url)
    fake_parser(monkeypatch, parse, ["season", "ps_submission"])
    r = site.parse_program({**CFG, "defaults": {"ps_submission": "fill_in"}}, "一号", "https://a.test/p/one", lambda url: "")
    assert r.values["ps_submission"] == "fill_in" and "ps_submission" not in r.pending


def recorded_programs():
    """已提交的三所学校页面片段里能解析的项目：列表页发现的，加上配置的。"""
    from .recorded import NotRecorded, fetcher
    out = []
    for name, cfg in site.load_schools().items():
        if cfg.get("extract") == "ai":  # 没有解析规则，另见 test_ai_extraction
            continue
        fetch = fetcher(cfg["code"])
        try:
            found = site.list_programs(cfg, fetch)
        except NotRecorded:
            found = {}
        for p in cfg.get("programs", []):
            found.setdefault(p["name"], p.get("entry") or p["pages"][0]["url"])
        out += [(cfg["code"], prog, entry) for prog, entry in found.items()]
    return out


@pytest.mark.parametrize(("code", "program", "entry"), recorded_programs())
def test_recorded_pages_give_every_item_an_explicit_verdict(code, program, entry):
    from .recorded import fetcher
    cfg = next(c for c in site.load_schools().values() if c["code"] == code)
    result = site.parse_program(cfg, program, entry, fetcher(code))
    assert sorted(k for k, (why, *_) in result.pending.items() if why == SILENT) == []


ENTRY_CFG = {"entry_parser": "entry", "follow": [r"^https://a\.test/p/\w+$"], "programs": [
    {"name": "配了入口", "entry": "https://a.test/p/new", "pages": [{"parser": "course", "url": "https://b.test/c1"}]},
    {"name": "配了入口页", "pages": [{"parser": "entry", "url": "https://a.test/p/moved"}, {"parser": "course", "url": "https://b.test/c2"}]},
    {"name": "只配课程页", "pages": [{"parser": "course", "url": "https://b.test/c3"}]},
]}


@pytest.mark.parametrize(("program", "known", "expected"), [
    ("配了入口", "https://a.test/p/old", "https://a.test/p/new"),        # 配置优先于库中记录（官网搬家后改配置即生效）
    ("配了入口页", "https://a.test/p/old", "https://a.test/p/moved"),
    ("只配课程页", "https://a.test/p/old", "https://a.test/p/old"),     # 配置没给入口：用库中记录或列表发现的
    ("没配置", "https://a.test/p/found", "https://a.test/p/found"),
])
def test_configured_entry_pages_take_precedence_over_recorded_ones(program, known, expected):
    assert site.entry_page(ENTRY_CFG, program, known) == expected


def run_extension(monkeypatch, parse, items):
    fake_parser(monkeypatch, parse, items)
    cfg = {**CFG, "school_name": "甲校", "region": "某地", "list_page": None}
    from server.main import PROJECTION
    from server.projection import Projection
    import json
    proj = Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
    ext = site.extensions(proj, {"甲校": cfg}, lambda url: "<html/>")[site.SITE_PARSER]
    return lambda: ext({"学校": {"学校名称": "甲校"}, "申请项目": {"项目名称": "一号", "官网页面集合": ["https://a.test/p/one"]}})


def test_an_unrecognised_stream_fails_the_task_but_a_missing_value_only_flags_the_item(monkeypatch):
    def unknown_stream(html, url, out):
        out.set("season", "2027-09", url)
        out.miss("streams", "提到分支但没读全", url)
        out.miss("ps_points", "没写", url)
    with pytest.raises(site.SiteError, match="提到分支但没读全"):  # 认不出身份：无法定位要求，任务失败
        run_extension(monkeypatch, unknown_stream, ["season", "streams", "ps_points"])()

    def missing_value(html, url, out):
        out.set("season", "2027-09", url)
        out.set("streams", [""], url)
        out.miss("ps_points", "没写", url)
    r = run_extension(monkeypatch, missing_value, ["season", "streams", "ps_points"])()
    assert [q["分支"] for q in r["项目要求"]] == [""]
    assert r["待核对项"] == [{"要求项": "ps_points", "待核对原因": "没写", "原因类别": "页面取不到或读不出", "来源页面": "https://a.test/p/one"}]


def failing(kind):
    from server.program_knowledge.fetch import FetchFailed

    def fetch(url):
        raise FetchFailed(url, kind)
    return fetch


@pytest.mark.parametrize(("kind", "reason"), [
    ("network", "官网页面暂时取不到（网络），请打开来源页面核对"),
    ("certificate", "官网页面证书校验失败，请打开来源页面核对"),
    ("gone", "官网页面不存在或已跳转，待后台维护人员补充"),
])
def test_acquisition_failures_flag_the_page_items_by_category(monkeypatch, kind, reason):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["season", "ps_points"])
    r = site.parse_program(CFG, "一号", "https://a.test/p/one", failing(kind))
    assert r.pending == {"season": (reason, "https://a.test/p/one", site.UNREADABLE), "ps_points": (reason, "https://a.test/p/one", site.UNREADABLE)}


def test_a_site_verification_page_is_recognised_by_the_configured_markers(monkeypatch):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["ps_points"])
    cfg = {**CFG, "verification_markers": ["/_guard_resource"]}
    r = site.parse_program(cfg, "一号", "https://a.test/p/one", lambda url: '<script src="/_guard_resource"></script>')
    assert r.pending == {"ps_points": ("官网要求浏览器验证，系统读不到，请打开来源页面核对", "https://a.test/p/one", site.UNREADABLE)}


def test_pages_declared_as_needing_a_browser_are_not_fetched(monkeypatch):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["ps_points"])
    cfg = {**CFG, "programs": [{"name": "一号", "pages": [{"parser": "entry", "url": "https://a.test/p/one", "fetch": "render"}]}]}
    calls = []
    r = site.parse_program(cfg, "一号", site.entry_page(cfg, "一号", None), lambda url: calls.append(url) or "")
    assert calls == [] and r.pending == {"ps_points": ("页面需浏览器渲染，人工核对", "https://a.test/p/one", site.UNREADABLE)}


# ---------- 项目写了的用项目的，没写的用全校的，并标明来源范围（BR-42、US-0401-AC6、AC10） ----------

OWN, ALL = "https://a.test/p/one", "https://a.test/school"


def two_level(monkeypatch, own, school, items, fetch=lambda url: "<html/>", **page):
    mod = SimpleNamespace(PARSERS={"entry": lambda h, u, out: (out.set("season", "2027-09", u), own(out, u)),
                                   "school": lambda h, u, out: school(out, u)},
                          ITEMS={"entry": ["season", *items], "school": items}, REQUIRED=[])
    monkeypatch.setattr(site, "parser", lambda cfg: mod)
    cfg = {**CFG, "common_pages": [ALL], "common_parsers": [{"parser": "school", "url": ALL, **page}]}
    return site.parse_program(cfg, "一号", OWN, fetch)


def test_the_programme_value_wins_and_a_silent_programme_takes_the_school_value(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: (o.set("teaching_language", "中文", u), o.none("application_fee", u)),
                  lambda o, u: (o.set("teaching_language", "英语", u), o.set("application_fee", "HK$600", u)),
                  ["teaching_language", "application_fee"])
    assert (r.values["teaching_language"], r.sources["teaching_language"], r.scopes["teaching_language"]) == ("中文", OWN, "programme")
    assert (r.values["application_fee"], r.sources["application_fee"], r.scopes["application_fee"]) == ("HK$600", ALL, "school")


def test_when_neither_level_states_it_the_item_is_recorded_as_not_stated_and_not_pending(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: o.none("application_fee", u), lambda o, u: o.none("application_fee", u), ["application_fee"])
    assert r.values["application_fee"] is None and r.sources["application_fee"] == OWN and r.pending == {}


def test_an_unread_programme_item_is_not_filled_with_the_school_value(monkeypatch):
    """项目页没读到，不知道项目有没有另写，不能拿全校的顶上。"""
    r = two_level(monkeypatch, lambda o, u: o.miss("language_requirement", "版式变了", u),
                  lambda o, u: o.set("language_requirement", "雅思 6.0", u), ["language_requirement"])
    assert r.pending["language_requirement"] == ("版式变了", OWN, site.UNREADABLE) and "language_requirement" not in r.values


def test_a_programme_that_needs_no_language_score_does_not_get_the_school_scores(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: (o.set("language_need", "not_required", u), o.set("language_scores", [], u)),
                  lambda o, u: (o.set("language_need", "required", u), o.set("language_scores", [{"exam": "IELTS", "min_score": "6.0"}], u)),
                  ["language_need", "language_scores"])
    assert r.values["language_need"] == "not_required" and r.language_scores == [] and r.scopes["language_scores"] == "programme"


def test_the_school_rules_on_validity_apply_to_the_scores_a_programme_sets_itself(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: o.set("language_scores", [{"exam": "IELTS", "min_score": "6.5"}], u),
                  lambda o, u: o.set("language_scores", [{"exam": "IELTS", "min_score": "6.0", "validity": "两年"},
                                                         {"exam": "TOEFL", "min_score": "80", "validity": "两年"}], u), ["language_scores"])
    assert r.language_scores == [{"exam": "IELTS", "min_score": "6.5", "validity": "两年"}]
    assert (r.sources["language_scores"], r.sources["language_scores:validity"]) == (OWN, ALL)


def test_documents_a_programme_asks_for_on_top_are_added_to_the_school_list(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: (o.none("materials", u), o.extra("materials", [{"material": "Portfolio", "category": "document"}], u)),
                  lambda o, u: o.set("materials", [{"material": "Transcript", "category": "other"}], u), ["materials"])
    assert [m["material"] for m in r.materials] == ["Transcript", "Portfolio"]
    assert (r.sources["materials"], r.sources["materials:Portfolio"], r.scopes["materials:Portfolio"]) == (ALL, OWN, "programme")


def test_a_school_page_listing_requirements_by_programme_counts_as_the_programmes_own(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: o.none("tuition_fee", u), lambda o, u: o.set("tuition_fee", "HK$1", u), ["tuition_fee"],
                  scope="programme")
    assert r.values["tuition_fee"] == "HK$1" and r.scopes["tuition_fee"] == "programme"


def test_the_extension_reports_the_new_details_with_model_names(monkeypatch):
    def parse(html, url, out):
        out.set("season", "2027-09", url)
        out.set("programme_code", "P1", url)
        out.set("language_need", "required", url)
        out.set("rounds", [{"round_name": "local", "closes_on": "2027-01-01", "applicant_scope": "local"}], url)
        out.set("language_scores", [{"exam": "IELTS", "min_score": "6.0", "validity": "两年", "not_accepted": None}], url)
        out.set("documents", [{"document_name": "Letter", "necessity": "required", "length_limit": "500 词"}], url)
    out = run_extension(monkeypatch, parse, ["season", "programme_code", "language_need", "rounds", "language_scores", "documents"])()
    assert out["申请项目"]["项目代码"] == "P1"
    assert out["项目要求"][0]["语言成绩是否需要"] == "需要语言成绩"
    assert out["申请批次"][0]["适用申请人"] == "本地申请人"
    assert out["语言成绩要求"] == [{"考试": "IELTS", "最低分": "6.0", "成绩有效期": "两年", "不接受的形式": None}]
    assert out["文书要求"][0]["文书名称"] == "Letter" and out["文书要求"][0]["是否必交"] == "必交"
    assert {s["要求项"]: s["来源范围"] for s in out["要求项出处"]}["documents"] == "项目自己写的"


def test_the_school_entrance_requirements_are_kept_beside_the_programmes_own(monkeypatch):
    """入学条件两层同时适用：不因项目写了自己的就丢掉全校的（Q-272）。"""
    r = two_level(monkeypatch, lambda o, u: o.set("min_requirements", "计算机学位", u), lambda o, u: o.set("min_requirements", "认可的学士学位", u),
                  ["min_requirements"])
    assert (r.values["min_requirements"], r.scopes["min_requirements"]) == ("计算机学位", "programme")
    assert (r.values["general_requirements"], r.sources["general_requirements"], r.scopes["general_requirements"]) == ("认可的学士学位", ALL, "school")


def test_a_programme_without_its_own_entrance_requirements_takes_the_school_ones_once(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: o.none("min_requirements", u), lambda o, u: o.set("min_requirements", "认可的学士学位", u), ["min_requirements"])
    assert (r.values["min_requirements"], r.scopes["min_requirements"]) == ("认可的学士学位", "school") and "general_requirements" not in r.values


def test_the_school_materials_are_added_to_the_programmes_own_list_without_repeating_the_same_one(monkeypatch):
    """两份都列（Q-273）；名称相同的只留项目自己的，项目已要 PS 的不再加全校的 PS。"""
    paper = lambda name, kind="other": {"material": name, "category": kind}
    r = two_level(monkeypatch, lambda o, u: o.set("materials", [paper("Identity documents"), paper("Proof of English, e.g. IELTS"), paper("A 2-page statement", "ps")], u),
                  lambda o, u: (o.set("materials", [paper("Identity documents (e.g. passport)"), paper("Proof of English"), paper("Personal statement", "ps"),
                                                    paper("Degree verification report")], u), o.extra("materials", [paper("Referees’ reports")], u)), ["materials"])
    assert [m["material"] for m in r.materials] == ["Identity documents", "Proof of English, e.g. IELTS", "A 2-page statement", "Degree verification report", "Referees’ reports"]
    assert (r.sources["materials"], r.scopes["materials"]) == (OWN, "programme")
    assert [(r.sources[k], r.scopes[k]) for k in ("materials:Degree verification report", "materials:Referees’ reports")] == [(ALL, "school")] * 2


@pytest.mark.parametrize("own,school,same", [
    ("Degree certificate (學位證書)", "Graduates from Mainland Universities: Degree certificate (學位證書 – 掃描)", True),
    ("The latest transcript", "Final-year Students: latest transcript", True),
    ("Assessment report from the Council", "Assessment report from the Council, if necessary", True),
    ("Reference letters (if any)", "Reference letters", True),
    ("Degree certificate", "Graduates from Mainland Universities: Degree verification report", False),
    ("成績單", "學位證書", False)])
def test_the_same_material_is_recognised_across_wordings_that_differ_only_in_group_or_condition(own, school, same):
    assert (site._plain(own) == site._plain(school)) is same


def test_an_unread_programme_list_is_not_replaced_by_the_school_materials(monkeypatch):
    r = two_level(monkeypatch, lambda o, u: o.miss("materials", "版式变了", u), lambda o, u: o.set("materials", [{"material": "Transcript", "category": "other"}], u), ["materials"])
    assert r.materials == [] and r.pending["materials"] == ("版式变了", OWN, site.UNREADABLE)
