"""理大官网解析规则，用保存的官方页面片段验证。"""
from server.program_knowledge import site

from .recorded import fetcher


def test_bilingual_corporate_communication_uses_admissions_and_department_pages():
    cfg = site.load_schools()["香港理工大学"]
    fetch = fetcher("polyu")
    name = "Master of Arts in Bilingual Corporate Communication"
    entry = site.list_programs(cfg, fetch)[name]
    result = site.parse_program(cfg, name, entry, fetch)
    assert result.season == "2027-09"
    assert [(r["round_name"], r["closes_on"]) for r in result.rounds] == [
        ("Early Round", "2026-10-20"), ("Main Round", "2027-02-25"),
    ]
    assert [(m["material"], m["category"], m["necessity"]) for m in result.materials][-1] == ("Personal Statement", "ps", "required")
    assert "CBS5401" in result.values["curriculum"]
    assert "6.0" in result.values["language_requirement"]
    assert result.sources["language_requirement"].endswith("/admission-requirements-tpg")
    assert "ps_word_limit" in result.pending and "ps_word_limit" not in result.values
