"""香港教育大学：只按规则读研究生院的项目总表（中英文名称、学院、授课语言、项目网站）；要求由 AI 从各院系网站抽取（Q-266）。
同一项目的英语、中文授课版在总表上分列，要求不同，按两个项目记，名称里注明授课语言。
总表图例：# 为中文授课，* 为待大学批准。"""
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import NavigableString, PreformattedString

from .wording import clean

DEGREE = re.compile(r"^(?:Executive )?Master of (?!Philosophy)")
CHINESE = "Chinese (mainly Putonghua)"


def _text(a) -> tuple[str, list[str]]:
    """(上标的图例符号, 各行文字)。总表里有没闭合的标签，后面的链接会套进前一个：只取直接属于本链接的文字。"""
    marks, text = "", ""
    for x in a.descendants:
        if x.find_parent("a") is not a:
            continue
        if x.name == "br":
            text += "\0"
        elif isinstance(x, NavigableString) and not isinstance(x, PreformattedString):
            if x.find_parent("sup"):
                marks += x
            else:
                text += x
    return marks, [clean(t) for t in text.split("\0") if clean(t)]


def _rows(html, url):
    """(入口页, 英文名称, 中文名称, 学院, 授课语言)"""
    for section in BeautifulSoup(html, "html.parser").select("details.programme-section"):
        unit = clean((section.find("strong") or section).get_text(" "))
        unit = re.sub(r"^Offered by\s+|\s*\([A-Z]+\)$", "", unit)
        for a in section.find_all("a", href=True):
            marks, text = _text(a)
            if not text or not DEGREE.match(text[0]):
                continue
            english, _, medium = re.sub(r"[#*]", "", text[0]).partition("/ Medium of Instruction:")
            english = re.sub(r"\s*\[[^\]]*\]?\s*[#*\s]*$", "", english.strip()).strip()
            chinese = next((x for x in text[1:] if re.search(r"[\u4e00-\u9fff]", x)), "").partition("/")[0].strip(" #*")
            medium = clean(medium)
            if medium:  # 分列的两版
                english += f" (Medium of Instruction: {'Chinese' if medium.startswith('Chinese') else medium})"
                chinese = chinese and chinese + ("（中文授課）" if medium.startswith("Chinese") else "（英語授課）")
            yield urljoin(url, str(a["href"])).split("#")[0], english, chinese, unit, medium or (CHINESE if "#" in marks else "")


def list_programs(html, url):
    return {name: entry for entry, name, *_ in _rows(html, url)}


def about(cfg, name, read):
    here = cfg["list_page"]
    row = next((r for r in _rows(read(here), here) if r[1] == name), None)
    if row is None:
        return {"values": {}, "sites": []}
    _, _, chinese, unit, medium = row
    return {"values": {"offering_unit": unit, **({"program_name": chinese} if chinese else {}), **({"teaching_language": medium} if medium else {})},
            "sites": []}
