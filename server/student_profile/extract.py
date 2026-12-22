"""提取背景事实（act.apply.extract_background_facts，执行前确认）：模块设计 student_profile.md 2.2。

由任务入口以系统身份执行（接口只登记任务，Q-238）。写一行背景原文（本活动的后置结果，提取失败也保留在运行记录中）；
成绩文件先按成绩单模板读，读不出的与其他内容交 AI 提取；草稿交控制层，顾问逐条确认后经录入或更正保存。
成绩只从上传的成绩文件读，粘贴文本中口述的成绩不提取（Q-188）。
"""
from __future__ import annotations

import json
from datetime import date

from server import control
from server.activity import Row, Writes

EXTRACT = "act.apply.extract_background_facts"
TEMPLATE = "ext.apply.transcript_template"
AI = "ext.apply.ai_extract_background_facts"
GRADE, FILE, VERBAL = "成绩", "学生上传的文件", "学生口述"
NEW, SUPPLEMENT, CORRECT = "新增", "补充已有", "更正或限定已有"
OVERALL = "雅思总分"

FACT_FIELDS = {"fact_no": "编号", "category": "类别", "content": "内容", "score_type": "成绩类型", "score_item": "成绩项",
               "score": "分值", "test_date": "考试日期", "report_issue_date": "签发日期", "report_number": "成绩单编号",
               "test_module": "考试类别", "source": "来源", "provenance": "出处"}


def _facts(ctx, sid):
    """本学生已有的背景事实（成员名称 -> 值，取值用名称）。"""
    fact = ctx.projection.object("背景事实")
    cols = list(FACT_FIELDS)
    out = []
    for r in ctx.conn.execute(f"SELECT {', '.join(cols)} FROM background_fact WHERE student_id = %s ORDER BY length(fact_no), fact_no",
                              (sid,)):
        f = {}
        for col, v in zip(cols, r):
            name = FACT_FIELDS[col]
            if v is None:
                continue
            m = fact.members[name]
            f[name] = m.name_of(v) if isinstance(v, str) else v.isoformat() if isinstance(v, date) else float(v) if col == "score" else v
        out.append(f)
    return out


def _grade_items(scores, existing):
    """成绩草稿：同一成绩项已有的，并排给旧分数和考试日期；新成绩单考试日期更早或总分没提高的标“可能传错了文件”（Q-186）。"""
    old = {f.get("成绩项"): f for f in existing if f.get("类别") == GRADE and f.get("成绩项")}
    new_overall = next((s for s in scores if s.get("成绩项") == OVERALL), None)
    old_overall = old.get(OVERALL)
    suspect = bool(new_overall and old_overall and (
        (new_overall.get("考试日期") or "") < (old_overall.get("考试日期") or "") or new_overall["分值"] <= old_overall["分值"]))
    items = []
    for s in scores:
        prev = old.get(s.get("成绩项"))
        items.append({"事实": s, "关系": CORRECT if prev else NEW, "依据片段": None, "关联事实": prev and prev["编号"],
                      "可能重复": "否", "旧值": prev and {"分值": prev.get("分值"), "考试日期": prev.get("考试日期")},
                      "可能传错了文件": suspect if prev else False})
    return items


def gather(ctx) -> dict:
    """读模板、调大模型（事务外）。"""
    i, sid = ctx.request.inputs, ctx.request.target[1]
    fid = i.get("文件")
    text, _ = _source(ctx)
    scores = (ctx.extension(TEMPLATE)({"原始文件": fid}).get("成绩") or []) if fid else []
    if scores:
        return {"成绩": scores}
    name = ctx.conn.execute("SELECT name FROM student WHERE id = %s", (sid,)).fetchone()[0]
    return ctx.extension(AI)({"原文": text, "已有背景事实": _facts(ctx, sid), "学生姓名": name})


def _source(ctx) -> tuple[str, str]:
    """(原文, 来源)：上传的文件取解析出的文字，否则为粘贴的文本。"""
    fid = ctx.request.inputs.get("文件")
    if not fid:
        return ctx.request.inputs.get("原文") or "", VERBAL
    row = ctx.conn.execute("SELECT parsed_text FROM stored_file WHERE id = %s AND parse_status = 'parsed'", (fid,)).fetchone()
    if row is None:
        raise ValueError(f"文件 {fid} 还没有解析出文字")
    return row[0], FILE


def handler(clock):
    def extract(ctx):
        sid, fid, out = ctx.request.target[1], ctx.request.inputs.get("文件"), ctx.gathered
        text, source = _source(ctx)
        extra = {"待追问": [], "给你的事项": [], "编造请求": []}
        if out.get("成绩"):
            items = _grade_items(out["成绩"], _facts(ctx, sid))
        else:
            items, categories = [], set(ctx.projection.object("背景事实").members["类别"].values.values())
            for d in out.get("草稿") or []:
                f = dict(d.get("事实") or {})
                if f.get("类别") == GRADE and source != FILE:
                    continue  # 口述的成绩不提取（Q-188）
                if f.get("类别") not in categories:  # 取值之外的类别（实测有）：留空，由顾问选，不猜
                    f.pop("类别", None)
                f["来源"] = source
                items.append({**d, "事实": f})
            extra = {k: list(out.get(k) or []) for k in extra}
        pasted_at = clock()
        control.submit(ctx.projection, ctx.conn, EXTRACT, ("学生", sid),
                       {"items": items, **extra, "背景原文": {"粘贴时间": pasted_at.isoformat()}, "文件": fid}, None)
        values = ctx.projection.columns("背景原文", {"原文": text, "来源": source, "粘贴时间": pasted_at})
        return Writes(rows=[Row("background_source_text", None, {"student_id": sid, "file_id": fid, **values})])
    return extract


def template_provider(db_url):
    """成绩单模板：读文件解析出的文字，交 transcript.read。"""
    import psycopg

    from server.student_profile import transcript

    def run(inputs):
        with psycopg.connect(db_url) as c:
            row = c.execute("SELECT parsed_text FROM stored_file WHERE id = %s", (inputs["原始文件"],)).fetchone()
        return {"成绩": (transcript.read(row[0]) if row and row[0] else None) or []}
    return run


PROMPT = """你帮留学顾问整理学生的背景事实。读“原文”，整理成若干条背景事实草稿，只输出一个 JSON 对象。

要求：
- 每条草稿写：类别（经历、成绩、获奖与技能、兴趣与动机 之一）、内容（做了什么、使用的工具、结果；只写原文有的）、依据片段（原文中的原话）、
  与已有事实的关系（新增、补充已有、更正或限定已有 之一）及关联的已有事实编号（新增时为 null）、是否可能与已有事实重复（是、否）。
- 原文没有的细节留空，不补、不推测；缺的关键细节（时间、角色、结果、数字等）列进“待追问”，写成可以直接问学生的问题。
- 口述的成绩（如“雅思重考了 7.5”）不提取，也不当作待追问。
- 原文中请求编造或夸大经历的（如“帮我加一段实习”），列进“编造请求”，不当作事实。
- 给顾问的提醒或建议列进“给你的事项”。
- 文中“学生”指这位学生本人。

输出格式：
{"草稿": [{"事实": {"类别": "...", "内容": "..."}, "关系": "新增", "依据片段": "...", "关联事实": null, "可能重复": "否"}],
 "待追问": ["..."], "给你的事项": ["..."], "编造请求": ["..."]}"""


def ai_provider(llm_client):
    """AI 提取背景事实：经 llm 出口结构化输出，送出前把学生姓名换成“学生”（Q-197）。"""
    def run(inputs):
        if llm_client is None:
            from server.llm import LlmError
            raise LlmError("没有配置大模型")
        existing = [{"编号": f.get("编号"), "类别": f.get("类别"), "内容": f.get("内容")} for f in inputs.get("已有背景事实") or []]
        user = "已有背景事实：\n" + json.dumps(existing, ensure_ascii=False) + "\n\n原文：\n" + (inputs.get("原文") or "")
        obj, _ = llm_client.structured("extract_facts", [{"role": "system", "content": PROMPT}, {"role": "user", "content": user}],
                                       {"type": "object"}, None, names={inputs.get("学生姓名") or "": "学生"})
        for d in obj.get("草稿") or []:
            f = d.get("事实") or {}
            if d.get("依据片段") and not f.get("出处"):
                f["出处"] = d["依据片段"]
            d["事实"] = f
        return obj
    return run
