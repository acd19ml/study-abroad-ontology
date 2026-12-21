"""成绩单模板解析（ext.apply.transcript_template，Q-185）：从成绩文件的文字确定性读出成绩项和分值，前期以雅思成绩单示范。

只读考试类别、听说读写四个单项和总分、考试日期、签发日期、成绩单编号；姓名、出生日期、证件号、考生号不读。
兼容两种文字层版式：标签后跟分值（“Listening 7.5”），以及表单版式（先列标签，分值成行在后，听力与阅读可能粘连）。
签发日期取考试日期当天或之后的日期；早于考试日期的日期（如出生日期）一律不读。日期统一为年-月-日。
"""
from __future__ import annotations

import re
from datetime import date, datetime

BANDS = [("Listening", "听力"), ("Reading", "阅读"), ("Writing", "写作"), ("Speaking", "口语"), ("Overall", "总分")]
BAND = r"(?:[0-9]\.[05]|[0-9])"
TRF = re.compile(r"\b(\d{2}[A-Z]{2}\d{6}[A-Z]{3}\d{3}[A-Z])\b")
TEST_DATE = re.compile(r"(\d{1,2}/[A-Z]{3}/\d{4})")
NUM_DATE = re.compile(r"^\s*(\d{1,2}/\d{1,2}/\d{4})\s*$", re.M)
WORD_DATE = re.compile(r"\bDate\s+(\d{1,2}/[A-Z]{3}/\d{4})")


def _mon(s):
    return datetime.strptime(s.title(), "%d/%b/%Y").date()


def _scores(text):
    labeled = {}
    for en, _ in BANDS:
        # 分值后紧跟数字、点、逗号、连字符的不是成绩单写法（如 OCR 把 7.5 读成 “7-5”），不当成整数分（Q-239）
        m = re.search(en + r"(?:\s+Band)?(?:\s+Score)?\s+(" + BAND + r")(?![0-9.,\-])", text)
        if m:
            labeled[en] = float(m.group(1))
    if len(labeled) == len(BANDS):
        return labeled
    for line in text.splitlines():  # 表单版式：五个分值加 CEFR 等级成一行，单项之间可能没有空格
        m = re.fullmatch(r"\s*((?:" + BAND + r"\s*){5})\s*[ABC][12]\s*", line)
        if m:
            vals = re.findall(r"[0-9]\.[05]|[0-9]", m.group(1))
            if len(vals) == 5:
                return {en: float(v) for (en, _), v in zip(BANDS, vals)}
    return None


def read(text: str) -> list[dict] | None:
    """返回成绩类背景事实（成员名称 -> 值，取值用名称）；不是雅思成绩单或读不全时返回 None（交大模型读，Q-193）。"""
    if "IELTS" not in text and "Test Report Form" not in text:
        return None
    scores, trf, td = _scores(text), TRF.search(text), TEST_DATE.search(text.replace("Date   ", "Date "))
    if not scores or not td:
        return None
    test_date = _mon(td.group(1))
    later = [d for d in [_mon(x) for x in WORD_DATE.findall(text)] + [datetime.strptime(x, "%d/%m/%Y").date()
                                                                     for x in NUM_DATE.findall(text)] if d >= test_date]
    later = [d for d in later if d != test_date] or later
    issue: date | None = min(later) if later else None
    module = "培训类" if "General Training" in text else "学术类" if "Academic" in text else None
    common = {"类别": "成绩", "成绩类型": "语言成绩", "来源": "学生上传的文件", "考试类别": module,
              "考试日期": test_date.isoformat(), "签发日期": issue.isoformat() if issue else None,
              "成绩单编号": trf.group(1) if trf else None}
    label = f"雅思（{module}）" if module else "雅思"
    return [{**common, "成绩项": f"雅思{zh}", "分值": scores[en], "内容": f"{label}{zh} {scores[en]:g}"} for en, zh in BANDS]
