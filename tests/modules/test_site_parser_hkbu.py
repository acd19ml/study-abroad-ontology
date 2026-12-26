"""扩展点 ext.apply.site_parser 浸大解析规则（模块设计第 4 节）：用录下的页面，不连外网。
期望值来自浏览器调查（docs/sources/official-site-survey-hkbu-2026-12-19.md），Q-235 定批次与分支的写法。"""
import re

from server.program_knowledge import site

from .recorded import fetcher

HKBU = site.load_schools()["香港浸会大学"]
R05, R06, R07 = (p["name"] for p in HKBU["programs"][:3])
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
    assert r.rounds == [{"round_name": "non-local", "opens_on": "2026-10-06", "closes_on": "2027-06-07", "applicant_scope": "non_local"},
                        {"round_name": "local", "opens_on": "2026-10-06", "closes_on": "2027-07-23", "applicant_scope": "local"}]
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


def test_discovered_program_with_unpublished_admissions_items_lists_them_as_pending():
    r = parse(CHINESE, lambda url, html: html.replace("字數以不超過一千字為限", ""))  # 项目网站也没写
    assert r.season == "2027-09" and [x["closes_on"] for x in r.rounds] == ["2027-06-07", "2027-07-30"]
    assert "ps_word_limit" in r.pending
    # 项目页没写语言要求：用全校的，并标明来源范围（BR-42）
    assert "6.5" in r.values["language_requirement"] and r.scopes["language_requirement"] == "school"
    assert "ps_word_limit" not in r.values and "ps_limit_certainty" not in r.values  # 没找到不推断为没有限制
    # 教务处项目页没写 PS 篇幅：交顾问到网申系统核实（Q-252）
    assert r.pending["ps_word_limit"][0] == r.pending["ps_points"][0] == "教务处项目页没写，请在网申系统核实"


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


def test_dates_with_an_intake_prefix_and_two_applicant_deadlines_on_one_line():
    def edit(url, html):
        if "ar.hkbu" not in url:
            return html
        html = html.replace("2027 September", "2027 September (2027/28 intake)")
        html = html.replace("6 Oct 2026", "2027 September Intake: 6 Oct 2026")
        return re.sub(r"7 Jun 2027\s+\(non-local\)<br/>\s+23\s+Jul 2027\s+\(local\)",
                      "2027 September Intake: 7 Jun 2027 (non-local) / 23 Jul 2027 (local)", html)

    r = parse(R05, edit)
    assert r.season == "2027-09"
    assert [(x["round_name"], x["closes_on"]) for x in r.rounds] == [
        ("non-local", "2027-06-07"), ("local", "2027-07-23")
    ]


def test_chinese_literature_curriculum_uses_the_department_page():
    result = parse(CHINESE)
    assert "CHI 7011" in result.values["curriculum"]
    assert "CHI 7390" in result.values["curriculum"]
    assert result.sources["curriculum"].startswith("https://chi.hkbu.edu.hk/")


MFA = "Master of Fine Arts (MFA) in Cinematic Arts and Creative Practice"
PS = ("ps_word_limit", "ps_points", "ps_limit_certainty")


def test_the_programmes_own_site_supplies_the_statement_length_the_registry_leaves_out():
    chinese = parse(CHINESE)
    assert (chinese.values["ps_word_limit"], chinese.values["ps_limit_certainty"]) == (1000, "found")
    assert chinese.sources["ps_word_limit"].startswith("https://chi.hkbu.edu.hk/") and set(PS) & set(chinese.pending) == {"ps_points"}
    film = site.parse_program(HKBU, MFA, site.entry_page(HKBU, MFA, None), fetcher("hkbu"))
    assert film.values["ps_word_limit"] == 2000
    assert film.values["ps_points"] == "outlining the applicant’s academic interests and objectives"
    assert not set(PS) & set(film.pending)


def test_the_registrys_own_length_is_kept_over_the_programme_site():
    others = "<p><b>Others</b></p><p>A personal statement of not more than 300 words on their aims.</p>"
    r = parse(CHINESE, lambda url, html: html.replace("</li></ol></div></div></div>", f"</li></ol>{others}</div></div></div>") if "//ar." in url else html)
    assert (r.values["ps_word_limit"], r.values["ps_points"]) == (300, "their aims")
    assert r.sources["ps_word_limit"].startswith("https://ar.hkbu.edu.hk/")


def test_a_statement_page_that_needs_a_browser_is_named_for_whoever_checks_it():
    name = "Master of Science (MSc) in Operational Research & Business Statistics"
    page = "https://www.math.hkbu.edu.hk/orbs"
    r = site.parse_program(HKBU, name, "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-fine-arts-mfa-in-cinematic-arts-and-creative-practice", fetcher("hkbu"))
    assert r.pending["ps_word_limit"].page == page and "浏览器" in r.pending["ps_word_limit"].reason


def test_environmental_programme_schedule_reads_courses_from_its_own_site():
    fetch = fetcher("hkbu")
    name = "Master of Science (MSc) in Environmental and Public Health Management"
    entry = site.entry_page(HKBU, name, None)
    result = site.parse_program(HKBU, name, entry, fetch)
    assert result.season == "2027-09"
    assert "EPHM7110 Principles of Environmental Management" in result.values["curriculum"]
    assert result.sources["curriculum"] == "https://ephm.hkbu.edu.hk/en/programme-schedule.html"


def test_full_month_names_and_applicant_labels_are_parsed():
    def edit(url, html):
        if "ar.hkbu" in url:
            return re.sub(r"7 Jun 2027\s+\(non-local\)<br/>\s+23\s+Jul 2027\s+\(local\)",
                          "Non-local applicants: 28 February 2027<br/>Local applicants: 28 February 2027", html)
        return html

    result = parse(R05, edit)
    assert [(x["round_name"], x["closes_on"]) for x in result.rounds] == [
        ("non-local", "2027-02-28"), ("local", "2027-02-28"),
    ]


def test_data_analytics_reads_the_minimum_language_scores_from_the_admissions_page():
    entry = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-science-msc-in-data-analytics-and-artificial-intelligence"
    name = "Master of Science (MSc) in Data Analytics and Artificial Intelligence"
    result = site.parse_program(HKBU, name, entry, fetcher("hkbu"))
    assert result.season == "2027-09"
    assert result.min_conditions == {"托福总分": 74, "雅思总分": 6.0}
    assert result.sources["min_conditions"] == entry


def test_journalism_two_column_table_preserves_the_course_name():
    url = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-arts-ma-in-international-journalism-studies"
    name = "Master of Arts (MA) in International Journalism Studies"
    fetch = fetcher("hkbu")
    result = site.parse_program(HKBU, name, url, fetch)
    assert "JOUR7010 International Relations Theory and Practice（3 学分）" in result.values["curriculum"]


def test_film_and_data_analytics_read_their_department_curricula():
    fetch = fetcher("hkbu")
    cases = [
        ("Master of Fine Arts (MFA) in Cinematic Arts and Creative Practice", "CTV 7101 Introduction to Film Production"),
        ("Master of Science (MSc) in Data Analytics and Artificial Intelligence", "Python for Data Analytics and Artificial Intelligence"),
    ]
    for name, course in cases:
        result = site.parse_program(HKBU, name, site.entry_page(HKBU, name, None), fetch)
        assert course in result.values["curriculum"]


def test_applied_accounting_rounds_keep_the_two_deadlines_in_the_third_round():
    r = site.parse_program(
        HKBU, "Master of Science (MSc) in Applied Accounting and Finance",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-science-msc-in-applied-accounting-and-finance",
        fetcher("hkbu"),
    )
    assert [(x["round_name"], x["closes_on"]) for x in r.rounds] == [
        ("1st round (local & non-local)", "2027-02-28"),
        ("2nd round (local & non-local)", "2027-04-30"),
        ("3rd round (non-local)", "2027-06-07"),
        ("3rd round (local)", "2027-07-30"),
    ]


def test_visual_arts_rounds_keep_local_clearing_round_and_exclude_interviews():
    r = site.parse_program(
        HKBU, "Master of Arts (MA) in Visual Arts",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-arts-ma-in-visual-arts",
        fetcher("hkbu"),
    )
    assert [(x["round_name"], x["closes_on"]) for x in r.rounds] == [
        ("Round 1", "2026-12-31"),
        ("Round 2", "2027-04-23"),
        ("Clearing Round (for local only)", "2027-07-15"),
    ]
    assert r.streams == ["Studio & Media Arts (SMA)", "Craft & Design (CD)"]


def test_human_resources_admissions_accepts_inline_headings_without_losing_content():
    r = site.parse_program(
        HKBU, "Master of Human Resources Management (MHRM)",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-human-resources-management-mhrm",
        fetcher("hkbu"),
    )
    assert "recognised bachelor’s degree" in r.values["min_requirements"]
    assert r.values["language_requirement"].startswith("If English was not the medium")
    assert r.min_conditions == {"托福总分": 79, "雅思总分": 6.5}


def test_social_work_reads_curriculum_from_the_official_programme_tab():
    result = site.parse_program(
        HKBU, "Master of Social Work (MSW)",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-social-work-msw",
        fetcher("hkbu"),
    )
    assert "Mental Health Practice Concentration" in result.values["curriculum"]
    assert result.sources["curriculum"] == "https://sowk.hkbu.edu.hk/en/programmes/master-of-social-work.html"


def test_business_curriculum_reads_course_names_in_collapsed_sections():
    result = site.parse_program(
        HKBU, "Master of Human Resources Management (MHRM)",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-human-resources-management-mhrm",
        fetcher("hkbu"),
    )
    assert "Reward Management" in result.values["curriculum"]
    assert "HR Digital Transformation" in result.values["curriculum"]
    assert result.sources["curriculum"] == "https://mhrm.hkbu.edu.hk/programme/curriculum.html"


def test_curriculum_layout_change_stays_pending():
    fetch = fetcher("hkbu", lambda url, html: "<main>Programme</main>" if url.startswith("https://mhrm.") else html)
    entry = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-human-resources-management-mhrm"
    result = site.parse_program(HKBU, "Master of Human Resources Management (MHRM)", entry, fetch)
    assert "curriculum" not in result.values
    assert result.pending["curriculum"] == (
        "院系课程页未匹配到已配置的课程区块",
        "https://mhrm.hkbu.edu.hk/programme/curriculum.html",
        site.UNREADABLE,
    )


def test_explicit_personal_statement_limit_and_topic_in_an_admissions_list():
    url = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-science-msc-in-business-management"
    result = site.parse_program(HKBU, "Master of Science (MSc) in Business Management", url, fetcher("hkbu"))
    assert result.values["ps_word_limit"] == 500
    assert result.values["ps_points"] == "their motivation to study the programme"
    assert result.sources["ps_points"] == url


def test_music_curriculum_reads_the_2027_pathway_from_the_public_page_data():
    result = site.parse_program(
        HKBU, "Master of Arts (MA) in Music",
        "https://ar.hkbu.edu.hk/tpg-admissions/programmes/master-of-arts-ma-in-music",
        fetcher("hkbu"),
    )
    assert "Performance Pathway (Available for cohorts admitted from September 2027 onwards)" in result.values["curriculum"]
    assert result.sources["curriculum"] == "https://mus.hkbu.edu.hk/programmes/master"


def test_executive_mba_uses_the_facultys_curriculum_table():
    url = "https://ar.hkbu.edu.hk/tpg-admissions/programmes/executive-master-of-business-administration-business-communication-in-the-ai-age"
    name = "Executive Master of Business Administration (Business + Communication in the AI Age)"
    result = site.parse_program(HKBU, name, url, fetcher("hkbu"))
    assert "战略创新实验室" in result.values["curriculum"]
    assert "工作坊系列 (4 选2)" in result.values["curriculum"]
    assert result.sources["curriculum"] == "https://emba.hkbu.edu.hk/Programme/Curriculum.html"
