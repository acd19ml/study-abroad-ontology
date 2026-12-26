"""理大招生页（全部项目同一版式）、全校招生说明和院系课程页（Q-183、Q-266）。
全校“附加文件”页与各项目页的材料清单逐条相同（2026-12-22 核对 123 个项目），只读项目页。"""
import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ...site import NOT_MODELED, UNCLEAR
from .wording import between, clean, copies, exemption, language_scores, length, lines, necessity, picked, word_limit

DETAILS = ["program_name", "programme_code", "offering_unit", "study_mode", "teaching_language", "credits", "tuition_fee", "scholarships",
           "interview", "pre_entry_courses", "programme_features", "career_prospects", "non_local_limits", "contact_email"]
LANGUAGE = ["language_requirement", "language_scores", "language_need", "language_exemption"]
PS = ["ps_points", "ps_word_limit", "ps_limit_certainty"]
ITEMS = {
    "study_programme": ["season", "rounds", "min_requirements", "materials", "documents", "curriculum", *PS, *DETAILS, *LANGUAGE],
    "bcc_curriculum": ["curriculum"],
    "admission": ["min_requirements", *LANGUAGE, "min_conditions"],
}
REQUIRED = ["curriculum", "language_requirement"]
STATEMENT = "Personal Statement"
WRITTEN = re.compile(r"proposal|portfolio|statement|essay|letter of interest|study plan", re.I)
ONLY_NEEDED = re.compile(r"(?:\(?optional\)?|required|compulsory|personal statement|[ .()])*", re.I)
ABOUT = re.compile(r"reason|introduc|aspiration|indicat|demonstrat|reflect|topic|goal|background|discuss|describ|explain", re.I)
AUDIENCES = (("non-local", "non_local"), ("local", "local"))


def list_programs(html, url):
    found = {}
    for link in BeautifulSoup(html, "html.parser").select("a.programme[href]"):
        title = link.select_one(".title")
        if not title:
            continue
        parts = title.get_text(" ", strip=True).split(" - ")
        if len(parts) == 3:
            found[f"{parts[2]} in {parts[0]}"] = urljoin(url, str(link["href"]))
    return found


def _rounds(soup):
    """本地、非本地日期相同的合为一批，不同的分开记并标明适用申请人；读不全时为空。"""
    by_audience = {}
    boxes = [(audience, box.select_one(".deadline")) for key, audience in AUDIENCES for box in soup.select(f"div.{key}")]
    if not any(node for _, node in boxes):  # 没有按申请人分栏
        boxes = [(audience, node) for node in soup.select(".deadline") for _, audience in AUDIENCES]
    for audience, node in boxes:
        if node is not None:
            text = node.get_text("\n", strip=True)
            found = re.findall(r"^([\w ]+ Round):\s*(\d{4}-\d{2}-\d{2})$", text, re.M)
            single = re.findall(r"\b\d{1,2}-[A-Z][a-z]{2}-\d{4}\b", text)
            if not found and len(single) == 1:  # 不分批，只写一个日期
                found = [("Application Deadline", datetime.strptime(single[0], "%d-%b-%Y").date().isoformat())]
            if found:
                by_audience.setdefault(audience, []).extend(x for x in found if x not in by_audience.get(audience, []))
    local, other = by_audience.get("local", []), by_audience.get("non_local", [])
    for listed in (local, other):
        if len({n for n, _ in listed}) != len(listed):
            return []  # 同一批次写了两个日期
    if sorted(local) == sorted(other):
        return [{"round_name": n, "closes_on": d} for n, d in local]
    if not local or not other:
        only = "local" if local else "non_local"
        return [{"round_name": n, "closes_on": d, "applicant_scope": only} for n, d in local or other]
    return [{"round_name": f"{n} ({label})", "closes_on": d, "applicant_scope": a}
            for label, a, listed in (("Local", "local", local), ("Non-local", "non_local", other)) for n, d in listed]


def study_programme(html, url, out):
    soup = BeautifulSoup(html, "html.parser")

    def part(name):
        return soup.select_one(f".field--field-prog-{name} .field__item")

    def text(name):
        return "\n".join(lines(part(name))) or None

    cells = [(c.select_one(".text"), c.select_one(".data")) for c in soup.select(".table-container .column")]
    facts = {clean(name.get_text()): clean(data.get_text(" ")) for name, data in cells if name and data}
    season = re.search(r"\bSept (\d{4}) Entry\b", facts.get("ENTRY", "") or " ".join(
        d.get_text(" ") for d in soup.select(".deadline")))
    if season:
        out.set("season", f"{season[1]}-09", url)
    else:
        out.miss("season", "招生页未找到九月入学的年份", url)
    rounds = _rounds(soup)
    closed = [clean(d.get_text(" ")) for d in soup.select(".deadline") if re.search("Not inviting", d.get_text())]
    elsewhere = re.search(r"please refer to\s+(https://\S+)", " ".join(d.get_text(" ") for d in soup.select(".deadline")))
    if rounds:
        out.set("rounds", rounds, url)
    elif elsewhere:
        out.miss("rounds", f"官网写明申请事宜到 {elsewhere[1].rstrip('.')} 查看，请打开核对", url, UNCLEAR)
    elif closed:
        out.miss("rounds", "官网写明暂不接受申请（Not inviting applications）", url, UNCLEAR)
    else:
        out.miss("rounds", "项目页未找到明确且一致的申请批次截止日期", url, UNCLEAR)

    title = soup.select_one(".title-chi")
    if title:
        out.set("program_name", clean(title.get_text(" ")), url)
    else:
        out.miss("program_name", "项目页没找到中文名称", url)
    code = facts.get("CODE") or (re.search(r"/(\d{5})(?:-|$)", url) or [None, None])[1]
    out.set_or_none("programme_code", code, url)
    trail = [clean(x.get_text(" ")) for x in soup.select('nav[aria-labelledby="system-breadcrumb"] li')]  # …› Our Faculty and Schools › 学院 › 学系
    at = trail.index("Our Faculty and Schools") + 1 if "Our Faculty and Schools" in trail else len(trail)
    out.set_or_none("offering_unit", trail[at] if at < len(trail) else None, url)
    out.set_or_none("study_mode", "；".join(x for x in (facts.get("STUDY MODE"), facts.get("DURATION")) if x), url)
    out.set_or_none("credits", facts.get("CREDIT REQUIRED") or text("credit-req"), url)

    entrance, fee, other = lines(part("entrance-req")), lines(part("tuition-fee")), lines(part("other-info"))
    curriculum, aim = lines(part("curriculum")), lines(part("aim"))
    remarks = lines(soup.select_one(".remark"))
    cut = next((i for i, x in enumerate(fee) if re.search(r"scholarship", x, re.I)), len(fee))
    out.set_or_none("tuition_fee", "\n".join(fee[:cut] or fee), url)
    out.set_or_none("scholarships", "\n".join(fee[cut:]) or picked(other, "scholarship"), url)
    out.set_or_none("interview", picked(entrance + other, r"\binterview"), url)
    out.set_or_none("teaching_language", picked(lines(soup.select_one(".field--field-prog-prog-list-rmk")) + other + aim + curriculum,
                                                r"medium of instruction|(?:taught|conducted|delivered) in (?:English|Chinese|Putonghua|Cantonese)"), url)
    out.set_or_none("pre_entry_courses", picked(entrance + curriculum + other, r"bridging|preparatory|pre-programme|pre-entry"), url)
    out.set_or_none("programme_features", "\n".join(aim), url)
    out.set_or_none("career_prospects", text("prospect"), url)
    out.set_or_none("non_local_limits", picked(remarks + other + entrance, r"non-local (?:applicants|students).*(?:must|only|not)"), url)
    emails = re.findall(r"[\w.+-]+@[\w.-]+\w", " ".join(lines(part("enquiry"))))
    out.set_or_none("contact_email", "；".join(dict.fromkeys(emails)), url)
    if curriculum:
        out.set("curriculum", "\n".join(curriculum), url)
    else:
        out.miss("curriculum", "项目页没有 Curriculum 一段", url)
    if entrance:
        out.set("min_requirements", "\n".join(entrance), url)
        _language(entrance, url, out)
    else:
        out.miss("min_requirements", "项目页没找到 Entrance Requirements", url)
        for item in LANGUAGE:
            out.miss(item, "项目页没找到 Entrance Requirements", url)
    _documents(soup, url, out)


def _language(rows, url, out):
    """项目自己写了分数的用项目的；只写“按全校要求”的，由全校招生说明补上。"""
    scores = language_scores(rows)
    if scores:
        own = [x for x in rows if re.search(r"IELTS|TOEFL|CET|English", x)]
        out.set("language_requirement", "\n".join(own), url)
        out.set("language_scores", scores, url)
        out.set("language_need", "required", url)
    else:
        for item in ("language_requirement", "language_scores", "language_need"):
            out.none(item, url)
    out.set_or_none("language_exemption", exemption(rows), url)


def _documents(soup, url, out):
    materials, documents, statement = [], [], None
    for doc in soup.select(".additional_document_item"):
        title = clean(doc.select_one(".document_type").get_text(" ")) if doc.select_one(".document_type") else ""
        rows = lines(doc.select_one(".document_remark"))
        note = "\n".join(rows)
        if not title and not note:
            continue
        kind = "ps" if title == STATEMENT else "document" if WRITTEN.search(title) else "other"
        materials.append({"material": title or note, "category": kind, "necessity": necessity(note), "copies": copies(note),
                          "note": note if title and not ONLY_NEEDED.fullmatch(note) else None})
        if kind == "ps":
            statement = note
        elif kind == "document":
            documents.append({"document_name": title, "necessity": necessity(note), "points": note or None, "length_limit": length(note),
                              "format": "PDF" if re.search(r"\bPDF\b", note) else None, "submission": None})
    if materials:
        out.set("materials", materials, url)
        out.set("documents", documents, url)
    else:
        out.miss("materials", "招生页没有可读的材料清单", url)
        out.miss("documents", "招生页没有可读的材料清单", url)
    cause = UNCLEAR
    if statement is None:
        reason = "官网材料清单没有列个人陈述，请在网申系统核实"
    elif ONLY_NEEDED.fullmatch(statement):
        reason = "官网只写要不要交个人陈述，没写要点和篇幅，请在网申系统核实"
    else:
        if ABOUT.search(statement):
            out.set("ps_points", statement, url)
        else:
            out.miss("ps_points", "官网只写了个人陈述的篇幅，没写要点，请在网申系统核实", url, UNCLEAR)
        reason = "官网没写个人陈述的词数上限，请在网申系统核实"
        if length(statement) and not word_limit(statement):
            reason, cause = f"官网按页数写篇幅（{length(statement)}），没写词数", NOT_MODELED
    limit = word_limit(statement or "")
    if limit:
        out.set("ps_word_limit", limit, url)
        out.set("ps_limit_certainty", "found", url)
    for item in PS:
        if not out.told(item) and item not in out.pending:
            out.miss(item, reason, url, cause)


def bcc_curriculum(html, url, out):
    courses = []
    for row in BeautifulSoup(html, "html.parser").select("table tr"):
        cells = [c.get_text(" ", strip=True) for c in row.find_all("td")]
        if len(cells) >= 3 and re.fullmatch(r"CBS[\dA-Z]{3,}", cells[0]):
            courses.append(" ".join(cells))
    if courses:
        out.set("curriculum", "\n".join(courses), url)
    else:
        out.miss("curriculum", "学系课程页没读出课程表", url)


def admission(html, url, out):
    rows = lines(BeautifulSoup(html, "html.parser"))
    if general := between(rows, "General Entrance Requirements", "English Language Requirement"):
        out.set("min_requirements", general, url)
    else:
        out.miss("min_requirements", "全校入学要求页没读出一般入学要求", url)
    scores = language_scores(rows)
    if {"TOEFL", "IELTS"} <= {x["exam"] for x in scores}:
        out.set("language_requirement", "\n".join(x["min_score"] for x in scores), url)
        out.set("language_scores", scores, url)
        out.set("language_need", "required", url)
        out.set_or_none("language_exemption", exemption(rows), url)
        out.miss("min_conditions", "托福门槛按考试日期采用不同分制，参照语言要求原文", url, NOT_MODELED)
    else:
        for item in [x for x in ITEMS["admission"] if x != "min_requirements"]:
            out.miss(item, "学校招生说明没找到托福或雅思要求", url)


PARSERS = {"study_programme": study_programme, "bcc_curriculum": bcc_curriculum, "admission": admission}
