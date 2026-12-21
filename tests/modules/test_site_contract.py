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
    assert r.pending["ps_word_limit"] == ("没写", "https://a.test/p/one")
    assert r.pending["ps_submission"] == (SILENT, "https://a.test/p/one")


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
    assert sorted(k for k, (why, _) in result.pending.items() if why == SILENT) == []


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
    assert r["待核对项"] == [{"要求项": "ps_points", "待核对原因": "没写", "来源页面": "https://a.test/p/one"}]


def failing(kind):
    from server.program_knowledge.fetch import FetchFailed

    def fetch(url):
        raise FetchFailed(url, kind)
    return fetch


@pytest.mark.parametrize(("kind", "reason"), [
    ("network", "官网页面暂时取不到（网络），沿用上次核实值"),
    ("certificate", "官网页面证书校验失败，沿用上次核实值"),
    ("gone", "官网页面不存在或已跳转，待后台维护人员补充"),
])
def test_acquisition_failures_flag_the_page_items_by_category(monkeypatch, kind, reason):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["season", "ps_points"])
    r = site.parse_program(CFG, "一号", "https://a.test/p/one", failing(kind))
    assert r.pending == {"season": (reason, "https://a.test/p/one"), "ps_points": (reason, "https://a.test/p/one")}


def test_a_site_verification_page_is_recognised_by_the_configured_markers(monkeypatch):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["ps_points"])
    cfg = {**CFG, "verification_markers": ["/_guard_resource"]}
    r = site.parse_program(cfg, "一号", "https://a.test/p/one", lambda url: '<script src="/_guard_resource"></script>')
    assert r.pending == {"ps_points": ("官网返回站点验证页，沿用上次核实值", "https://a.test/p/one")}


def test_pages_declared_as_needing_a_browser_are_not_fetched(monkeypatch):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["ps_points"])
    cfg = {**CFG, "programs": [{"name": "一号", "pages": [{"parser": "entry", "url": "https://a.test/p/one", "fetch": "render"}]}]}
    calls = []
    r = site.parse_program(cfg, "一号", site.entry_page(cfg, "一号", None), lambda url: calls.append(url) or "")
    assert calls == [] and r.pending == {"ps_points": ("页面需浏览器渲染，人工核对", "https://a.test/p/one")}
