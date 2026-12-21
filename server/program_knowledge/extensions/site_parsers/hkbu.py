"""ext.apply.site_parser：香港浸会大学（C 类扩展点）。起点是确定性抓取原型（.scratch/release1-f1/sync-prototype/），
页面结构与找法见 docs/sources/official-site-survey-hkbu-2026-12-19.md；批次、分支的写法见 Q-235。"""
import datetime as dt
import re

from bs4 import BeautifulSoup

AR_ITEMS = ["season", "rounds", "streams", "min_requirements", "language_requirement", "min_conditions", "ps_word_limit", "ps_points"]
ITEMS = {"ar_programme": AR_ITEMS, "af_programme": ["materials"], "af_structure": ["curriculum"], "comm_structure": ["curriculum"]}
REQUIRED = ["curriculum"]
NO_CONCENTRATION = "不选方向"


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def date_iso(text):
    return dt.datetime.strptime(clean(text), "%d %b %Y").date().isoformat()


def list_programs(html, url):
    found = {}
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = a["href"]
        if re.search(r"/tpg-admissions/programmes/[\w-]+$", href):
            found.setdefault(clean(a.get_text()), href if href.startswith("http") else "https://ar.hkbu.edu.hk" + href)
    return found


def ar_programme(html, url, out):
    main = BeautifulSoup(html, "html.parser").find("main")
    rows = {}
    for p in main.select(".rte-field-row p"):
        t = p.find(class_="rte-field-row__title")
        if t:
            label = clean(t.get_text())
            t.extract()
            rows[label] = [clean(x) for x in p.get_text("\n").split("\n") if clean(x)]

    year = rows.get("Year of Entry")
    m = re.fullmatch(r"(\d{4}) (\w+)", year[0]) if year else None
    if m:
        out.set("season", f"{m.group(1)}-{dt.datetime.strptime(m.group(2), '%B').month:02d}", url)
    else:
        out.miss("season", "没读出入学年份（Year of Entry）", url)

    start, deadline = rows.get("Application Start Date"), rows.get("Application Deadline")
    rounds = []
    for line in deadline or []:
        d = re.fullmatch(r"(\d{1,2} \w{3} \d{4}) \((non-local|local)\)", line)
        if not d:
            rounds = None
            break
        rounds.append({"round_name": d.group(2), "opens_on": date_iso(start[0]) if start else None, "closes_on": date_iso(d.group(1))})
    if rounds:
        out.set("rounds", sorted(rounds, key=lambda r: r["closes_on"]), url)
    else:
        out.miss("rounds", "截止日期的写法对不上（Application Deadline）", url)

    sel = main.find("td", string=re.compile(r"^\s*Selection Process\s*$"))
    if sel:
        conc = re.search(r"Application for ([\w ]+?Concentration)", clean(sel.find_next_sibling("td").get_text(" ")))
        if conc:
            out.set("streams", [NO_CONCENTRATION, conc.group(1)], url)

    anchor = main.find(string=re.compile(r"Language Proficiency Requirement"))
    if not anchor:
        for item in ("min_requirements", "language_requirement", "min_conditions", "ps_word_limit", "ps_points"):
            out.miss(item, "没找到入学要求标签页", url)
        return
    sections, cur = {}, None
    for el in anchor.find_parent(class_="tab-pane").find_all(["p", "li"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        b = el.find(["b", "strong"])
        if el.name == "p" and b and clean(b.get_text()) == clean(el.get_text()) and clean(el.get_text()):
            cur = clean(el.get_text())
            sections[cur] = []
        elif cur and clean(el.get_text()):
            sections[cur].append(clean(el.get_text(" ")))

    aq = " ".join(sections.get("Academic Qualification", []))
    if aq:
        out.set("min_requirements", aq, url)
    else:
        out.miss("min_requirements", "入学要求中没有 Academic Qualification 一段", url)
    lang = " ".join(sections.get("Language Proficiency Requirement", []))
    if lang:
        out.set("language_requirement", lang, url)
    toefl = re.search(r"(?:minimum )?TOEFL score of (\d+)", lang)
    ielts = re.search(r"band score of ([\d.]+) in IELTS|IELTS band score of ([\d.]+)", lang)
    if toefl and ielts:
        out.set("min_conditions", {"托福总分": int(toefl.group(1)), "雅思总分": float(next(g for g in ielts.groups() if g))}, url)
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
            units = re.search(r"(\d+)", r[2]) if len(r) > 2 else None
            courses.append({"类别": label, "编号": m.group(1) + (f" 或 {m.group(2)}" if m.group(2) else ""),
                            "名称": re.sub(r"\s*#\s*\(CEF:[^)]*\)|\s*\*$", "", r[1]).strip(),
                            "学分": int(units.group(1)) if units else None})
    if courses:
        out.set("curriculum", _curriculum(courses), url)
    else:
        out.miss("curriculum", "课程结构页没读出课程", url)


PARSERS = {"ar_programme": ar_programme, "af_programme": af_programme, "af_structure": af_structure,
           "comm_structure": comm_structure}
