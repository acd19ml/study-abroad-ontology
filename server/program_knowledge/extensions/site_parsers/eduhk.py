"""香港教育大学：只按规则读研究生院的项目总表（中英文名称、学院、授课语言、项目网站）；要求由 AI 从各院系网站抽取（Q-266）。
同一项目的英语、中文授课版在总表上分列，要求不同，按两个项目记，名称里注明授课语言。
总表图例：# 为中文授课，* 为待大学批准。"""
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import NavigableString, PreformattedString

from ...extracted import page_lines
from ...fetch import FetchFailed
from ...site import FETCH_REASONS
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


HEADING = re.compile(r"^(?:Executive )?Master of ")
SHARED = re.compile(r"^Referee.s Reports")


def _sections(rows):
    """附加证明文件：各项目一段，最后一段适用于所有项目。返回 [(标题, 起, 止)]，标题可能折成两行。"""
    starts = [i for i, r in enumerate(rows) if HEADING.match(r) or SHARED.match(r)]
    return [(" ".join(rows[i:i + 2]), i, j) for i, j in zip(starts, [*starts[1:], len(rows)])]


def own_part(rows, name):
    key = lambda s: re.sub(r"[^a-z]", "", s.lower())
    want = key(re.sub(r"\s*\(Medium of Instruction:[^)]*\)", "", name))
    # 名称后面紧跟方括号里的缩写：避免较短的项目名对上较长的
    return next((rows[i:j] for title, i, j in _sections(rows)
                 if HEADING.match(title) and any(key(title[:m.start()]) == want or key(title[:m.end()]) == want for m in re.finditer(r"\[[^\]]*\]|\s\S+\]", title))), [])


def shared_part(rows):
    return next((rows[i:j] for title, i, j in _sections(rows) if SHARED.match(title)), [])


HEAD = re.compile(r"^[^•]*:$")
BULLET = re.compile(r"^(?:[•▪➢]|[ivx]+\))\s*")
SECTIONS = ("Proof of English Proficiency", "Additional Supporting Documents")
COVERED = re.compile(r"academic qualification|English language test|Other supporting document", re.I)  # 材料说明里已写得更细


def supporting_documents(rows):
    """《提交申请证明及文件》：按申请人背景分组，每份材料的名称前写明适用于谁。读不出返回空。"""
    if "Academic Documents" not in rows:
        return []
    group, items = "", []
    for row in rows[rows.index("Academic Documents") + 1:]:
        if row.startswith("Notes"):
            break
        if row in SECTIONS:
            group = ""
        elif HEAD.match(row):
            group = "" if row.startswith("Applicants from different") else row[:-1]
        elif BULLET.match(row):
            items.append([group, BULLET.sub("", row)])
        elif items:
            items[-1][1] += ("" if items[-1][1].endswith("/") else " ") + row
    out = []
    for group, text in items:
        if text.endswith(":") or text.startswith("Some master"):  # 引出下面各条的，或指向另一份文件的
            continue
        name, sample, after = text.partition(" [Sample] ")
        name = re.sub(r"^A (?:PDF )?scanned copy of (?:the |your |a )?", "", re.sub(r"(?:; and|[;.])$", "", name.strip()))
        need = "optional" if re.search(r"not required", text) else None if "if necessary" in text else "required"
        out.append({"material": f"{group}: {name}" if group else name, "category": "other", "necessity": need, "copies": None,
                    "note": after.rstrip(".") if sample else None})
    return out


def general_requirements(rows):
    """全校一般入学要求（英文页）：语言要求之前的各段，和“项目特定要求”一段；语言要求另有成员。"""
    try:
        start = rows.index("General Entrance Requirements", rows.index("For Taught Master’s Programmes")) + 1
        end = rows.index("Language Requirements", start)
        more = rows.index("Programme-specific Requirements", end) + 1
        return rows[start:end] + rows[more:next(i for i in range(more, len(rows)) if rows[i].startswith("Tips"))]
    except (ValueError, StopIteration):
        return []


def school_wide(cfg, read, out):
    """全校的一般入学要求与材料说明：版式固定，按规则读（Q-272）。读不到的列待核对，不沿用别处的概括说法。"""
    def rows(url, item):
        try:
            return page_lines(read(url))
        except FetchFailed as ex:
            out.miss(item, FETCH_REASONS[ex.kind], url)

    def put(item, value, url, quote):
        for d in (out.pending, out.partial):
            d.pop(item, None)
        out.set(item, value, url)
        out.quotes[item] = quote
    url = cfg["general_requirements"]
    if (found := rows(url, "min_requirements")) is not None:
        if text := "\n".join(general_requirements(found)):
            put("min_requirements", text, url, text)
        else:
            out.miss("min_requirements", "全校入学要求页没读出一般入学要求", url)
    url = cfg["supporting_documents"]
    if (found := rows(url, "materials")) is not None:
        if papers := supporting_documents(found):
            put("materials", papers, url, "\n".join(found[found.index("Academic Documents"):]))
            out.extras = [x for x in out.extras if not COVERED.search(x[0]["material"])]
        else:
            out.miss("materials", "全校材料说明没读出材料清单", url)
    url = cfg["additional_documents"]
    if "materials" not in out.pending and (found := rows(url, "materials")) is not None:
        if text := " ".join(shared_part(found)[1:]).partition(" Notes:")[0]:
            out.extra("materials", [{"material": name, "category": kind, "necessity": "optional", "copies": None, "note": text}
                                    for name, kind in (("referees’ reports", "other"), ("study statement", "ps")) if name in text], url)


def about(cfg, name, read):
    here = cfg["list_page"]
    row = next((r for r in _rows(read(here), here) if r[1] == name), None)
    if row is None:
        return {"values": {}, "sites": []}
    _, _, chinese, unit, medium = row
    extra = cfg.get("additional_documents")  # 按项目分列的附加材料：只取本项目那一段
    part = own_part(page_lines(read(extra)), name) if extra else []
    return {"values": {"offering_unit": unit, **({"program_name": chinese} if chinese else {}), **({"teaching_language": medium} if medium else {})},
            "sites": [], **({"listed": (extra, "\n".join(part))} if part else {})}
