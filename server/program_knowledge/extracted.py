"""没有解析规则的学校：收集一个项目的官网页面、核对 AI 给的引文、与全校要求归并（模块设计 2.4，Q-266、Q-270）。

AI 只负责指出原文在哪里：文字类的要求直接用引文作值；日期、数字、取值另外核对与引文相符。对不上的不采用，列待核对。
"""
from __future__ import annotations

import copy
import re
import unicodedata
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from bs4.element import NavigableString, PreformattedString

from . import site
from .extensions.ai_extract_requirement import TEXT_ITEMS
from .fetch import FetchFailed
from .site import NOT_MODELED, PROGRAMME, SCHOOL, UNCLEAR, Missing, Parsed

UNSUPPORTED = "AI 给出的内容在官网原文中核对不上，没有采用，请对照官网核对"
SEVERAL = "官网按语言或份数分别写了篇幅上限，不能取其中一个，请对照官网核对。原文："
PARTIAL = "AI 还给出了别的内容，在官网原文中核对不上，没有采用，可能不全，请对照官网核对"
NOT_FOUND = "AI 在已读的官网页面中没找到，请对照官网核对"
OTHER_LANGUAGE = "全校的语言要求只适用于英语授课的项目，项目页面没写自己的，请对照官网核对"
CHANGED = "官网内容与库中的不同，原值继续有效，请核对。官网现在是："
NO_INTAKE = "官网写了申请日期，但看不出是哪一季入学，没有采用，请对照官网核对"
CUT = "官网页面太长，没有读完，请对照官网核对"
# 没找到时要顾问核对的项（截止日期、学费、语言、材料、PS）；其余没找到的不列
CRITICAL = ("rounds", "tuition_fee", "language_requirement", "materials", "ps_limit_certainty")
LANGUAGE = ("language_requirement", "language_scores", "language_need", "language_exemption", "min_conditions")
# 全校共用页只取这些：其余是各项目自己的事
COMMON = {"rounds", "materials", "documents", "min_requirements", "teaching_language", "application_fee", "admission_deposit",
          "interview", "non_local_limits", *LANGUAGE}
EXAM_TOTAL = {"IELTS": "雅思总分", "TOEFL": "托福总分"}
MAX_PAGE, MAX_COMMON, MAX_TOTAL = 60_000, 40_000, 90_000  # 字符；单页或总量超过的截断，避免用量失控

# ---------- 收集页面 ----------

BLOCKS = {"p", "li", "tr", "div", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "section", "article", "dt", "dd", "dl", "br", "summary", "button"}
FIRST = re.compile(r"admission|appl(?:y|ication)|entrance|require|fee|tuition|deadline|faq|scholarship|preparatory|pre-?entry|interview|入學|申請|學費", re.I)
ONLY_CHINESE = re.compile(r"refer to (?:the )?Chinese version", re.I)
FILE = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|jpe?g|png|gif|mp4|zip)$", re.I)


def page_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for x in soup(["script", "style", "noscript", "nav", "header", "footer", "iframe", "svg", "select", "template"]):
        x.decompose()
    out: list[str] = []

    def walk(node):
        for x in node.children:
            if isinstance(x, NavigableString):
                if not isinstance(x, PreformattedString):  # 注释等
                    out.append(re.sub(r"\s+", " ", x))
            elif x.name in BLOCKS:
                out.append("\n")
                walk(x)
                out.append("\n")
            else:
                walk(x)
                if x.name in ("td", "th"):
                    out.append(" | ")
    walk(soup.body or soup)
    rows = (re.sub(r"\s+", " ", r).strip(" |") for r in "".join(out).split("\n"))
    return [r for r in rows if r]


def _tidy(cfg, url: str) -> str:
    url = url.split("#")[0]
    url = cfg.get("moved", {}).get(url, url)
    return url.rstrip("/") if cfg.get("strip_slash") else url


def _down(ex: FetchFailed) -> None:
    """临时打不开的页面：任务失败后重试，不拿不全的页面去问大模型。已取到的页面留着，重试时只取没取到的。"""
    if ex.kind == "network":
        raise site.SiteError(f"官网页面暂时打不开：{ex.url}") from ex


def collect(cfg: dict, starts: list[str], read) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """从起始页沿它下一级的链接找项目自己的页面：返回 [(网址, 文字)] 和取不到的 {网址: 原因}；有页面临时打不开时抛 SiteError。
    只跟起始页路径之下、学校配置允许的网址；与申请有关的先取，数量和层数有上限。"""
    limits = cfg.get("crawl", {})
    skip = re.compile(limits["skip"], re.I) if limits.get("skip") else None
    roots = [_tidy(cfg, u) for u in dict.fromkeys(starts)]
    bases = [re.sub(r"/home/?$", "", r).rstrip("/") + "/" for r in roots]  # 网站从 /home 进入的，子页与它同级
    chinese = cfg.get("chinese_version")
    todo, seen, found, failed = [(u, 0) for u in roots], set(roots), [], {}
    bodies = set()
    while todo and len(found) < limits.get("max_pages", 12):
        url, level = todo.pop(0)
        if not site.allowed(cfg, url):
            failed[url] = "页面不在该校配置允许的范围内"
            continue
        try:
            html = read(url)
            if chinese and ONLY_CHINESE.search(html):  # 英文页没有内容，改读中文版
                url = url.replace(*chinese)
                html = read(url)
        except FetchFailed as ex:
            _down(ex)
            failed[url] = site.FETCH_REASONS[ex.kind]
            continue
        rows = page_lines(html)
        if tuple(rows) in bodies:
            continue
        bodies.add(tuple(rows))
        found.append((url, rows))
        if level >= limits.get("depth", 2):
            continue
        links = []
        for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
            href = str(a["href"])
            to = _tidy(cfg, urljoin(url + ("/" if cfg.get("strip_slash") and not href.startswith(("/", "http")) else ""), href))
            below = any(to.startswith(b) for b in bases)
            if to in seen or not below or FILE.search(urlsplit(to).path) or "@" in to or (skip and skip.search(to)):
                continue
            seen.add(to)
            links.append((to, level + 1, bool(FIRST.search(to + " " + a.get_text(" ")))))
        todo += [(u, n) for u, n, _ in sorted(links, key=lambda x: not x[2])]
        todo.sort(key=lambda x: (not FIRST.search(x[0]), x[1]) if x[0] not in roots else (False, -1))
    pages, cut = _trimmed(found)
    return pages, {**failed, **dict.fromkeys(cut, CUT)}


def _trimmed(found):
    """各页都有的行是导航和页脚，去掉；过长的截断，返回 (各页文字, 被截断的网址)。"""
    times = Counter(r for _, rows in found for r in set(rows))
    common = {r for r, n in times.items() if len(found) >= 4 and n >= max(3, len(found) * .6)}
    out, cut, room = [], [], MAX_TOTAL
    for url, rows in found:
        whole = "\n".join(r for r in rows if r not in common)
        text = whole[:min(MAX_PAGE, room)]
        if len(text) < len(whole):
            cut.append(url)
        room -= len(text)
        if text:
            out.append((url, text))
    return out, cut


# ---------- 核对引文 ----------

_SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‑": "-", "−": "-", "•": "", "·": "", "▪": "",
                       "\u200b": "", "\ufeff": "", "\u00ad": "", "|": ""})


def norm(text: str) -> str:
    """核对时不计空白、大小写、全半角、脚注符号和引号、连字符的写法。"""
    return re.sub(r"[\s#*†‡]+", "", unicodedata.normalize("NFKC", text).translate(_SAME)).lower()


class Evidence:
    def __init__(self, pages):
        self.pages = [(url, norm(text)) for url, text in pages]
        self.raw = dict(pages)

    def where(self, row) -> str | None:
        """引文所在的页面；AI 标错页的按实际所在的页。找不到为 None。"""
        text = row.get("quote") if isinstance(row, dict) else None
        want = norm(text) if isinstance(text, str) else ""
        if len(want) < 2:
            return None
        m = re.fullmatch(r"P(\d+)", str(row.get("page")))
        named = self.pages[int(m[1]) - 1:int(m[1])] if m and int(m[1]) else []
        return next((url for url, body in [*named, *self.pages] if want in body), None)

    def as_written(self, quote: str) -> str | None:
        """大模型顺手改了原文个别字（如改正错字）的：换成页面上那一整句。数字必须一字不差。"""
        want = norm(quote)
        if len(want) < 30:
            return None
        for text in self.raw.values():
            for line in text.split("\n"):
                have = norm(line)
                if abs(len(have) - len(want)) <= 3 and re.findall(r"\d+", have) == re.findall(r"\d+", want) \
                        and SequenceMatcher(None, have, want, autojunk=False).ratio() >= 0.98:
                    return line.strip()
        return None

    def restore(self, x):
        """答案中每处引文：页面上没有、但能找到几乎相同的一句的，换成页面上的写法。"""
        for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
            self.restore(v)
        if isinstance(x, dict) and isinstance(x.get("quote"), str) and not self.where(x):
            x["quote"] = self.as_written(x["quote"]) or x["quote"]

    def has(self, text) -> bool:
        return isinstance(text, str) and bool(norm(text)) and any(norm(text) in body for _, body in self.pages)


MONTHS = "january february march april may june july august september october november december".split()


def _dated(value, quote: str, body: str) -> str | None:
    """日期与引文相符才用：日、月在引文中，年在引文或同一页中。"""
    try:
        d = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    q = unicodedata.normalize("NFKC", quote).lower()
    name = MONTHS[d.month - 1]
    month = re.search(rf"(?<![a-z]){name[:3]}(?:{name[3:]}|t)?(?![a-z])", q) or re.search(rf"(?<!\d)0?{d.month}\s*(?:月|[/.-])|[/.-]\s*0?{d.month}(?!\d)", q)
    day = re.search(rf"(?<!\d)0?{d.day}(?!\d)", q)
    written = re.findall(r"(?<!\d)20\d\d(?!\d)", q)
    year = str(d.year) in written if written else str(d.year) in body or bool(re.search(rf"{d.year - 1}\s*[-/–]\s*{d.year % 100}(?!\d)", body))
    return value if month and day and year else None


def _numbered(value, quotes: list[str]) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value <= 0:
        return None
    return int(value) if any(re.search(rf"(?<!\d){int(value)}(?!\d)", re.sub(r"(?<=\d),(?=\d)", "", unicodedata.normalize("NFKC", q))) for q in quotes) else None


def _limits(quotes) -> set[str]:
    """引文中写明的篇幅上限（范围取上端）。多于一个的，说明按语言或份数分别规定。"""
    unit = r"\s*(?:個|个)?\s*(?:字|詞|词|words?\b|char(?:acter)?s?\b)"
    text = re.sub(r"(?<=\d),(?=\d)", "", unicodedata.normalize("NFKC", "\n".join(quotes)).translate(_SAME))
    text = re.sub(rf"\d+(?:{unit})?\s*(?:-|~|to|and|至|到)\s*(?=\d+{unit})", "", text, flags=re.I)
    return set(re.findall(rf"(\d+)-?{unit}", text, re.I))


def _rows(raw, key) -> list[dict]:
    v = raw.get(key)
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _word(x) -> str | None:
    return x.strip() if isinstance(x, str) and x.strip() else None


def check(raw: dict, pages: list[tuple[str, str]], seasons: list[str], items: set[str] | None = None) -> Parsed:
    """大模型的答案 -> 核对过的结论。items：只取这些项（全校共用页）。没找到的不作结论。"""
    ev, out, first = Evidence(pages), Parsed(page_items=items), pages[0][0] if pages else None

    def take(item, value, url, quotes):
        out.set(item, value, url)
        if item in out.sources:
            out.quotes[item] = "\n".join(dict.fromkeys(quotes))

    def refuse(item, why=UNSUPPORTED):
        if item not in out.sources:
            out.miss(item, why, first, NOT_MODELED if why.startswith(SEVERAL) else UNCLEAR)  # 页面读到了，要人对照原文判断
        elif first:
            out.partial[item] = out.sources[item]

    ev.restore(raw := copy.deepcopy(raw))

    def quoted(rows):
        good = [(x["quote"].strip(), url) for x in rows if (url := ev.where(x))]
        return list(dict.fromkeys(q for q, _ in good)), (good[0][1] if good else None)

    for x in _rows(raw, "items"):
        item = x.get("item")
        if item not in TEXT_ITEMS or not (given := _rows(x, "quotes")):
            continue
        quotes, url = quoted(given)
        if quotes:
            value = "\n".join(quotes)
            if item == "contact_email":
                value = "、".join(dict.fromkeys(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", value)))
            take(item, value, url, quotes) if value else None
        else:
            refuse(item)
    need = raw.get("language_need")
    if isinstance(need, dict) and need.get("value") in ("required", "not_required"):
        if url := ev.where(need):
            take("language_need", need["value"], url, [need["quote"]])
        else:
            refuse("language_need")

    _rounds(raw, ev, seasons, take, refuse)
    _scores(raw, ev, take, refuse)
    _papers(raw, ev, out, take, refuse)
    ps = raw.get("ps")
    if isinstance(ps, dict):
        _ps(ps, quoted, take, refuse)
    return out


def seasons_of(cfg: dict, pages) -> list[str]:
    """一个项目可能的入学年月：学校配置的各季，加上它的页面提到了的以后的季（later_seasons：入学年月 -> 页面上的写法）。
    只在提到时才加：送给大模型的内容不变，其他项目就不必重新抽取。"""
    later = [s for s, words in cfg.get("later_seasons", {}).items() if any(re.search(words, text, re.I) for _, text in pages)]
    return sorted({*cfg["seasons"], *later})


def _before(season: str, months: int) -> str:
    n = int(season[:4]) * 12 + int(season[5:]) - 1 - months
    return f"{n // 12}-{n % 12 + 1:02d}-01"


def _intake(x: dict, dates: dict, seasons: list[str]) -> str | None:
    """批次的入学年月：大模型标的与截止日期不矛盾就用；没标或矛盾的，日期只对得上一季时用那一季，否则为 None。
    对得上：截止在入学前一年内，开放在入学前 14 个月内（学校常提前 13 个月开放）。"""
    opens, closes = (str(dates.get(k) or "") for k in ("opens_on", "closes_on"))
    fits = [s for s in seasons if not closes or _before(s, 12) <= closes < _before(s, 0)]
    if x.get("intake") in fits:
        return x["intake"]
    fits = [s for s in fits if not opens or _before(s, 14) <= opens]
    return fits[0] if len(fits) == 1 else None


def _rounds(raw, ev, seasons, take, refuse):
    rounds, quotes, source, bad, unclear = [], [], None, False, False
    for x in _rows(raw, "rounds"):
        if re.fullmatch(r"20\d\d-\d\d", str(x.get("intake"))) and x["intake"] not in seasons:
            continue  # 写明是不收的申请季
        url = ev.where(x)
        if url is None:
            bad = True
            continue
        body = unicodedata.normalize("NFKC", ev.raw[url])
        dates = {k: _dated(x.get(k), x["quote"], body) for k in ("opens_on", "closes_on", "results_on") if x.get(k)}
        if x.get("closes_on") and not dates.get("closes_on"):
            bad = True
            continue
        if not dates.get("closes_on") and not x.get("rolling"):
            continue  # 只有开放日期的不成一个批次
        if (intake := _intake(x, dates, seasons)) is None:
            unclear = True
            continue
        who = x.get("applicant") if x.get("applicant") in ("local", "non_local") else None
        name = _word(x.get("name"))
        name = name if name and ev.has(name) else {"local": "Local", "non_local": "Non-local"}.get(who or "") or "Application Deadline"
        row = {"round_name": name, "applicant_scope": who, "season": intake, "rolling": "yes" if x.get("rolling") is True and not dates.get("closes_on") else None, **dates}
        if any((r["season"], r["applicant_scope"], r.get("closes_on")) == (intake, who, row.get("closes_on")) for r in rounds):
            continue
        if any((r["season"], r["round_name"]) == (intake, name) for r in rounds):  # 同名的（如本地、非本地）加上区分
            row["round_name"] = f"{name}（{ {'local': 'Local', 'non_local': 'Non-local'}.get(who or '') or row.get('closes_on') or len(rounds) + 1}）"
        rounds.append(row)
        quotes.append(x["quote"])
        source = source or url
    if rounds:
        take("rounds", rounds, source, quotes)
    if bad:
        refuse("rounds")
    if unclear:
        refuse("rounds", NO_INTAKE)


def _scores(raw, ev, take, refuse):
    scores, quotes, totals, source, bad = [], [], {}, None, False
    for x in _rows(raw, "language_scores"):
        exam, least = _word(x.get("exam")), _word(x.get("min_score"))
        if not exam or not least or any(s["exam"] == exam for s in scores):
            continue
        url = ev.where(x)
        if url and not ev.has(least):  # 分几行写的被合成一句：逐段核对
            parts = [t.strip() for t in re.split(r"[/;；\n]", least) if t.strip()]
            least = "；".join(parts) if len(parts) > 1 and all(ev.has(t) for t in parts) else None
        if url is None or not least:
            bad = True
            continue
        scores.append({"exam": exam, "min_score": least, **{k: _word(x.get(k)) if ev.has(x.get(k)) else None for k in ("validity", "not_accepted")}})
        quotes.append(x["quote"])
        source = source or url
        value, total = x.get("min_value"), EXAM_TOTAL.get(exam)
        if total and isinstance(value, (int, float)) and not isinstance(value, bool) and re.search(rf"(?<![\d.]){value:g}(?:\.0)?(?![\d.]*\d)", x["quote"]):
            totals[total] = float(value)
    if scores:
        take("language_scores", scores, source, quotes)
        if totals:
            take("min_conditions", totals, source, quotes)
    if bad:
        refuse("language_scores")


def _need(x):
    return x.get("necessity") if x.get("necessity") in ("required", "optional") else None


def _title(name, quote, ev) -> str:
    """名称取页面上的写法；大模型缩写过、页面上找不到的，用引文原句。"""
    return name if ev.has(name) else re.sub(r"[\s;；,，。.、]*(?:以及|\band)?[\s;；,，。.、]*$", "", quote.strip())


def _papers(raw, ev, out, take, refuse):
    materials, documents, lost, missed = [], [], False, False
    for x in _rows(raw, "materials"):
        name, url = _word(x.get("material")), ev.where(x)
        if not name or not url:
            lost = True
            continue
        name = _title(name, x["quote"], ev)
        if not any(m["material"] == name for m, *_ in materials):
            n = x.get("copies")
            materials.append(({"material": name, "category": x.get("category") if x.get("category") in ("ps", "document") else "other",
                               "necessity": _need(x), "copies": n if isinstance(n, int) and not isinstance(n, bool) and 0 < n < 10 else None,
                               "note": _word(x.get("note")) if ev.has(x.get("note")) else None}, url, x["quote"]))
    if materials and raw.get("materials_complete") is True:
        take("materials", [m for m, *_ in materials], materials[0][1], [t for *_, t in materials])
    elif materials:  # 只提到个别材料：并入全校清单
        for m, url, text in materials:
            if out.page_items is None or "materials" in out.page_items:
                out.extra("materials", [m], url)
                out.quotes[f"materials:{m['material']}"] = text
        if lost:
            out.partial["materials"] = materials[0][1]
    if lost and not (materials and "materials" not in out.sources):
        refuse("materials")
    for x in _rows(raw, "documents"):
        name, url = _word(x.get("name")), ev.where(x)
        if not name or not url:
            missed = True
            continue
        name = _title(name, x["quote"], ev)
        if not any(d["document_name"] == name for d, *_ in documents):
            kept = {k: _word(x.get(key)) if ev.has(x.get(key)) else None
                    for k, key in (("points", "points"), ("length_limit", "length"), ("format", "format"), ("submission", "submission"))}
            documents.append(({"document_name": name, "necessity": _need(x), **kept}, url, x["quote"]))
    if documents:
        take("documents", [d for d, *_ in documents], documents[0][1], [t for *_, t in documents])
    if missed:
        refuse("documents")


def _ps(ps, quoted, take, refuse):
    for item, key in (("ps_points", "points"), ("ps_extra", "extra")):
        if given := _rows(ps, key):
            quotes, url = quoted(given)
            take(item, "\n".join(quotes), url, quotes) if quotes else refuse(item)
    quotes, url = quoted(_rows(ps, "quotes"))
    found = False
    if len(_limits(quotes)) > 1:
        why = SEVERAL + "\n".join(quotes)[:400]
        for item in ("ps_word_limit", "ps_limit_certainty"):
            refuse(item, why)
        ps = {**ps, "word_limit": None, "char_limit": None, "point_word_limit": None, "unlimited": None}
    for item, key in (("ps_word_limit", "word_limit"), ("ps_char_limit", "char_limit"), ("ps_point_word_limit", "point_word_limit")):
        if ps.get(key) is None:
            continue
        n = _numbered(ps[key], quotes)
        if n is None:
            refuse(item)
        else:
            take(item, n, url, [q for q in quotes if _numbered(n, [q])])
            found = True
    if ps.get("answer_mode") == "per_point" and quotes and _numbered(ps.get("point_word_limit"), quotes):
        take("ps_answer_mode", "per_point", url, quotes)
    if ps.get("submission") in ("fill_in", "upload") and quotes:
        take("ps_submission", ps["submission"], url, quotes)
    if found or (ps.get("unlimited") is True and quotes):
        take("ps_limit_certainty", "found" if found else "officially_unlimited", url, quotes)


# ---------- 归并、呈现 ----------

def combine(cfg: dict, own: Parsed, school: Parsed, entry: str) -> Parsed:
    """项目写了的用项目的，没写的用全校的（BR-42）；该有而都没找到的列待核对。"""
    out = Parsed(entry=entry)
    if own.values.get("language_need") == "not_required":  # 项目写明不要语言成绩：全校的分数、豁免都不适用
        for item, empty in (("language_scores", []), ("min_conditions", {})):
            own.set(item, empty, own.sources["language_need"])  # 算项目写了的，不再用全校的补
        school.said.discard("language_exemption")
    out.merge(own, PROGRAMME)
    unchecked = "language_scores" not in own.sources and next((own.pending[i] for i in ("language_need", "language_requirement") if i in own.pending), None)
    language = cfg.get("common_language_for")
    taught = str(out.values.get("teaching_language") or "")
    other = bool(language) and bool(re.search(r"chinese|putonghua|中文|普通話|普通话", taught, re.I)) and language.lower() not in taught.lower()
    if unchecked:  # 项目另写了语言要求但没核对上：不能拿全校的补（BR-42）
        out.pending.setdefault("language_requirement", unchecked)
    if other or unchecked:  # 全校的语言分数写明只适用于英语授课的项目
        for item in LANGUAGE:
            school.said.discard(item)
            school.sources.pop(item, None)
            school.pending.pop(item, None)
    out.merge(school, SCHOOL)
    partial = bool(out.extras) and "materials" not in out.sources and "materials" not in out.pending
    if not partial:
        out.add_extras()
    if partial:
        out.materials = [m for m, *_ in out.extras]
        for m, url, scope in out.extras:
            out.sources[f"materials:{m['material']}"], out.scopes[f"materials:{m['material']}"] = url, scope
        out.sources["materials"], out.scopes["materials"] = out.extras[0][1:]
    if out.values.get("language_need") == "not_required" and out.scopes.get("language_need") == PROGRAMME:
        out.said.add("language_requirement")
    for item in CRITICAL:
        if item not in out.sources and item not in out.pending and item not in out.said:
            out.pending[item] = Missing(NOT_FOUND, entry, UNCLEAR)
            if other and item == "language_requirement":
                where = cfg.get("other_language", {})
                out.pending[item] = Missing(OTHER_LANGUAGE + where.get("note", ""), where.get("page", entry), UNCLEAR)
    if "ps_limit_certainty" not in out.values:
        out.values["ps_limit_certainty"] = "not_found"
    out.values.setdefault("ps_submission", "unspecified")
    if partial:
        out.pending["materials"] = Missing("AI 只找到个别材料，没找到完整清单，请对照官网核对", entry, UNCLEAR)
    for page, scope in ((own, PROGRAMME), (school, SCHOOL)):
        for item, url in page.partial.items():
            if out.scopes.get(item) == scope or (scope == PROGRAMME and item in out.sources):
                out.pending.setdefault(item, Missing(PARTIAL, url, UNCLEAR))
    return out


def starts(cfg: dict, about: dict, entry: str | None) -> list[str]:
    extra = cfg.get("extra_pages", {})
    return [u for u in dict.fromkeys([entry, *about.get("sites", []), *extra.get(entry, [])]) if u]


def program(cfg: dict, name: str, entry: str | None, read, extract) -> tuple[Parsed, list[str]]:
    """取得一个项目的要求：(归并后的结论, 项目自己的页面)。extract 为扩展点的实现。"""
    about = site.parser(cfg).about(cfg, name, read)
    pages, failed = collect(cfg, starts(cfg, about, entry), read)
    first = _tidy(cfg, entry) if entry else (pages[0][0] if pages else None)

    def ask(title, found, asked):
        return extract({"项目名称": title, "申请季": asked, "官网页面": [{"网址": u, "文字": t} for u, t in found]}) if found else {}
    if about.get("listed"):  # 列表上写明的（授课语言、申请起止日期）也算项目自己的页面
        pages = [*pages, about["listed"]]
    usual, seasons = list(cfg["seasons"]), seasons_of(cfg, pages)
    own = check(ask(name, pages, seasons), pages, seasons) if pages else Parsed()
    for item, value in about["values"].items():
        own.set(item, value, cfg["list_page"])
    common, lost = [], {}
    for url in cfg.get("common_pages", []):
        try:
            rows = page_lines(read(url))
            common.append((url, "\n".join(rows)[:MAX_COMMON]))
        except FetchFailed as ex:
            _down(ex)
            lost[url] = site.FETCH_REASONS[ex.kind]
    school = check(ask(cfg["school_name"] + "全校统一说明（适用于各授课型硕士）", common, usual), common, usual, COMMON) if common else Parsed()
    if hasattr(site.parser(cfg), "school_wide"):  # 版式固定的全校文件按规则读，取代大模型的结论
        site.parser(cfg).school_wide(cfg, read, school)
    out = combine(cfg, own, school, first or cfg["list_page"])
    for url, why in {**failed, **lost}.items():  # 有页面没读到：没找到的项说明原因
        for item in CRITICAL:
            if item in out.pending and out.pending[item].reason == NOT_FOUND:
                out.pending[item] = Missing(why, url)
    out.season = usual[-1]
    return out, [u for u in dict.fromkeys([first, *(u for u, _ in pages)]) if u]


def extension(projection, schools: dict, read, ask):
    """“AI 抽取项目要求”的实现。read(cfg, 网址) 取一页；ask 为大模型（extensions.ai_extract_requirement.provider）。"""
    def run(inputs):
        school, prog = (inputs.get("学校") or {}).get("学校名称"), inputs.get("申请项目") or {}
        if (cfg := schools.get(school)) is None:
            raise site.SiteError(f"学校不在配置中：{school}")
        name = prog.get("项目名称") or ""
        r, urls = program(cfg, name, (prog.get("官网页面集合") or [None])[0], lambda url: read(cfg, url), ask)
        return present(projection, cfg, name, r, urls)
    return run


def present(projection, cfg: dict, name: str, r: Parsed, urls: list[str]) -> dict:
    """与“取得项目要求”相同的输出；有多个入学季批次的，每季一条，批次分开。"""
    base = site.present(projection, cfg, name, r, urls, ("quote",))
    seasons = sorted({x["season"] for x in r.rounds}) or [r.season]
    [q] = base["项目要求"]
    base["项目要求"] = [{**q, "申请季": s, site.REQUIREMENT_ROUNDS: site.round_records(projection, [x for x in r.rounds if x["season"] == s])}
                    for s in seasons]
    return base
