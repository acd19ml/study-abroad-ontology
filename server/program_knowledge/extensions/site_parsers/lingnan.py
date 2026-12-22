"""岭南大学：只按规则读研究生院的项目列表（名称、学院、项目网站、授课语言、申请起止日期）；要求由 AI 从各院系网站抽取（Q-266）。"""
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .wording import clean

TABLE = "table.filter-with-table-listing-table"


def _rows(html, url):
    """(入口页, 名称, 学院, 项目网站, 整行文字)"""
    for table in BeautifulSoup(html, "html.parser").select(TABLE):
        unit = clean((table.find("thead") or table).get_text(" "))
        for tr in table.select("tr"):
            link = next((a for a in tr.find_all("a", href=True) if "/programmes-on-offer/" in a["href"]), None)
            if link is None:
                continue
            sites = [urljoin(url, str(a["href"])) for a in tr.find_all("a", href=True) if "bg2" in " ".join(a.get("class") or []) or "website" in a.get_text().lower()]
            cells = [clean(td.get_text(" ")) for td in tr.find_all("td")[:-1]]
            yield urljoin(url, str(link["href"])), clean(link.get_text(" ")), unit, sites, "\n".join(x for x in cells if x)


def list_programs(html, url):
    return {name: entry for entry, name, *_ in _rows(html, url)}


def about(cfg, name, read):
    here = cfg["list_page"]
    row = next((r for r in _rows(read(here), here) if r[1] == name), None)
    if row is None:
        return {"values": {}, "sites": []}
    slug = row[0].rsplit("/", 1)[-1]
    chinese = cfg["chinese_list_page"]
    zh = next((r for r in _rows(read(chinese), chinese) if r[0].rsplit("/", 1)[-1] == slug), None)
    return {"values": {"offering_unit": zh[2] if zh else row[2], **({"program_name": zh[1]} if zh else {})},
            "sites": row[3], "listed": (here, row[4])}
