"""理大、浸大全校入学要求页上的一般入学资格（Q-273）。"""
import pytest

from server.program_knowledge import site
from server.program_knowledge.extensions.site_parsers import hkbu, polyu

POLYU = ["General Entrance Requirements", "The basic requirement is a Bachelor's degree.", "English Language Requirement",
         "An overall score of 80 or above in the Test of English as a Foreign Language (TOEFL) Internet-based test;",
         "An Overall Band score of 6.0 or above in the International English Language Testing System (IELTS) Academic module."]
HKBU = ["Academic Qualification Requirements", "Applicants should normally hold:", "a Bachelor's degree for admission to a Taught Postgraduate degree programme; or",
        "Language Proficiency Requirements", "TOEFL (Internet-based)*: 79; or", "IELTS (Academic): Overall Band at 6.5."]


@pytest.mark.parametrize("school,rows,expected", [(polyu, POLYU, POLYU[1]), (hkbu, HKBU, "\n".join(HKBU[1:3]))])
def test_the_general_entrance_requirements_are_read(school, rows, expected):
    out = site.Parsed()
    school.admission("".join(f"<p>{r}</p>" for r in rows), "https://example.test/", out)
    assert out.values["min_requirements"] == expected and "language_scores" in out.sources


@pytest.mark.parametrize("school,rows", [(polyu, POLYU), (hkbu, HKBU)])
def test_a_changed_layout_leaves_only_the_entrance_requirements_for_checking(school, rows):
    out = site.Parsed()
    school.admission("".join(f"<p>{r}</p>" for r in rows[1:]), "https://example.test/", out)
    assert "min_requirements" in out.pending and "language_scores" in out.sources
