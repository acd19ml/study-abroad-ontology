"""ext.apply.split_by_applicant（rule.apply.by_applicant，US-0401-AC12）：官网的各种写法各一例，金额为虚构。"""
import pytest

from server.program_knowledge.extensions.by_applicant import split

ANYONE = [(None, None)]


def two(local, non_local):
    return [("local", local), ("non_local", non_local)]


@pytest.mark.parametrize("text, expected", [
    ("Local: HK$1,000 Non-local: HK$2,000", two("HK$1,000", "HK$2,000")),
    ("Local students - HK$1,000\nNon-local students - HK$2,000", two("HK$1,000", "HK$2,000")),
    ("Non-local students: HK$2,000\nLocal students: HK$1,000\nFees are subject to change.", two("HK$1,000", "HK$2,000")),
    ("The fee is HK$1,000 for local students and HK$2,000 for non-local students.", two("HK$1,000", "HK$2,000")),
    ("Fee - HKD $1,000 (Local) / HKD $2,000 (Non-local)", two("HKD $1,000", "HKD $2,000")),
    ("Application fee for local and non-local applicants is HK$300 and HK$400 per programme choice.", two("HK$300", "HK$400")),
    ("本地生申請費用為$400，非本地生申請費用為$500。", two("申請費用為$400", "申請費用為$500")),
    ("本地生︰港幣十四萬元正\n非本地生︰港幣十八萬元正", two("港幣十四萬元正", "港幣十八萬元正")),
    ("Local Applicants: HK$3 (January); HK$4 (September)\nNon-local Applicants: HK$4 (January); HK$5 (September)",
     two("HK$3 (January); HK$4 (September)", "HK$4 (January); HK$5 (September)")),
    ("For local students\nHK$10 per credit\nFor non-local students\nHK$20 per credit\nNo fee for the 1-credit subject.", two("HK$10 per credit", "HK$20 per credit")),
    ("Local Students\nNon-local Students\n甲组\nHK$1,000\nHK$2,000\n乙组\nHK$3,000\nHK$4,000", two("甲组：HK$1,000\n乙组：HK$3,000", "甲组：HK$2,000\n乙组：HK$4,000")),
    ("Local Applicants\nAny discipline.\nChinese Mainland and Overseas Applicants\nA relevant discipline; or\nan equivalent.", two("Any discipline.", "A relevant discipline; or\nan equivalent.")),
])
def test_the_two_are_told_apart(text, expected):
    assert split(text) == expected


@pytest.mark.parametrize("text", [
    "Non-local applicants whose degree was taught in another language are required to have IELTS 6.",
    "One-page (for non-local applicants only)",
])
def test_an_item_asked_of_one_kind_only_says_which(text):
    assert split(text) == [("non_local", None)]


@pytest.mark.parametrize("text", [
    "HK$1,000",
    "HK$9,400 per credit for both local and non-local students",
    "Local and non-local applicants pay the same level of tuition fee.",
    "香港本地生: 港币 1,000\n非香港本地生: 港币 1,000",
    "hold a degree from a local or non-local institution",
    "Non-local degrees are accepted if equivalent to a recognised local degree.",
])
def test_no_difference_is_open_to_anyone(text):
    assert split(text) == ANYONE


@pytest.mark.parametrize("text", [
    "Applicants need IELTS 6.\nNon-local Applicants\nPersons holding a visa are classified as non-local applicants:\nLocal Applicants\nPersons holding an identity card are classified as local applicants:",
    "Local students will be required to present their identity card upon registration.",
])
def test_what_cannot_be_told_apart_is_left_to_the_original_text(text):
    assert split(text) == []
