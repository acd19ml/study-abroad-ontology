"""ext.apply.split_answers 回答切分（Q-201）：有标题、标题措辞略有差异、没有标题三类。"""
from server.ps.extensions.split_answers import split_answers

POINTS = "1. Why do you choose this programme?\n2. Describe your career plan after graduation."


def test_headings_as_given_split_into_answers():
    body = ("Why do you choose this programme?\nIt fits my background.\nI like data.\n\n"
            "Describe your career plan after graduation.\nI will work in a bank.")
    assert split_answers(body, POINTS) == ["It fits my background.\nI like data.", "I will work in a bank."]


def test_headings_with_slightly_different_wording_case_and_punctuation_still_match():
    body = ("Q1: why did you choose this programme\nIt fits my background.\n"
            "2) DESCRIBE YOUR CAREER PLAN AFTER GRADUATION:\nI will work in a bank.")
    assert split_answers(body, POINTS) == ["It fits my background.", "I will work in a bank."]


def test_without_headings_the_whole_text_is_returned_for_manual_split():
    body = "I have always loved finance. After graduation I will work in a bank."
    assert split_answers(body, POINTS) == [body]
