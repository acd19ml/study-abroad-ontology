"""扩展点 ext.apply.site_parser 浸大解析规则（模块设计第 4 节）：用录下的页面，不连外网。
期望值来自浏览器调查（docs/sources/official-site-survey-hkbu-2026-12-19.md），Q-235 定批次与分支的写法。"""
from server.program_knowledge import site

from .recorded import fetcher

HKBU = site.load_schools()["香港浸会大学"]
R05, R06, R07 = (p["name"] for p in HKBU["programs"])
CHINESE = "Master of Arts (MA) in Chinese Literature, Language and Culture"


def parse(name, edit=None):
    entry = site.entry_page(HKBU, name, site.list_programs(HKBU, fetcher("hkbu")).get(name))
    return site.parse_program(HKBU, name, entry, fetcher("hkbu", edit))


def test_list_page_gives_program_names_and_entry_pages():
    found = site.list_programs(HKBU, fetcher("hkbu"))
    assert set(found) == {R05, R06, R07, CHINESE}
    assert found[CHINESE] == "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-arts-ma-in-chinese-literature-language-and-culture"


def test_configured_program_reads_season_rounds_limits_and_conditions():
    r = parse(R05)
    assert r.season == "2027-09" and r.pending == {}
    assert r.rounds == [{"round_name": "non-local", "opens_on": "2026-10-06", "closes_on": "2027-06-07"},
                        {"round_name": "local", "opens_on": "2026-10-06", "closes_on": "2027-07-23"}]
    assert r.values["ps_word_limit"] == 500 and r.values["ps_limit_certainty"] == "found"
    assert r.values["ps_points"] == "outlining the applicant's interests, and present knowledge/understanding of the field of the study"
    assert r.values["ps_submission"] == "fill_in"  # 学校配置
    assert r.min_conditions == {"托福总分": 79, "雅思总分": 6.5}
    assert r.streams == [""] and "A.F.7410" in r.values["curriculum"]
    # 材料要求的类别由解析规则标出：PS 一条，其余为其他（Q-241）
    ps = [m["material"] for m in r.materials if m["category"] == "ps"]
    assert len(ps) == 1 and ps[0].startswith("Personal statement")
    assert len(r.materials) > 1 and all(m["category"] in ("ps", "other") for m in r.materials)
    assert r.sources["ps_word_limit"].startswith("https://ar.hkbu.edu.hk/")


def test_concentration_is_a_stream_next_to_no_concentration():
    r = parse(R06)
    assert r.streams == ["不选方向", "Interactive Media Concentration"]
    assert r.values["ps_points"] == "outlining the applicant’s academic interests and objectives"


def test_discovered_program_without_structure_page_lists_affected_items_as_pending():
    r = parse(CHINESE)
    assert r.season == "2027-09" and [x["closes_on"] for x in r.rounds] == ["2027-06-07", "2027-07-30"]
    assert {"curriculum", "language_requirement", "ps_word_limit"} <= set(r.pending)
    assert "ps_word_limit" not in r.values and "ps_limit_certainty" not in r.values  # 没找到不推断为没有限制


def test_redesigned_page_only_marks_the_items_it_can_no_longer_read():
    r = parse(R07, edit=lambda url, html: html.replace("(non-local)", "(nonlocal)") if "ar.hkbu" in url else html)
    assert set(r.pending) == {"rounds"} and r.values["ps_word_limit"] == 500


def test_unreachable_page_marks_its_items_pending_and_keeps_the_rest():
    r = site.parse_program(HKBU, R05, site.entry_page(HKBU, R05, None),
                           fetcher("hkbu", edit=lambda url, html: (_ for _ in ()).throw(TimeoutError()) if "structure" in url else html))
    assert set(r.pending) == {"curriculum"} and r.values["ps_word_limit"] == 500


def test_links_outside_the_school_config_are_not_fetched():
    f = fetcher("hkbu")
    site.list_programs(HKBU, f)
    assert not site.allowed(HKBU, "https://evil.example/tpg-admissions/programmes/x")
    assert all(site.allowed(HKBU, u) for u in f.calls)
