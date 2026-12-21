"""上传前预览（模块设计 ps.md 第 3 节，Q-210）：按正文和适用的要求给出识别的语言、切分的回答、计数和是否超长的预判；
不写库。是否超长与检查同一口径（rules.compute），只是版本还没有，计数作为给定的值。"""
from __future__ import annotations

import re

from server import rules
from server.ps import OVER_LIMIT, counts
from server.ps.extensions.split_answers import split_answers

PER_POINT = "per_point"  # 项目要求.PS 作答方式：按要点分别作答（取值编号）
_CJK = re.compile(r"[\u4e00-\u9fff]")


def language(body: str) -> str:
    """发布 1 只上传英文稿（Q-228）：汉字占可见字符三成以上的认作中文，由页面提示。"""
    visible = [ch for ch in body if not ch.isspace()]
    return "中文" if visible and len(_CJK.findall(body)) / len(visible) >= 0.3 else "英文"


def preview(p, conn, application_id, body: str, names: dict) -> dict:
    mode, points = conn.execute(
        "SELECT r.ps_answer_mode, r.ps_points FROM application a JOIN program_requirement r ON r.id = a.program_requirement_id"
        " WHERE a.id = %s", (application_id,)).fetchone()
    answers = split_answers(body, points) if mode == PER_POINT else []
    (words, chars), per = counts(body, answers)
    given = {"PS 版本.词数": words, "PS 版本.字符数": chars,
             "PS 版本.PS 回答": [{"PS 回答.词数": w} for w, _ in per]}
    fv, basis = rules.compute(p, OVER_LIMIT, ("申请", str(application_id)), conn, given)
    return {"language": language(body), "word_count": words, "char_count": chars,
            "answers": [{"seq": n, "answer_text": a, "word_count": w} for n, (a, (w, _)) in enumerate(zip(answers, per), 1)],
            "over_limit": {"value": names.get(fv.value, fv.value), "basis": basis}}
