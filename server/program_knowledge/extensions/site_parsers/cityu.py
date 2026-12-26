"""城大研究生院项目页、项目列表、Applicant Statement 和全校申请说明（Q-153、Q-183、Q-266）。"""
import re
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

from ...site import NOT_MODELED, UNCLEAR
from .wording import clean, copies, exemption, language_scores, length, lines, necessity, picked, word_limit

STATEMENT_ITEMS = ["ps_points", "ps_word_limit", "ps_point_word_limit", "ps_answer_mode", "ps_limit_certainty", "ps_submission", "ps_extra"]
LANGUAGE = ["language_requirement", "language_scores", "language_need", "language_exemption"]
ITEMS = {
    "programme": ["season", "rounds", "min_requirements", "min_conditions", "curriculum", "materials", "documents", "streams", *LANGUAGE,
                  "program_name", "programme_code", "study_mode", "teaching_language", "credits", "tuition_fee", "scholarships", "interview",
                  "pre_entry_courses", "programme_features", "career_prospects", "non_local_limits", "contact_email"],
    "applicant_statement": STATEMENT_ITEMS,
    "catalogue": ["offering_unit"],
    "apply_now": ["teaching_language", "application_fee", "admission_deposit", "materials"],
    "entrance": ["min_requirements", *LANGUAGE],
}
REQUIRED = ["curriculum", "ps_points", "ps_word_limit"]
TUITION = "https://www.cityu.edu.hk/sgs/files/fees/tpg/{}/index.htm"
SUBMITTED = re.compile(r"portfolio|statement|survey|writing sample|proposal", re.I)


def _code(url):
    return urlsplit(url or "").path.rsplit("/", 1)[-1].upper()


def list_programs(html, url):
    found = {}
    for link in BeautifulSoup(html, "html.parser").select(".col-prog-title a[href]"):
        text = link.get_text("\n", strip=True)
        target = urlsplit(str(link["href"]))
        # 官网目录在同一套 CityUHK Postgraduate Admissions 镜像上提供相同的项目路径。
        if target.netloc not in {"www.cityu.edu.hk", urlsplit(url).netloc}:
            continue
        if text and target.path.startswith("/en/pg/programme/program-list/"):
            found[text.splitlines()[0]] = urlunsplit(urlsplit(url)._replace(path=target.path))
    return found


def catalogue(html, url, out):
    """列表页按学院分节、按学系分表：标题是学院，表头是学系。"""
    for table in BeautifulSoup(html, "html.parser").select("table"):
        name = table.find("caption")
        if name and any(_code(str(a["href"])) == _code(out.entry) for a in table.select(".col-prog-title a[href]")):
            unit = clean(name.get_text())
            heading = table.find_previous(["h2", "h3", "h4"])
            college = clean(heading.get_text(" ")) if heading else unit
            translated = re.search(r"[\u4e00-\u9fff]", unit) or not re.search(r"[\u4e00-\u9fff]", college)  # 中文页上偶有没译的表头
            out.set("offering_unit", college if unit == college or not translated else f"{college} · {unit}", url)
            return
    out.miss("offering_unit", "项目列表页没找到该项目所属的学院", url)


def programme(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    facts = {}
    for block in soup.select(".prog_info_block"):
        label, cell = block.select_one(".prog_label"), block.select_one(".prog_content")
        if label and cell:
            facts.setdefault(clean(label.get_text()), clean(re.sub("[†‡]", "", cell.get_text(" "))))
    year = facts.get("Year of Entry", "")
    if re.fullmatch(r"\d{4}", year):
        out.set("season", f"{year}-09", url)
    else:
        out.miss("season", "研究生院项目页没读出 Year of Entry", url)
    _rounds(soup, facts, url, out)

    outlines = {}
    for title in soup.select(".field--name-field-outline-title"):
        outlines.setdefault(clean(title.get_text(" ")), title.find_next_sibling())

    def about(pattern):
        return [x for k, node in outlines.items() if re.search(pattern, k, re.I) for x in lines(node)]

    title = soup.select_one(".prog_title_chi")
    if title:
        out.set("program_name", clean(title.get_text(" ")), url)
    else:
        out.miss("program_name", "项目页没找到中文名称", url)
    code = soup.select_one(".prog_code")
    out.set("programme_code", clean(code.get_text()) if code else _code(url), url)
    period = facts.get("Normal Study Period")
    out.set_or_none("study_mode", "；".join(x.rstrip(";") for x in (facts.get("Mode of Study"), period) if x), url)
    out.set_or_none("credits", facts.get("Minimum No. of Credits Required"), url)
    out.set_or_none("teaching_language", "\n".join(about("^Medium of Instruction")), url)
    entrance, content = about("^(?:General )?Entrance Requirements"), about("Course Description|Programme Content|^Remarks")
    everything = [x for node in outlines.values() for x in lines(node)]
    out.set_or_none("scholarships", "\n".join(about("Scholarship")) or picked(everything, r"scholarship"), url)
    out.set_or_none("interview", picked(entrance + about("Interview"), r"\binterview"), url)
    out.set_or_none("pre_entry_courses", picked(entrance + content, r"foundation courses|bridging course|pre-entry|preparatory course"), url)
    out.set_or_none("programme_features", "\n".join(about("Aims|Bonus Features|Highlights|Intended Learning|Accreditation|Recognition")), url)
    out.set_or_none("career_prospects", "\n".join(about("^Career")), url)
    out.set_or_none("non_local_limits", picked(entrance + content, r"non-?local (?:applicants|students).*(?:must|only|full-time)", skip="English"), url)
    emails = re.findall(r"[\w.+-]+@[\w.-]+\w", facts.get("General Enquiries", ""))
    out.set_or_none("contact_email", "；".join(dict.fromkeys(emails)), url)
    # 学费在各项目单独的页面，该站点对程序返回验证页（Q-251：不绕过）
    out.miss("tuition_fee", "学费在单独的页面，官网返回站点验证页，请打开核对", TUITION.format(_code(url)))
    out.none("materials", url)  # 项目页不列通用材料，由全校申请说明补上

    if entrance:
        _entrance(entrance, url, out)
    else:
        for item in ("min_requirements", "documents", *LANGUAGE):
            out.miss(item, "没找到 Entrance Requirements", url)
    out.miss("min_conditions", "托福门槛按考试日期采用不同分制，参照语言要求原文", url, NOT_MODELED)
    _curriculum(outlines, url, out)


def _rounds(soup, facts, url, out):
    def date(field):
        node = soup.select_one(f".prog_admission .{field}")
        value = node.get_text(strip=True) if node else ""
        return datetime.strptime(value.split()[0], "%m/%d/%Y").date().isoformat() if value else None

    opens = date("app_start_date")
    local = date("app_ext_deadline") or date("app_deadline")
    nonlocal_date = date("app_ext_deadline_nl") or date("app_deadline_nl")
    if local and local == nonlocal_date:
        out.set("rounds", [{"round_name": "Application Deadline", "opens_on": opens, "closes_on": local}], url)
    elif local or nonlocal_date:
        out.set("rounds", [{"round_name": n, "opens_on": opens, "closes_on": d, "applicant_scope": scope}
                           for n, scope, d in (("local", "local", local), ("non-local", "non_local", nonlocal_date)) if d], url)
    else:
        out.miss("rounds", "研究生院项目页未公布可核实的截止日期", url, UNCLEAR)


def _entrance(rows, url, out):
    start = next((i for i, x in enumerate(rows) if re.search(
        r"English Proficiency Requirements?|Applicants whose entrance qualification|(?:TOEFL|IELTS).*\d", x)), None)
    scores = language_scores(rows)
    basic, language = (rows[:start], rows[start:]) if start is not None and scores else (rows, [])
    own = []  # 语言一段之后另起的文书说明不算语言要求
    for x in language:
        if re.search(r"Track Selection|portfolio", x, re.I) and own:
            break
        own.append(x)
    out.set("min_requirements", "\n".join(basic + language[len(own):]), url)
    if scores:
        out.set("language_requirement", "\n".join(own), url)
        out.set("language_scores", scores, url)
        out.set("language_need", "required", url)
        out.set_or_none("language_exemption", exemption(rows), url)
    else:
        for item in LANGUAGE:
            out.none(item, url)
    documents, extra = [], []
    track = next((i for i, x in enumerate(rows) if re.fullmatch(r"T ?rack Selection Statement", x)), None)
    if track is not None:
        text = "\n".join(rows[track + 1:])
        documents.append({"document_name": "Track Selection Statement", "necessity": necessity(text), "points": text,
                          "length_limit": length(text), "format": "PDF" if "PDF" in text else None, "submission": None})
    for x in rows[:track]:
        kind = SUBMITTED.search(x)
        if re.search(r"(?:submit|include|complete)\b", x) and kind and "admission system" not in x.split(".")[0]:
            name = "Portfolio" if re.search("portfolio", x, re.I) else kind[0].capitalize()
            documents.append({"document_name": name, "necessity": necessity(x), "points": x, "length_limit": length(x),
                              "format": "PDF" if "PDF" in x else None, "submission": None})
    for d in documents:
        extra.append({"material": d["document_name"], "category": "document", "necessity": d["necessity"], "copies": None, "note": d["length_limit"]})
    out.set_or_none("documents", documents, url)
    out.extra("materials", extra, url)


def _curriculum(outlines, url, out):
    courses = outlines.get("Course Description")
    content = [node for k, node in outlines.items() if re.search(r"^Course Description|^Programme Content|Courses|Programme Structure", k)]
    if not content:
        out.miss("curriculum", "没找到 Course Description 或 Programme Content", url)
    else:
        out.set("curriculum", "\n".join(x.get_text("\n", strip=True) for x in content), url)
    code, streams = _code(url), []
    expected = {"P25": 2, "P81": 4}.get(code)
    if expected and courses is None:
        out.miss("streams", "没找到 Course Description，无法确定项目分支", url)
        return
    if code == "P25":
        match = re.search(r"two streams \(([^()]+) and ([^()]+)\)", courses.get_text(" ", strip=True))
        streams = list(match.groups()) if match else []
    elif code == "P81":
        titles = [node.get_text(" ", strip=True) for node in courses.find_all("strong")]
        streams = [re.sub(r"^\d+\.\s*", "", title) for title in titles if title.endswith(" Stream")]
    if expected and len(streams) == expected and len(set(streams)) == expected:
        out.set("streams", streams, url)
    elif expected:
        out.miss("streams", "研究生院项目页没读出完整的项目分支", url)
    else:
        out.set("streams", [""], url)  # 没有分支：单一分支


def apply_now(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    rows = lines(soup)
    out.set_or_none("teaching_language", picked(rows, r"University's medium of instruction"), url)
    fee = picked(rows, r"application fee.*HK\$|is HK\$|fee is HK\$")
    out.set_or_none("application_fee", fee, url)
    out.set_or_none("admission_deposit", picked(rows, r"pay the acceptance fee"), url)
    head = soup.find(string=re.compile("Academic and/or Professional Qualifications"))
    above = head.find_parent("p") if head else None
    listed = above.find_next_sibling("ul") if above else None
    if listed is None:
        out.miss("materials", "申请说明页没找到要上传的文件清单", url)
        return
    materials = []
    for li in listed.find_all("li", recursive=False):
        strong = li.find("strong")
        whole = clean(li.get_text(" ")).rstrip(" ;.")
        name = clean(strong.get_text(" ")) if strong else whole
        materials.append({"material": name, "category": "other", "necessity": necessity(whole) or "required", "copies": copies(whole),
                          "note": whole if whole != name else None})
    out.set("materials", materials, url)


def entrance(html, url, out):
    rows = lines(BeautifulSoup(html, "html.parser"))
    start = next((i for i, r in enumerate(rows) if r.startswith("Applicants for admission to the Master")), None)
    end = next((i for i, r in enumerate(rows) if start is not None and i > start and r.startswith("For programme specific")), None)
    if start is None or end is None:
        out.miss("min_requirements", "全校入学要求页没读出一般入学要求", url)
    else:
        out.set("min_requirements", "\n".join(rows[start:end]), url)
    scores = language_scores(rows)
    if scores:
        out.set("language_requirement", "\n".join(x["min_score"] for x in scores), url)
        out.set("language_scores", scores, url)
        out.set("language_need", "required", url)
        out.set_or_none("language_exemption", exemption(rows), url)
    else:
        for item in LANGUAGE:
            out.miss(item, "全校入学要求页没读出语言要求", url)


def applicant_statement(html, url, out):
    code = _code(out.entry)
    anchor = BeautifulSoup(html, "html.parser").find("a", attrs={"name": code})
    header = anchor.find_parent("p") if anchor else None
    if header is None:
        for item in ("ps_points", "ps_word_limit", "ps_limit_certainty"):
            out.miss(item, "研究生院 Applicant Statement 页没有列这个项目，请在网申系统核实", url, UNCLEAR)
        for item in ("ps_answer_mode", "ps_point_word_limit", "ps_extra"):
            out.none(item, url)
        out.set("ps_submission", "unspecified", url)
        return
    points, extra, notes = [], [], []
    seen_list = False
    for node in header.find_next_siblings(["p", "ol", "ul"]):
        if node.name == "p" and node.select_one("a[name]"):
            break
        rows = [clean(li.get_text(" ")) for li in node.find_all("li", recursive=False)] if node.name != "p" else [clean(node.get_text(" "))]
        for line in filter(None, rows):
            if re.match(r"please upload your statement as a separate document", line, re.I):
                out.set("ps_submission", "upload", url)
            elif re.match(r"applicants are not required to submit a portfolio", line, re.I):
                extra.append(line)
            elif node.name == "p":
                (extra if seen_list else notes).append(line)
            elif extra and extra[0] != line and seen_list:
                extra.append(line)
            else:
                points.append(line)
        seen_list = seen_list or node.name != "p" and bool(points)
    heading = clean(header.get_text(" "))
    intro = [x for x in notes if word_limit(x) or re.search("order|cover", x)]
    if points:
        out.set("ps_points", "\n".join(intro + [f"{i}. {point}" for i, point in enumerate(points, 1)]), url)
    else:
        out.miss("ps_points", "研究生院 Applicant Statement 页未读出该项目的作答要点", url)
    out.set_or_none("ps_extra", "\n".join([x for x in notes if x not in intro] + extra), url)
    if not out.told("ps_submission"):
        out.set("ps_submission", "unspecified", url)  # 官网未说明（Q-205）
    limit = word_limit(heading) or next(filter(None, map(word_limit, notes)), None)
    each = bool(re.search(r"for each question", heading, re.I))
    if limit:
        out.set("ps_point_word_limit" if each else "ps_word_limit", limit, url)
        out.none("ps_word_limit" if each else "ps_point_word_limit", url)
        out.set("ps_answer_mode", "per_point" if each else "single", url)
        out.set("ps_limit_certainty", "found", url)
    else:
        out.none("ps_answer_mode", url)
        out.none("ps_point_word_limit", url)
        for item in ("ps_word_limit", "ps_limit_certainty"):
            out.miss(item, "研究生院 Applicant Statement 页没写该项目的词数上限，请在网申系统核实", url, UNCLEAR)


PARSERS = {"programme": programme, "applicant_statement": applicant_statement, "catalogue": catalogue,
           "apply_now": apply_now, "entrance": entrance}
