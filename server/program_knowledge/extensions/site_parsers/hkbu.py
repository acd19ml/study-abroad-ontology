"""ext.apply.site_parser：香港浸会大学（C 类扩展点）。起点是确定性抓取原型（.scratch/release1-f1/sync-prototype/），
页面结构与找法见 docs/sources/official-site-survey-hkbu-2026-12-19.md；批次、分支的写法见 Q-235。"""
import datetime as dt
import re

from bs4 import BeautifulSoup

from ...site import NOT_MODELED, UNCLEAR, UNREADABLE
from . import wording as w

LANGUAGE = ["language_requirement", "language_scores", "language_need", "language_exemption"]
AR_ITEMS = ["season", "rounds", "streams", "min_requirements", "language_requirement", "min_conditions",
            "ps_word_limit", "ps_points", "ps_limit_certainty", "language_scores", "language_need", "language_exemption",
            "materials", "documents", "credits", "scholarships", "interview", "pre_entry_courses", "programme_features",
            "career_prospects", "contact_email", "admission_deposit", "non_local_limits"]
ITEMS = {"ar_programme": AR_ITEMS, "af_programme": ["materials"], "af_structure": ["curriculum"],
         "comm_structure": ["curriculum"], "chi_structure": ["curriculum"],
         "mfa_structure": ["curriculum"], "daai_structure": ["curriculum"], "curriculum_section": ["curriculum"],
         "music_structure": ["curriculum"], "statement": ["ps_word_limit", "ps_points", "ps_limit_certainty"],
         "on_offer": ["offering_unit", "study_mode", "teaching_language", "tuition_fee"],
         "documents_required": ["materials", "application_fee"], "admission": ["min_requirements", *LANGUAGE]}
REQUIRED = ["curriculum"]
NO_CONCENTRATION = "不选方向"


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def date_iso(text):
    text = re.sub(r"\bSept\b", "Sep", clean(text))
    month = text.split()[1]
    fmt = "%d %b %Y" if len(month) == 3 else "%d %B %Y"
    try:
        return dt.datetime.strptime(text, fmt).date().isoformat()
    except ValueError:
        return None


INTAKE_PREFIX = re.compile(r"^\d{4} [A-Z][a-z]+ Intake:\s*")
DATE = r"\d{1,2} [A-Z][a-z]{2,8} \d{4}"
AUDIENCE = r"non-local|local|full-time|part-time"
ROUND_PREFIX = re.compile(r"^(\d+(?:st|nd|rd|th) round):\s*", re.I)
ROUND_SUFFIX = rf"{AUDIENCE}|local & non-local|Round \d+|Clearing Round"
INTAKE_SEASON = r"\d{4} [A-Z][a-z]+"
INTAKE_WINDOW = re.compile(rf"(.+?) \((?:(Full-time|Part-time) )?({INTAKE_SEASON}) Intake\)")


def intake_season(text):
    match = re.fullmatch(rf"({INTAKE_SEASON})(?: \((?:Full-time|Part-time|\d{{4}}/\d{{2}} intake)\))?", text)
    if not match:
        return None
    try:
        return dt.datetime.strptime(match[1], "%Y %B").strftime("%Y-%m")
    except ValueError:
        return None


def intake_rounds(rows, seasons):
    """官网同页列多季时，日期须带该季的标签。Closed 且无日期的批次不作为可选窗口。"""
    opens = {}
    rounds: dict[str, list | None] = {season: [] for season in seasons}
    for line in rows.get("Application Start Date", []):
        match = INTAKE_WINDOW.fullmatch(line)
        if not match or (season := intake_season(match[3])) not in rounds:
            return dict.fromkeys(seasons)
        opens_on = date_iso(match[1]) if re.fullmatch(DATE, match[1]) else None
        if opens_on is None:
            rounds[season] = None
        else:
            opens[season, match[2]] = opens_on
    for line in rows.get("Application Deadline", []):
        match = INTAKE_WINDOW.fullmatch(line)
        if not match or (season := intake_season(match[3])) not in rounds:
            return dict.fromkeys(seasons)
        listed = rounds[season]
        if match[1] == "Closed" or listed is None:
            continue
        closes = date_iso(match[1]) if re.fullmatch(DATE, match[1]) else None
        if closes is None:
            rounds[season] = None
            continue
        mode = match[2]
        listed.append({"round_name": mode or "Application Deadline",
                       "opens_on": opens.get((season, mode), opens.get((season, None))), "closes_on": closes})
    return {season: windows if windows and len({w["round_name"] for w in windows}) == len(windows) else None
            for season, windows in rounds.items()}


def application_rounds(rows):
    start = INTAKE_PREFIX.sub("", next(iter(rows.get("Application Start Date", [])), ""))
    opens = date_iso(start) if re.fullmatch(DATE, start) else None
    deadlines = []
    for line in rows.get("Application Deadline", []):
        if line == "Admission interview arrangement":
            break
        if line in ("(Early closure of application upon quota full)", "Admission is on rolling basis"):
            continue
        text = INTAKE_PREFIX.sub("", line)
        numbered = ROUND_PREFIX.match(text)
        if numbered:
            text = text[numbered.end():]
        deadlines.extend((numbered[1] if numbered else None, part)
                         for part in re.split(rf" / |; (?={DATE})|(?<=\)) (?={DATE})", text))
    rounds = []
    for numbered, line in deadlines:
        suffix = re.fullmatch(rf"({DATE})(?: \(({ROUND_SUFFIX})\))?(?: \((for local only)\))?", line, re.I)
        prefix = re.fullmatch(rf"({AUDIENCE}) applicants: ({DATE})", line, re.I)
        if suffix:
            cutoff, label, qualifier = suffix.groups()
            if numbered and label:
                name = f"{numbered} ({label})"
            elif qualifier and label:
                name = f"{label} ({qualifier})"
            else:
                name = numbered or label or "Application Deadline"
        elif prefix:
            name, cutoff = prefix.groups()
            name = name.lower()
        else:
            return []
        closes = date_iso(cutoff)
        if closes is None:
            return []
        rounds.append({"round_name": name, "opens_on": opens, "closes_on": closes})
    if len({r["round_name"] for r in rounds}) != len(rounds):
        return []
    for x in rounds:
        named = re.search(r"\bnon-local\b|\blocal\b", re.sub("local & non-local", "", x["round_name"], flags=re.I), re.I)
        if named:
            x["applicant_scope"] = "non_local" if named[0].lower() == "non-local" else "local"
    return sorted(rounds, key=lambda r: r["closes_on"])


def language_scores(text):
    """只记录能定位到该考试且明确为总分的单一门槛。"""
    if re.search(r"\b(?:sub-test|writing section|scale|each (?:section|component|band))\b", text, re.I):
        return {}
    toefl = set(re.findall(
        r"\bTOEFL(?: \(iBT\)| iBT)? (?:minimum )?score\s*(?:of(?: at least)?|:)\s*(\d{2,3})\b"
        r"|\bTOEFL:\s*(?:not lower than )?(\d{2,3})\b"
        r"|\bscore of (\d{2,3}) \(internet-based(?: test)?\) (?:in|or above in) TOEFL\b", text, re.I))
    ielts = set(re.findall(
        r"\bIELTS(?: \(Academic\))?:?\s*(?:overall )?band(?: score)? (?:of(?: at least)?|at|not lower than) (\d(?:\.\d)?)\b"
        r"|\b(?:band score|score|minimum) of (\d(?:\.\d)?)(?: or above)?(?: \(Academic\))? in "
        r"(?:International English Language Testing System \(IELTS\)|IELTS\b)", text, re.I))
    scores_toefl = {int(v) for groups in toefl for v in groups if v}
    scores_ielts = {float(v) for groups in ielts for v in groups if v}
    if len(scores_toefl) == len(scores_ielts) == 1:
        return {"托福总分": scores_toefl.pop(), "雅思总分": scores_ielts.pop()}
    return {}


def list_programs(html, url):
    found = {}
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = str(a["href"])
        if re.search(r"/tpg-admissions/programmes/[\w-]+$", href):
            found.setdefault(clean(a.get_text()), href if href.startswith("http") else "https://ar.hkbu.edu.hk" + href)
    return found


def ar_programme(html, url, out, *, structured_scores=True):
    main = BeautifulSoup(html, "html.parser").find("main")
    if main is None:
        for item in AR_ITEMS:
            out.miss(item, "页面没有教务处项目正文", url)
        return
    rows = {}
    for p in main.select(".rte-field-row p"):
        t = p.find(class_="rte-field-row__title")
        label = clean(t.get_text()) if t else ""
        if label in ("Year of Entry", "Application Start Date", "Application Deadline"):
            if t:
                t.extract()
            rows[label] = [clean(x) for x in p.get_text("\n").split("\n") if clean(x)]

    read = [intake_season(line) for line in rows.get("Year of Entry", []) if line != "OR"]
    seasons = [s for s in read if s]
    if seasons and len(seasons) == len(read) and len(set(seasons)) == len(seasons):
        out.set("season", max(seasons), url)
    else:
        out.miss("season", "没读全入学年份和月份（Year of Entry）", url)

    labelled_deadline = any(INTAKE_WINDOW.fullmatch(line) for line in rows.get("Application Deadline", []))
    if out.season and (len(read) > 1 or labelled_deadline):
        out.set_rounds_by_season(intake_rounds(rows, seasons), url)
    else:
        rounds = application_rounds(rows)
        if rounds:
            out.set("rounds", rounds, url)
        else:
            out.miss("rounds", "截止日期的写法对不上（Application Deadline）", url)

    sel = main.find("td", string=re.compile(r"^\s*Selection Process\s*$"))
    cell = sel.find_next_sibling("td") if sel else None
    if cell:
        conc = re.search(r"Application for ([\w ]+?Concentration)", clean(cell.get_text(" ")))
        if conc:
            out.set("streams", [NO_CONCENTRATION, conc.group(1)], url)
    concentrations = main.find("p", string=re.compile(r"offered with two concentrations\s*:", re.I))
    if concentrations:
        options = concentrations.find_next_sibling()
        names = [clean(li.get_text(" ")) for li in options.find_all("li", recursive=False)] if options and options.name == "ol" else []
        if len(names) == 2 and len(set(names)) == 2 and all(names):
            out.set("streams", names, url)
        else:
            out.miss("streams", "招生页提到两个分支，未读出完整的分支选项", url)
    if not out.told("streams"):
        out.set("streams", [""], url)  # 招生页没有分支：单一分支（数据表约定为空字符串）

    _details(main, url, out)
    tabs = main.select("[role=tab][aria-controls]")
    admission = next((tab for tab in tabs if clean(tab.get_text()).upper() == "ADMISSION REQUIREMENTS"), None)
    pane = main.find(id=admission["aria-controls"]) if admission else None
    if pane is None:
        headings = re.compile(r"^\s*(?:Academic Qualification|Language Proficiency(?: Requirements?)?)\s*:?\s*$")
        pane = next((tab for tab in main.select(".tab-pane") if tab.find(string=headings)), None)
    if pane is None:
        for item in ("min_requirements", "language_requirement", "min_conditions", "ps_word_limit", "ps_points",
                     "ps_limit_certainty", "language_scores", "language_need", "language_exemption", "documents", "materials"):
            out.miss(item, "没找到入学要求标签页", url)
        return
    sections, cur = {}, None
    inline = {"Academic Qualification", "Language Proficiency Requirement", "Language Proficiency Requirements",
              "Language Proficiency", "Others"}
    for el in pane.find_all(["p", "li"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        text = clean(el.get_text(" "))
        if not text:
            continue
        tag = el.select_one(".rte-field-row__title, b, strong") if el.name == "p" else None
        heading = clean(tag.get_text(" ")) if tag else ""
        key = heading.rstrip(":")
        if cur is None and text.rstrip(":") == "Applicants should possess":
            cur = "Academic Qualification"
            sections[cur] = []
        elif heading and text.startswith(heading) and (key in inline or heading == text):
            cur = key
            sections.setdefault(cur, [])
            text = text[len(heading):].strip()
        if cur and text:
            sections[cur].append(text)

    aq = " ".join(sections.get("Academic Qualification", []))
    if aq:
        out.set("min_requirements", aq, url)
    else:
        out.miss("min_requirements", "入学要求中没有 Academic Qualification 一段", url)
    lang = " ".join(next((sections[k] for k in (
        "Language Proficiency Requirement", "Language Proficiency Requirements", "Language Proficiency"
    ) if k in sections), []))
    if lang:
        out.set("language_requirement", lang, url)
    else:
        out.none("language_requirement", url)  # 项目没另写：由全校说明补上
    scores = language_scores(lang) if structured_scores else {}
    if scores:
        out.set("min_conditions", scores, url)
    else:
        reason = "语言要求没读出托福或雅思分数" if structured_scores else "官网语言资格有替代路径，参照语言要求原文"
        out.miss("min_conditions", reason, url, UNREADABLE if structured_scores else NOT_MODELED)
    rows = next((sections[k] for k in sections if k.startswith("Language Proficiency")), [])
    if rows:
        listed = w.language_scores(rows)
        out.set("language_scores", listed, url)  # 项目另写了语言要求：没列考试分数也不套用全校分数
        out.set_or_none("language_need", "required" if listed else None, url)
    else:
        out.none("language_scores", url)
        out.none("language_need", url)
    out.set_or_none("language_exemption", w.exemption(rows), url)
    others = " ".join(sections.get("Others", []))
    _documents(sections.get("Others", []), url, out)
    ps = re.search(r"(\d+)-word (?:paper|essay)(?: in English)? (outlining .+?)(?=, and (?:a|A) sample|;|\.|$)", others)
    if not ps:
        ps = re.search(r"personal statement of not more than (\d+) words on (.+?)(?=, as part of|;|\.|$)", others, re.I)
    if ps:
        out.set("ps_word_limit", int(ps.group(1)), url)
        out.set("ps_limit_certainty", "found", url)
        out.set("ps_points", clean(ps.group(2)), url)
    else:
        cause = UNCLEAR
        if re.search(r"two \d+-word self-statements", others, re.I):
            reason, cause = "官网按分支要求英文稿及中文稿，需分别核对", NOT_MODELED
        elif re.search(r"self-statement.+, or a sample", others, re.I):
            reason = "官网允许提交自述或作品样本，需核对所选材料"
        elif re.search(r"statement of purpose of \d+ words", others, re.I):
            reason = "官网给出研究意向书篇幅，未说明是否为上限"
        else:
            reason = "教务处项目页没写，请在网申系统核实"  # Q-252
        for item in ("ps_word_limit", "ps_points", "ps_limit_certainty"):
            out.miss(item, reason, url, cause)


NOTICE = re.compile(r"above information is for reference|University reserves the right|admission confirmation fee")
WRITTEN = [("Letter of interest", r"letter of interest"), ("Portfolio", r"portfolio"), ("Master Project proposal", r"Master Project proposal"),
           ("Study proposal", r"study proposal"), ("Statement of purpose", r"statement of purpose"), ("Writing sample", r"writing sample"),
           ("Sample of publication", r"sample(?: of|s of)? (?:a )?(?:publication|piece)|example of the applicant's publications")]
STATEMENT = re.compile(r"\d+-word (?:paper|essay|self-statement)|two \d+-word self-statements|personal statement", re.I)


def _details(main, url, out):
    """项目资料页上的其余信息。"""
    rows = {}
    for p in main.select(".rte-field-row p"):
        title = p.find(class_="rte-field-row__title")
        if title:
            label = clean(title.get_text())
            rows.setdefault(label, clean(p.get_text(" "))[len(clean(title.get_text(" "))):].strip())
    cells = {clean(td.get_text(" ")): td.find_next_sibling(["td", "th"]) for td in main.find_all(["td", "th"]) if td.find_next_sibling(["td", "th"])}
    content = BeautifulSoup("".join(map(str, main.select(".tab-pane"))), "html.parser")  # 不含侧边菜单
    everything = [x for x in w.lines(content) if not NOTICE.search(x)]
    units = cells.get("Units Requirement")
    out.set_or_none("credits", clean(units.get_text(" ")) if units else None, url)
    selection = w.lines(cells.get("Selection Process"))
    out.set_or_none("interview", w.picked(selection + everything, r"\binterview", skip="arrangement"), url)
    emails = re.findall(r"[\w.+-]+@[\w.-]+\w", rows.get("Programme Office", ""))
    out.set_or_none("contact_email", "；".join(dict.fromkeys(emails)), url)
    out.set_or_none("programme_features", "\n".join(w.lines(cells.get("Aims"))), url)
    out.set_or_none("career_prospects", w.picked(everything, r"graduates? (?:from this programme|can (?:move|work|find|pursue)|may (?:work|find|pursue)|are employed)|career (?:prospect|opportunit|path)|employment"), url)
    out.set_or_none("scholarships", w.picked(everything, r"scholarship|tuition-waiver"), url)
    out.set_or_none("pre_entry_courses", w.picked(everything, r"bridging course|enhancement course|intensive foundation course|make-up of"), url)
    out.set_or_none("non_local_limits", w.picked(everything, r"non-local (?:applicants|students).*(?:must|only|full-time)"), url)
    out.set_or_none("admission_deposit", w.picked(w.lines(main), r"admission confirmation fee"), url)


def _documents(rows, url, out):
    """Others 一段里项目另要的文书和材料；PS 由 ps_* 各项记录，材料清单里也列出。"""
    documents, extra = [], []
    for row in rows:
        if NOTICE.search(row):
            continue
        for s in w.sentences(row):
            if STATEMENT.search(s) and not re.search("letter of interest", s, re.I):
                extra.append({"material": s, "category": "ps", "necessity": w.necessity(s), "copies": None, "note": None})
            for name, pattern in WRITTEN:
                if re.search(pattern, s, re.I):
                    # 一句里提到几样东西时，只看这一样所在的分句是否可选
                    asked = next(x for x in re.split(r",? and (?=provide|submit|a |an |sample|example)|; ", s) + [s] if re.search(pattern, x, re.I))
                    need = w.necessity(asked) or "required"
                    documents.append({"document_name": name, "necessity": need, "points": s, "length_limit": w.length(asked),
                                      "format": None, "submission": None})
                    extra.append({"material": name, "category": "document", "necessity": need, "copies": None, "note": s})
            if re.search(r"reference letter|letters from referees|letters? of recommendation|of (?:two|three) referees", s, re.I):
                extra.append({"material": "Reference letters", "category": "other", "necessity": w.necessity(s) or "required",
                              "copies": w.copies(s), "note": s})
    out.set_or_none("documents", documents, url)
    out.none("materials", url)  # 项目页不列通用材料，由全校的所需文件页补上
    out.extra("materials", extra, url)


def on_offer(html, url, out):
    """开设项目一览：按学院分节，每行一个项目，链接指向项目页。"""
    unit = None
    for row in BeautifulSoup(html, "html.parser").select("table tr"):
        cells = [clean(c.get_text(" ")) for c in row.find_all("td")]
        if len(cells) == 1:
            unit = cells[0]
        elif len(cells) >= 5 and any(str(a["href"]).rstrip("/") == (out.entry or "").rstrip("/") for a in row.select("a[href]")):
            out.set_or_none("offering_unit", unit, url)
            out.set("study_mode", f"{cells[1]}；{cells[2]}", url)
            out.set("teaching_language", cells[3], url)
            out.set("tuition_fee", cells[4], url)
            return
    for item in ITEMS["on_offer"]:
        out.miss(item, "开设项目一览页没有列这个项目", url)


def documents_required(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    for note in soup.find_all("sup"):  # 脚注号不是材料名称的一部分
        note.decompose()
    materials = []
    for title, need in (("Essential", "required"), ("Supplementary", "optional")):
        head = soup.find(string=re.compile(rf"^\s*{title}\s*$"))
        above = head.find_parent("p") if head else None
        listed = above.find_next_sibling(["ol", "ul"]) if above else None
        for li in listed.find_all("li", recursive=False) if listed else []:
            materials.append({"material": re.sub(r"\s*For the required identity.*$", "", clean(li.get_text(" "))), "category": "other",
                              "necessity": need, "copies": None, "note": None})
    rows = w.lines(soup)
    reference = w.picked(rows, r"references from two referees")
    if reference:
        materials.append({"material": "Confidential Reference Form", "category": "other", "necessity": "required", "copies": 2, "note": reference})
    if any(m["necessity"] == "required" for m in materials):
        out.set("materials", materials, url)
    else:
        out.miss("materials", "所需文件页没读出文件清单", url)
    fee = w.picked(rows, r"application fee is HK\$")
    if fee:
        out.set("application_fee", fee, url)
    else:
        out.miss("application_fee", "所需文件页没读出申请费", url)


def admission(html, url, out):
    rows = w.lines(BeautifulSoup(html, "html.parser"))
    if general := w.between(rows, "Academic Qualification Requirements", "Language Proficiency Requirements"):
        out.set("min_requirements", general, url)
    else:
        out.miss("min_requirements", "全校入学要求页没读出一般入学要求", url)
    scores = w.language_scores(rows)
    if scores:
        out.set("language_requirement", "\n".join(x["min_score"] for x in scores), url)
        out.set("language_scores", scores, url)
        out.set("language_need", "required", url)
        out.set_or_none("language_exemption", w.picked(rows, r"English is the medium of instruction"), url)
    else:
        for item in LANGUAGE:
            out.miss(item, "全校入学要求页没读出语言要求", url)


PS_MATERIAL = re.compile(r"Personal statement\b", re.I)


def af_programme(html, url, out):
    anchor = BeautifulSoup(html, "html.parser").find(string=re.compile(r"Personal statement in English"))
    pane = (anchor.find_parent(class_="tab-pane") or anchor.find_parent("div")) if anchor else None
    if pane is None:
        out.miss("materials", "没找到所需文件清单", url)
        return
    items = [clean(li.get_text(" ")) for li in pane.find_all("li") if clean(li.get_text())]
    # 类别（Q-241）：文书一条记 PS，申请材料清单由 PS 一项代替，不另列
    out.set("materials", [{"material": m, "category": "ps" if PS_MATERIAL.match(m) else "other"} for m in items], url)


def _curriculum(courses):
    return "\n".join(f"{c['类别']}：{c['编号']} {c['名称']}" + (f"（{c['学分']} 学分）" if c["学分"] else "") for c in courses)


def af_structure(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    courses, sec = [], None
    for line in (clean(x) for x in soup.get_text("\n").split("\n")):
        h = re.fullmatch(r"(Core|Elective) Courses \((\d+) units\)", line)
        if h:
            sec = "必修" if h.group(1) == "Core" else "选修"
            continue
        m = re.fullmatch(r"(A\.F\.\d{4}) (.+?) \((\d+) units?\)", line)
        if m and sec:
            courses.append({"类别": sec, "编号": m.group(1), "名称": m.group(2), "学分": int(m.group(3))})
    if courses:
        out.set("curriculum", _curriculum(courses), url)
    else:
        out.miss("curriculum", "课程结构页没读出课程", url)


def comm_structure(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["style", "script"]):
        s.decompose()
    courses = []
    code_re = re.compile(r"^([A-Z]{3,4}\d{4})(?: or ([A-Z]{3,4}\d{4}))?")
    for tb in soup.find_all("table"):
        rows = [r for r in ([clean(c.get_text(" ")) for c in tr.find_all(["td", "th"])] for tr in tb.find_all("tr")) if r]
        if not any(code_re.match(r[0]) for r in rows):
            continue
        if not code_re.match(rows[0][0]):
            label = rows[0][0]
        else:
            prev = [clean(t) for t in tb.find_all_previous(string=True, limit=30) if clean(t)]
            label = prev[0] if prev else ""
        for r in rows:
            m = code_re.match(r[0])
            if not m or len(r) < 2:
                continue
            inline_title = r[0][m.end():].strip()
            title = inline_title or r[1]
            units_cell = r[1] if inline_title else r[2] if len(r) > 2 else ""
            units = re.fullmatch(r"(\d+)(?: units?)?", units_cell)
            courses.append({"类别": label, "编号": m.group(1) + (f" 或 {m.group(2)}" if m.group(2) else ""),
                            "名称": re.sub(r"\s*#\s*\(CEF:[^)]*\)|\s*\*$", "", title).strip(),
                            "学分": int(units.group(1)) if units else None})
    if courses:
        out.set("curriculum", _curriculum(courses), url)
    else:
        out.miss("curriculum", "课程结构页没读出课程", url)


def chi_structure(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    for block in soup.select(".c-text"):
        rows = [clean(p.get_text(" ")) for p in block.select("p")]
        start = next((i for i, row in enumerate(rows) if row.startswith("(Effective from AY")), None)
        if start is not None and any(re.search(r"\bCHI \d{4}\b", row) for row in rows[start:]):
            out.set("curriculum", "\n".join(filter(None, rows[start:])), url)
            return
    out.miss("curriculum", "中文系项目页未找到带生效年份的课程要求", url)


def mfa_structure(html, url, out):
    courses = {}
    for text in BeautifulSoup(html, "html.parser").stripped_strings:
        match = re.fullmatch(r"(CTV \d{4}) (.+?) \((\d+) units?\)", clean(text))
        if match:
            courses.setdefault(match[1], f"{match[1]} {match[2]}（{match[3]} 学分）")
    if courses:
        out.set("curriculum", "\n".join(courses.values()), url)
    else:
        out.miss("curriculum", "电影学院课程结构页未找到可读课程", url)


def daai_structure(html, url, out):
    for table in BeautifulSoup(html, "html.parser").select("table"):
        if table.find("th", string="Core Courses") and table.find("th", string="Elective Courses"):
            rows = [clean(row.get_text(" ")) for row in table.select("tr")]
            out.set("curriculum", "\n".join(filter(None, rows)), url)
            return
    out.miss("curriculum", "计算机科学系课程页未找到核心及选修课程表", url)


def curriculum_section(html, url, out, *, selector, marker):
    """按院系页面的课程区块取原文，保留折叠区中的课程、学分和选修条件。"""
    soup = BeautifulSoup(html, "html.parser")
    for decoration in soup.select("script, style, noscript"):
        decoration.decompose()
    sections = soup.select(selector)
    lines = [clean(line) for section in sections for line in section.stripped_strings]
    text = "\n".join(filter(None, lines))
    if text and marker.casefold() in clean(text).casefold():
        out.set("curriculum", text, url)
    else:
        out.miss("curriculum", "院系课程页未匹配到已配置的课程区块", url)


def music_structure(html, url, out):
    """音乐系公开页面把可见正文放在模板字符串中，按文本读取。"""
    doc = BeautifulSoup(html, "html.parser")
    for script in doc.find_all("script"):
        match = re.search(r"data:\s*\{\s*description:\s*`([\s\S]*?)`,", script.string or "")
        if not match:
            continue
        body = BeautifulSoup(match[1], "html.parser")
        start = next((h for h in body.select("h3") if clean(h.get_text()) == "Programme Structure"), None)
        if start:
            lines = []
            for block in start.find_next_siblings():
                if block.name == "h3":
                    break
                lines.append(clean(block.get_text(" ")))
            if "Curricular Structure Summary" in lines:
                out.set("curriculum", "\n".join(filter(None, lines)), url)
                return
    out.miss("curriculum", "音乐系项目页没读出课程结构正文", url)


def statement(html, url, out):
    """项目自己的网站上写的 PS 篇幅，教务处项目页没写时用。篇幅与教务处页同样看待：写“N 词的个人陈述”即不超过 N 词。"""
    text = clean(BeautifulSoup(html, "html.parser").get_text(" "))
    english = re.search(r"([\d,]+)-word personal statement(?: (outlining [^.;(]+))?", text, re.I)
    chinese = re.search(r"個人陳述.{0,80}?字數以不超過(一千|[\d,]+)字", text)
    if found := english or chinese:
        said = found[1]
        out.set("ps_word_limit", 1000 if said == "一千" else int(said.replace(",", "")), url)
        out.set("ps_limit_certainty", "found", url)
    if english and english[2]:
        out.set("ps_points", clean(english[2]), url)


PARSERS = {"ar_programme": ar_programme, "af_programme": af_programme, "af_structure": af_structure,
           "comm_structure": comm_structure, "chi_structure": chi_structure,
           "mfa_structure": mfa_structure, "daai_structure": daai_structure, "curriculum_section": curriculum_section,
           "music_structure": music_structure, "statement": statement, "on_offer": on_offer, "documents_required": documents_required, "admission": admission}
