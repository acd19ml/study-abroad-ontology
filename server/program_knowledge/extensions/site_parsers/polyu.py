"""理大项目招生和院系课程页（Q-183）。"""
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup


ITEMS = {
    "study_programme": ["season", "rounds", "min_requirements", "materials", "ps_points", "ps_word_limit"],
    "bcc_curriculum": ["curriculum"],
    "admission": ["language_requirement", "min_conditions"],
}
REQUIRED = ["curriculum", "language_requirement"]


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


def study_programme(html, url, out):
    soup = BeautifulSoup(html, "html.parser")
    dates = [d.get_text("\n", strip=True) for d in soup.select(".deadline") if "Entry" in d.get_text()]
    season = re.search(r"\bSept (\d{4}) Entry\b", dates[0]) if dates else None
    if season:
        out.set("season", f"{season[1]}-09", url)
    else:
        out.miss("season", "招生页未找到九月入学的年份", url)
    rounds = {}
    for text in dates:
        for name, deadline in re.findall(r"^([\w ]+ Round):\s*(\d{4}-\d{2}-\d{2})$", text, re.M):
            rounds.setdefault(name, set()).add(deadline)
    if rounds and all(len(values) == 1 for values in rounds.values()):
        out.set("rounds", [{"round_name": n, "closes_on": next(iter(ds))} for n, ds in rounds.items()], url)
    else:
        out.miss("rounds", "项目页未找到明确且一致的申请批次截止日期", url)

    entrance = soup.select_one(".field--field-prog-entrance-req .field__item")
    if entrance:
        out.set("min_requirements", entrance.get_text("\n", strip=True), url)
    else:
        out.miss("min_requirements", "项目页没找到 Entrance Requirements", url)
    materials = []
    for doc in soup.select(".additional_document_item"):
        title = doc.select_one(".document_type")
        if title:
            label = title.get_text(" ", strip=True)
            materials.append({"material": label, "category": "ps" if label == "Personal Statement" else "other"})
    if materials:
        out.set("materials", materials, url)
    else:
        out.miss("materials", "招生页没有可读的材料清单", url)
    for item in ("ps_points", "ps_word_limit"):
        out.miss(item, "项目页未公布 PS 写作要点或词数上限", url)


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
    soup = BeautifulSoup(html, "html.parser")
    toefl = soup.find(string=re.compile(re.escape("Test of English as a Foreign Language (TOEFL)")))
    ielts = soup.find(string=re.compile(re.escape("International English Language Testing System (IELTS)")))
    if toefl and ielts:
        out.set("language_requirement", f"{toefl.strip()}\n{ielts.strip()}", url)
        out.miss("min_conditions", "托福门槛按考试日期采用不同分制，参照语言要求原文", url)
    else:
        out.miss("language_requirement", "学校招生说明没找到托福或雅思要求", url)
        out.miss("min_conditions", "学校招生说明没找到托福或雅思要求", url)


PARSERS = {"study_programme": study_programme, "bcc_curriculum": bcc_curriculum, "admission": admission}
