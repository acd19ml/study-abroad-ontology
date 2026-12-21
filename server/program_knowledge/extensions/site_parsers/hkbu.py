"""ext.apply.site_parser：香港浸会大学（C 类扩展点）。起点是确定性抓取原型（.scratch/release1-f1/sync-prototype/），
页面结构与找法见 docs/sources/official-site-survey-hkbu-2026-12-19.md；批次、分支的写法见 Q-235。"""
import datetime as dt
import re

from bs4 import BeautifulSoup

AR_ITEMS = ["season", "rounds", "streams", "min_requirements", "language_requirement", "min_conditions",
            "ps_word_limit", "ps_points", "ps_limit_certainty"]
ITEMS = {"ar_programme": AR_ITEMS, "af_programme": ["materials"], "af_structure": ["curriculum"],
         "comm_structure": ["curriculum"], "chi_structure": ["curriculum"],
         "mfa_structure": ["curriculum"], "daai_structure": ["curriculum"]}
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


def application_rounds(rows):
    start = INTAKE_PREFIX.sub("", next(iter(rows.get("Application Start Date", [])), ""))
    opens = date_iso(start) if re.fullmatch(DATE, start) else None
    deadlines = []
    for line in rows.get("Application Deadline", []):
        if line == "(Early closure of application upon quota full)":
            continue
        text = INTAKE_PREFIX.sub("", line)
        deadlines.extend(re.split(rf" / |(?<=\)) (?={DATE})", text))
    rounds = []
    for line in deadlines:
        suffix = re.fullmatch(rf"({DATE})(?: \(({AUDIENCE})\))?", line, re.I)
        prefix = re.fullmatch(rf"({AUDIENCE}) applicants: ({DATE})", line, re.I)
        if suffix:
            cutoff, name = suffix.groups()
        elif prefix:
            name, cutoff = prefix.groups()
        else:
            return []
        closes = date_iso(cutoff)
        if closes is None:
            return []
        rounds.append({"round_name": name.lower() if name else "Application Deadline", "opens_on": opens,
                       "closes_on": closes})
    if len({r["round_name"] for r in rounds}) != len(rounds):
        return []
    return sorted(rounds, key=lambda r: r["closes_on"])


def language_scores(text):
    """只记录能定位到该考试且明确为总分的单一门槛。"""
    if re.search(r"\b(?:sub-test|writing section|scale|each (?:section|component|band))\b", text, re.I):
        return {}
    toefl = set(re.findall(
        r"\bTOEFL(?: \(iBT\)| iBT)? (?:minimum )?score\s*(?:of(?: at least)?|:)\s*(\d{2,3})\b"
        r"|\bTOEFL:\s*(\d{2,3})\b"
        r"|\bscore of (\d{2,3}) \(internet-based(?: test)?\) (?:in|or above in) TOEFL\b", text, re.I))
    ielts = set(re.findall(
        r"\bIELTS(?: \(Academic\))?:?\s*(?:overall )?band(?: score)? (?:of(?: at least)?|at) (\d(?:\.\d)?)\b"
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
        href = a["href"]
        if re.search(r"/tpg-admissions/programmes/[\w-]+$", href):
            found.setdefault(clean(a.get_text()), href if href.startswith("http") else "https://ar.hkbu.edu.hk" + href)
    return found


def ar_programme(html, url, out):
    main = BeautifulSoup(html, "html.parser").find("main")
    if main is None:
        for item in AR_ITEMS:
            out.miss(item, "页面没有教务处项目正文", url)
        return
    rows = {}
    for p in main.select(".rte-field-row p"):
        t = p.find(class_="rte-field-row__title")
        if t:
            label = clean(t.get_text())
            t.extract()
            rows[label] = [clean(x) for x in p.get_text("\n").split("\n") if clean(x)]

    year = rows.get("Year of Entry")
    m = re.fullmatch(r"(\d{4}) (\w+)(?: \(\d{4}/\d{2} intake\))?", year[0]) if year else None
    if m and len(year) == 1:
        out.set("season", f"{m.group(1)}-{dt.datetime.strptime(m.group(2), '%B').month:02d}", url)
    else:
        out.miss("season", "没读出单一的入学年份和月份（Year of Entry）", url)

    rounds = application_rounds(rows)
    if rounds:
        out.set("rounds", rounds, url)
    else:
        out.miss("rounds", "截止日期的写法对不上（Application Deadline）", url)

    sel = main.find("td", string=re.compile(r"^\s*Selection Process\s*$"))
    if sel:
        conc = re.search(r"Application for ([\w ]+?Concentration)", clean(sel.find_next_sibling("td").get_text(" ")))
        if conc:
            out.set("streams", [NO_CONCENTRATION, conc.group(1)], url)

    headings = re.compile(r"^\s*(?:Academic Qualification|Language Proficiency(?: Requirements?)?)\s*:?\s*$")
    pane = next((tab for tab in main.select(".tab-pane") if tab.find(string=headings)), None)
    if pane is None:
        for item in ("min_requirements", "language_requirement", "min_conditions", "ps_word_limit", "ps_points"):
            out.miss(item, "没找到入学要求标签页", url)
        return
    sections, cur = {}, None
    for el in pane.find_all(["p", "li"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        b = el.find(["b", "strong"])
        if el.name == "p" and b and clean(b.get_text()) == clean(el.get_text()) and clean(el.get_text()):
            cur = clean(el.get_text()).rstrip(":")
            sections[cur] = []
        elif cur and clean(el.get_text()):
            sections[cur].append(clean(el.get_text(" ")))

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
        out.miss("language_requirement", "入学要求中未找到语言要求原文", url)
    scores = language_scores(lang)
    if scores:
        out.set("min_conditions", scores, url)
    else:
        out.miss("min_conditions", "语言要求没读出托福或雅思分数", url)
    ps = re.search(r"(\d+)-word (?:paper|essay)( in English)? (outlining .+?)(?=, and (?:a|A) sample|;|\.|$)",
                   " ".join(sections.get("Others", [])))
    if ps:
        out.set("ps_word_limit", int(ps.group(1)), url)
        out.set("ps_limit_certainty", "found", url)
        out.set("ps_points", clean(ps.group(3)), url)
    else:
        for item in ("ps_word_limit", "ps_points"):
            out.miss(item, "入学要求的 Others 中没读出文书词数", url)


PS_MATERIAL = re.compile(r"Personal statement\b", re.I)


def af_programme(html, url, out):
    anchor = BeautifulSoup(html, "html.parser").find(string=re.compile(r"Personal statement in English"))
    if not anchor:
        out.miss("materials", "没找到所需文件清单", url)
        return
    pane = anchor.find_parent(class_="tab-pane") or anchor.find_parent("div")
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


PARSERS = {"ar_programme": ar_programme, "af_programme": af_programme, "af_structure": af_structure,
           "comm_structure": comm_structure, "chi_structure": chi_structure,
           "mfa_structure": mfa_structure, "daai_structure": daai_structure}
