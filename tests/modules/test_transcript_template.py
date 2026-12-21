"""成绩单模板解析（ext.apply.transcript_template，Q-185、Q-238）：虚构的雅思成绩单文字，两种版式。
读考试类别、四个单项和总分、考试日期、签发日期、成绩单编号；姓名、出生日期、证件号、考生号不读。"""
from server.student_profile import transcript

LABELED = """FICTIONAL SAMPLE - NOT A REAL TEST REPORT FORM
Test Report Form            Academic
Candidate Number  000123     Centre Number  XX000
Test Date         14/MAR/2026
Listening  7.5    Reading  8.0    Writing  6.5    Speaking  7.0
Overall Band Score   7.5
Date   28/MAR/2026        Test Report Form Number  26XX000000TES000A
"""

# 仿真实成绩单的文字层：先标签后取值，听力和阅读的分数粘在一起，考试日期后紧跟考点号；含虚构的姓名与出生日期
FORM = """Test Report Form
Centre Number
Candidate Details
ZHANG SAN
Candidate ID
E12345678
Test Results
Listening Reading Writing Speaking Overall
Band
Score
CEFR
Test Report
Form NumberIssue Date
Test Date
Candidate Number
IELTS General Training
26XX123456ZHA001G
05/APR/2026XX123
09/09/2003
000456
6.07.0 6.5 5.5 6.5 B2
18/04/2026
"""


def by_item(facts):
    return {f["成绩项"]: f for f in facts}


def test_labeled_layout_reads_every_band_and_the_report_fields():
    facts = by_item(transcript.read(LABELED))
    assert {k: v["分值"] for k, v in facts.items()} == {
        "雅思听力": 7.5, "雅思阅读": 8.0, "雅思写作": 6.5, "雅思口语": 7.0, "雅思总分": 7.5}
    f = facts["雅思总分"]
    assert (f["类别"], f["成绩类型"], f["来源"], f["考试类别"]) == ("成绩", "语言成绩", "学生上传的文件", "学术类")
    assert (f["考试日期"], f["签发日期"], f["成绩单编号"]) == ("2026-03-14", "2026-03-28", "26XX000000TES000A")
    assert f["内容"] == "雅思（学术类）总分 7.5"


def test_form_layout_splits_glued_scores_and_never_reads_personal_details():
    facts = by_item(transcript.read(FORM))
    assert [facts[k]["分值"] for k in ("雅思听力", "雅思阅读", "雅思写作", "雅思口语", "雅思总分")] == [6.0, 7.0, 6.5, 5.5, 6.5]
    f = facts["雅思总分"]
    assert (f["考试类别"], f["考试日期"], f["签发日期"], f["成绩单编号"]) == ("培训类", "2026-04-05", "2026-04-18", "26XX123456ZHA001G")
    text = repr(list(facts.values()))
    for personal in ("ZHANG", "E12345678", "2003", "000456"):
        assert personal not in text


def test_text_that_is_not_an_ielts_report_does_not_match():
    assert transcript.read("虚构的成绩单：高等数学 90 分，线性代数 85 分") is None


def test_a_misread_band_score_is_not_taken_for_a_whole_band():
    """OCR 把 7.5 读成 “7-5” 等（Q-239）：分值后面紧跟连字符、逗号等不是成绩单写法，整份交大模型读，不当成 7 分。"""
    for bad in ("7-5", "7,5", "7.", "75"):
        assert transcript.read(LABELED.replace("Listening  7.5", f"Listening  {bad}")) is None, bad
