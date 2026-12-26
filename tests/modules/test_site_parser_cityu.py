"""城大官网解析规则。使用录下的官网页面片段。"""
import pytest

from server.program_knowledge import site

from .recorded import fetcher


@pytest.mark.parametrize(("name", "limit", "deadline", "point_count"), [
    ("MA Communication and New Media", 300, "2027-02-28", 3),
    ("MA Integrated Marketing Communication", 500, "2027-02-28", 3),
    ("MA Creative Media", 500, "2027-03-31", 4),
])
def test_programme_requirements_use_the_graduate_school_statement(name, limit, deadline, point_count):
    cfg = site.load_schools()["香港城市大学"]
    fetch = fetcher("cityu")
    entry = site.list_programs(cfg, fetch)[name]
    result = site.parse_program(cfg, name, entry, fetch)
    assert result.season == "2027-09"
    assert result.rounds[0]["closes_on"] == deadline
    assert result.values["ps_word_limit"] == limit
    assert len(result.values["ps_points"].splitlines()) == point_count
    assert result.values["ps_points"].startswith("1. ")
    assert result.sources["ps_word_limit"].endswith("/Applicant_Statement.html")


def test_creative_media_reads_published_streams_and_submission_instructions():
    cfg = site.load_schools()["香港城市大学"]
    fetch = fetcher("cityu")
    name = "MA Creative Media"
    result = site.parse_program(cfg, name, site.list_programs(cfg, fetch)[name], fetch)
    assert result.values["ps_submission"] == "upload"
    assert "portfolio" in result.values["ps_extra"]
    assert result.streams == [
        "Technofutures: Theory and Culture Stream", "Influencer Studies Stream",
        "Expanded Curation Stream", "Asian Cinema and Popular Culture Stream",
    ]


def test_missing_authoritative_statement_does_not_infer_no_limit():
    cfg = site.load_schools()["香港城市大学"]

    def edit(url, html):
        return "<html><body></body></html>" if url.endswith("Applicant_Statement.html") else html

    name = "MA Communication and New Media"
    fetch = fetcher("cityu", edit)
    entry = site.list_programs(cfg, fetch)[name]
    result = site.parse_program(cfg, name, entry, fetch)
    assert result.rounds[0]["closes_on"] == "2027-02-28"
    assert "ps_word_limit" in result.pending and "ps_limit_certainty" not in result.values


def test_site_verification_is_reported_with_the_official_source():
    cfg = site.load_schools()["香港城市大学"]
    source = cfg["common_pages"][0]
    fetch = fetcher("cityu", lambda url, html: '<script src="/_Incapsula_Resource"></script>' if url == source else html)
    name = "MA Communication and New Media"
    result = site.parse_program(cfg, name, site.list_programs(cfg, fetch)[name], fetch)
    # 站点验证页按学校配置的特征在采集时识别（模块设计 2.0 第 ③ 步），这一页负责的各项都待核对
    assert result.pending["ps_word_limit"] == ("官网要求浏览器验证，系统读不到，请打开来源页面核对", source, site.UNREADABLE)
    assert {k for k, (_, page, *_) in result.pending.items() if page == source} == {
        "ps_points", "ps_word_limit", "ps_point_word_limit", "ps_answer_mode", "ps_limit_certainty", "ps_submission", "ps_extra"}


def test_a_statement_without_upload_or_extra_instructions_records_them_as_not_stated():
    cfg = site.load_schools()["香港城市大学"]
    fetch = fetcher("cityu")
    name = "MA Communication and New Media"
    result = site.parse_program(cfg, name, site.list_programs(cfg, fetch)[name], fetch)
    assert result.values["ps_submission"] == "unspecified"  # 官网未说明（Q-205）
    assert result.values["ps_extra"] is None and result.sources["ps_extra"].endswith("/Applicant_Statement.html")
