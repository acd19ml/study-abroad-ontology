"""城大研究生院项目页与 Applicant Statement（Q-153、Q-183）。"""
import re
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup


STATEMENT_ITEMS = ["ps_points", "ps_word_limit", "ps_limit_certainty", "ps_submission", "ps_extra"]
ITEMS = {
    "programme": ["season", "rounds", "min_requirements", "language_requirement", "min_conditions",
                  "curriculum", "materials", "streams"],
    "applicant_statement": STATEMENT_ITEMS,
}
REQUIRED = ["curriculum", "ps_points", "ps_word_limit"]


def list_programs(html, url):
    found = {}
    for link in BeautifulSoup(html, "html.parser").select(".col-prog-title a[href]"):
        text = link.get_text("\n", strip=True)
        target = urlsplit(link["href"])
        # 官网目录在同一套 CityUHK Postgraduate Admissions 镜像上提供相同的项目路径。
        if target.netloc not in {"www.cityu.edu.hk", urlsplit(url).netloc}:
            continue
        if text and target.path.startswith("/en/pg/programme/program-list/"):
            found[text.splitlines()[0]] = urlunsplit(urlsplit(url)._replace(path=target.path))
    return found


def programme(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    label = soup.find("h2", string="Year of Entry")
    year = label.find_next_sibling(class_="prog_content").get_text(strip=True) if label else ""
    if re.fullmatch(r"\d{4}", year):
        out.set("season", f"{year}-09", url)
    else:
        out.miss("season", "研究生院项目页没读出 Year of Entry", url)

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
        out.set("rounds", [{"round_name": n, "opens_on": opens, "closes_on": d}
                           for n, d in (("local", local), ("non-local", nonlocal_date)) if d], url)
    else:
        out.miss("rounds", "研究生院项目页未公布可核实的截止日期", url)

    outlines = {t.get_text(" ", strip=True): t.find_next_sibling()
                for t in soup.select(".field--name-field-outline-title")}
    entrance = outlines.get("Entrance Requirements")
    if entrance:
        text = " ".join(entrance.stripped_strings)
        basic, sep, language = text.partition("Applicants whose entrance qualification")
        out.set("min_requirements", basic.strip(), url)
        if sep:
            out.set("language_requirement", sep + language, url)
            out.miss("min_conditions", "托福门槛按考试日期采用不同分制，参照语言要求原文", url)
        else:
            out.miss("language_requirement", "项目页未定位到语言要求段落", url)
    else:
        out.miss("min_requirements", "没找到 Entrance Requirements", url)
        out.miss("language_requirement", "没找到 Entrance Requirements", url)
    courses = outlines.get("Course Description")
    if courses:
        out.set("curriculum", courses.get_text("\n", strip=True), url)
        code = urlsplit(url).path.rsplit("/", 1)[-1]
        if code == "p25":
            match = re.search(r"two streams \(([^()]+) and ([^()]+)\)", courses.get_text(" ", strip=True))
            streams = list(match.groups()) if match else []
        elif code == "p81":
            titles = [node.get_text(" ", strip=True) for node in courses.find_all("strong")]
            streams = [re.sub(r"^\d+\.\s*", "", title) for title in titles if title.endswith(" Stream")]
        else:
            streams = []
        expected = {"p25": 2, "p81": 4}.get(code)
        if expected and len(streams) == expected and len(set(streams)) == expected:
            out.set("streams", streams, url)
        elif expected:
            out.miss("streams", "研究生院项目页没读出完整的项目分支", url)
        else:
            out.set("streams", [""], url)  # 没有分支：单一分支
    else:
        out.miss("curriculum", "没找到 Course Description", url)
        out.miss("streams", "没找到 Course Description，无法确定项目分支", url)
    out.miss("materials", "未取得项目的完整申请材料清单", url)


def applicant_statement(html, url, out):
    code = urlsplit(out.entry or "").path.rsplit("/", 1)[-1].upper()
    soup = BeautifulSoup(html, "html.parser")
    anchor = soup.find("a", attrs={"name": code})
    if not anchor and soup.select_one('script[src^="/_Incapsula_Resource"]'):
        for item in STATEMENT_ITEMS:
            out.miss(item, "研究生院 Applicant Statement 返回站点验证页", url)
        return
    header = anchor.find_parent("p") if anchor else None
    if header is None:
        for item in STATEMENT_ITEMS:
            out.miss(item, "研究生院 Applicant Statement 页没有该项目", url)
        return
    answer = []
    if header:
        for node in header.find_next_siblings(["p", "ol"]):
            if node.name == "p" and node.select_one("a[name]"):
                break
            if node.name == "ol":
                answer = [" ".join(li.get_text(" ", strip=True).split()) for li in node.find_all("li", recursive=False)]
                break

    points, extra = [], []
    for line in answer:
        if line.lower().startswith("please upload your statement as a separate document"):
            out.set("ps_submission", "upload", url)
        elif line.lower().startswith("applicants are not required to submit a portfolio"):
            extra.append(line)
        elif line:
            points.append(line)
    if points:
        out.set("ps_points", "\n".join(f"{i}. {point}" for i, point in enumerate(points, 1)), url)
    else:
        out.miss("ps_points", "研究生院 Applicant Statement 页未读出该项目的作答要点", url)
    if extra:
        out.set("ps_extra", "\n".join(extra), url)
    else:
        out.none("ps_extra", url)  # 已读到该项目的作答说明，没有附带要求
    if not out.told("ps_submission"):
        out.set("ps_submission", "unspecified", url)  # 官网未说明（Q-205）
    heading = header.get_text(" ", strip=True) if header else ""
    limit = re.search(r"no more than\s+(\d+)\s+words", heading, re.I)
    if limit:
        out.set("ps_word_limit", int(limit[1]), url)
        out.set("ps_limit_certainty", "found", url)
    else:
        for item in ("ps_word_limit", "ps_limit_certainty"):
            out.miss(item, "研究生院 Applicant Statement 页未读出该项目的词数上限", url)


PARSERS = {"programme": programme, "applicant_statement": applicant_statement}
