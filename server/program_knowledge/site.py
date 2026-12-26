"""官网取得（模块设计 2.1、2.2）：学校配置、允许访问的页面、按该校解析规则解析一个项目。

解析规则是扩展点 ext.apply.site_parser，每校一个文件 extensions/site_parsers/<学校编号>.py，提供：
  list_programs(html, url) -> {项目名称: 入口页}
  PARSERS = {页面类型: fn(html, url, out: Parsed)}；ITEMS = {页面类型: [该页负责的要求项]}；REQUIRED = [必须有页面提供的要求项]
"""
from __future__ import annotations

import importlib
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from typing import Any, NamedTuple
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import yaml
from opencc import OpenCC

from server.tasks import Explained

from .fetch import FetchFailed

SCHOOLS = Path(__file__).resolve().parents[2] / "config" / "schools"
UNREADABLE, UNCLEAR, NOT_MODELED = "unreadable", "unclear", "not_modeled"  # 原因类别的取值编号，决定由谁处理（模块设计 2.6）
NO_PAGE = "无法确定页面，待后台维护人员补充"
SILENT = "解析规则没有给出结论"
LATE = "官网写的截止日期晚于入学年月，可能是官网笔误，请核对"
# 采集失败的待核对原因（fetch.FetchFailed.kind）；取不到不影响上次核实值（2.2 第 2 步）
FETCH_REASONS = {
    "network": "官网页面暂时取不到（网络），请打开来源页面核对",
    "certificate": "官网页面证书校验失败，请打开来源页面核对",
    "gone": "官网页面不存在或已跳转，待后台维护人员补充",
    "verification": "官网要求浏览器验证，系统读不到，请打开来源页面核对",
    "render": "页面需浏览器渲染，人工核对",
}  # 完备性兜底（模块设计 2.0）：页面负责的项必须有值、明确没有或没读到之一


def load_schools(path: Path = SCHOOLS) -> dict[str, dict]:
    """按学校名称索引的学校配置。"""
    out = {}
    for f in sorted(path.glob("*.yaml")):
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        out[cfg["school_name"]] = cfg
    return out


def local_date(cfg: dict | None, now: datetime):
    """学校所在地的当天日期（Q-209：界面注明当地时间）。没有配置时按 UTC。"""
    return now.astimezone(ZoneInfo(cfg["timezone"]) if cfg else ZoneInfo("UTC")).date()


def parser(cfg: dict) -> Any:
    name = cfg.get("parser")
    return importlib.import_module(f"{__package__}.extensions.site_parsers.{name}") if name else None


def configured(cfg: dict, name: str) -> dict | None:
    return next((p for p in cfg.get("programs", []) if p["name"] == name), None)


def allowed(cfg: dict, url: str) -> bool:
    """只访问配置列出的页面和按配置允许跟随的链接；库中记录的链接不能扩大范围（实现设计 1.7）。"""
    if url == cfg.get("list_page") or url in cfg.get("common_pages", ()):
        return True
    if any(url == p.get("entry") or any(url == pg["url"] for pg in p["pages"]) for p in cfg.get("programs", [])):
        return True
    return any(re.match(pat, url) for pat in cfg.get("follow", []))


def list_programs(cfg: dict, fetch, store=None) -> dict[str, str]:
    found = parser(cfg).list_programs(acquire(cfg, cfg["list_page"], fetch, store), cfg["list_page"])
    skipped = cfg.get("skip_names")  # 不在范围内的项目（如博士课程），由学校配置写明
    return {name: url for name, url in found.items() if allowed(cfg, url) and not (skipped and re.search(skipped, name))}


def entry_page(cfg: dict, name: str, known: str | None) -> str | None:
    """页面定位的优先级（模块设计 2.0）：配置给出的入口（`entry`，或用入口解析规则的页面）优先；
    配置没给入口时，用库中记录或列表发现的入口。官网搬家后改配置即生效。"""
    p = configured(cfg, name) or {}
    declared = p.get("entry") or next((pg["url"] for pg in p.get("pages", []) if pg["parser"] == cfg["entry_parser"]), None)
    return declared or known


def pages(cfg: dict, name: str, entry: str | None) -> list[tuple[str, str]]:
    p = configured(cfg, name)
    entries = [(cfg["entry_parser"], entry)] if entry else []
    supplementary = [(pg["parser"], pg["url"]) for pg in p["pages"] if pg["parser"] != cfg["entry_parser"]] if p else []
    return entries + supplementary


LISTS = ("rounds", "materials", "min_conditions", "streams", "language_scores", "documents")  # 按子对象存的要求项
PROGRAMME, SCHOOL = "programme", "school"  # 来源范围（Q-266）
SHARED = ("validity", "not_accepted")  # 项目自己定了分数、没写这些时，用全校的


class Missing(NamedTuple):
    """没有核实的一项。"""
    reason: str
    page: str | None
    cause: str = UNREADABLE


@dataclass
class Parsed:
    entry: str | None = None
    season: str | None = None
    values: dict = field(default_factory=dict)  # 项目要求（及申请项目）的成员 -> 值
    sources: dict = field(default_factory=dict)  # 要求项（或“要求项:子项”）-> 来源页面
    scopes: dict = field(default_factory=dict)  # 同上 -> 来源范围
    quotes: dict = field(default_factory=dict)  # 同上 -> 引文（只有 AI 抽取的有）
    rounds: list = field(default_factory=list)
    rounds_by_season: dict[str, list[dict] | None] = field(default_factory=dict)
    streams: list = field(default_factory=lambda: [""])  # 没有分支的项目为一个空字符串分支（数据表约定）
    materials: list = field(default_factory=list)
    min_conditions: dict = field(default_factory=dict)
    language_scores: list = field(default_factory=list)
    documents: list = field(default_factory=list)
    extras: list = field(default_factory=list)  # 项目在全校清单之外另要的材料：(材料, 页面)
    pending: dict[str, Missing] = field(default_factory=dict)
    partial: dict = field(default_factory=dict)  # 要求项 -> 页面：有值，但另有内容核对不上没采用（只有 AI 抽取的有）
    page_items: set[str] | None = field(default=None, repr=False)
    said: set[str] = field(default_factory=set, repr=False)  # 已给出结论的项
    silent: set[str] = field(default_factory=set, repr=False)  # 其中结论为“官网没写”的

    def set(self, item: str, value, url: str):
        if self.page_items is not None and item not in self.page_items:
            return
        self.said.add(item)
        self.silent.discard(item)
        if item == "season":
            self.season = value
        elif item in LISTS:
            setattr(self, item, value)
        else:
            self.values[item] = value
        self.sources[item] = url

    def told(self, item: str) -> bool:
        """本页是否已对该项给出结论。"""
        return item in self.said

    def set_rounds_by_season(self, rounds: dict, url: str):
        """同页公布多个申请季：批次按季给出（Q-248），算作对“申请批次”给出了结论。"""
        if self.page_items is None or "rounds" in self.page_items:
            self.rounds_by_season = rounds
            self.said.add("rounds")

    def none(self, item: str, url: str):
        """官网明确没有（已查全该页）：记空值和出处；空值的含义见模型的 when_empty。"""
        self.set(item, {} if item == "min_conditions" else [] if item in LISTS else None, url)
        if item in self.said:
            self.silent.add(item)

    def set_or_none(self, item: str, value, url: str):
        self.set(item, value, url) if value else self.none(item, url)

    def extra(self, item: str, values: list, url: str):
        """项目在全校清单之外另外要的（只用于材料要求）：并入清单，各自记出处。"""
        self.extras += [(v, url, PROGRAMME) for v in values]

    def miss(self, item: str, reason: str, url: str | None, cause: str = UNREADABLE):
        if self.page_items is None or item in self.page_items:
            self.said.add(item)
            self.pending.setdefault(item, Missing(reason, url, cause))

    # ---------- 归并一页的结论 ----------
    def _take(self, page: "Parsed", item: str, scope: str):
        if item == "season":
            self.season = page.season
        elif item in LISTS:
            setattr(self, item, getattr(page, item))
        else:
            self.values[item] = page.values[item]
        self.sources[item], self.scopes[item] = page.sources[item], scope
        if item in page.quotes:
            self.quotes[item] = page.quotes[item]
        (self.silent.add if item in page.silent else self.silent.discard)(item)

    def merge(self, page: "Parsed", scope: str):
        """项目级页面：后读的更具体，有值时取代先前的结论。全校页：只补项目没写的；项目没读到的不补（BR-42）。
        入学条件、材料例外：全校的与项目自己的同时适用。入学条件另记一项；材料并进清单，各自记来源范围。"""
        for item in page.said:
            own = item in self.sources and item not in self.silent
            if scope == SCHOOL and (own or item in self.pending):
                if item == "language_scores" and own and item in page.sources:
                    self._fill_language(page)
                if item == "min_requirements":
                    self._keep_general(page)
                if item == "materials" and own and page.materials:
                    self._add_school_materials(page)
                continue
            if item in page.pending:
                self.pending[item] = page.pending[item]
            elif item not in page.sources:  # 批次按季给出的，出处随申请季
                continue
            elif item in page.silent and (item in self.sources or item in self.pending):
                continue
            else:
                self.pending.pop(item, None)
                self._take(page, item, scope)
        self.rounds_by_season = page.rounds_by_season or self.rounds_by_season
        self.extras += [(m, url, scope) for m, url, _ in page.extras]
        self.quotes |= {k: v for k, v in page.quotes.items() if ":" in k}
        self.said |= page.said

    def _add_school_materials(self, page: "Parsed"):
        url, lines = page.sources["materials"], page.quotes.get("materials", "").split("\n")
        for m in page.materials:
            self.extras.append((m, url, SCHOOL))
            if lines != [""]:
                name = m["material"].rpartition(": ")[2]
                page.quotes[f"materials:{m['material']}"] = next((x for x in lines if name in x), "\n".join(lines))

    def _keep_general(self, page: "Parsed"):
        if "min_requirements" in page.pending:
            self.pending["general_requirements"] = page.pending["min_requirements"]
        elif page.values.get("min_requirements"):
            self.values["general_requirements"] = page.values["min_requirements"]
            self.sources["general_requirements"], self.scopes["general_requirements"] = page.sources["min_requirements"], SCHOOL
            if quote := page.quotes.get("min_requirements"):
                self.quotes["general_requirements"] = quote

    def _fill_language(self, page: "Parsed"):
        common = {x["exam"]: x for x in page.language_scores}
        for key in SHARED:
            if any(x.get(key) for x in self.language_scores):
                continue
            for x in self.language_scores:
                if value := common.get(x["exam"], {}).get(key):
                    x[key] = value
                    self.sources[f"language_scores:{key}"] = page.sources["language_scores"]
                    self.scopes[f"language_scores:{key}"] = SCHOOL

    def add_extras(self):
        """项目给了完整清单的，它另要的已在其中，只并入全校的（名称相同的不重复）；清单取自全校说明时，并入项目另要的。"""
        if "materials" in self.pending or not self.extras:
            return
        complete = self.scopes.get("materials") == PROGRAMME and "materials" not in self.silent
        same = {_plain(m["material"]) for m in self.materials}
        ps = any(m.get("category") == "ps" for m in self.materials)
        self.materials = list(self.materials)
        for m, url, scope in self.extras:
            if complete and (scope == PROGRAMME or _plain(m["material"]) in same or (ps and m.get("category") == "ps")):
                continue
            if any(m["material"] == x["material"] for x in self.materials):
                continue
            self.materials.append(m)
            key = f"materials:{m['material']}" if complete or self.scopes.get("materials") == SCHOOL else "materials"
            self.sources[key], self.scopes[key] = url, scope
        self.silent.discard("materials")


def _plain(name: str) -> str:
    """材料名称去掉适用人群（“……：”之前）、括号、举例、条件、冠词和大小写，用来认出项目和全校写的是同一样。"""
    name = re.sub(r"\([^)]*\)|,?\s*\be\.g\..*|,?\s*\bif (?:necessary|any|applicable|available)\b.*", " ", name.rpartition(": ")[2])
    return re.sub(r"^(?:the|an?) ", "", re.sub(r"[^\w]+", " ", name).strip().lower())


def render_pages(cfg: dict) -> set[str]:
    """学校配置声明要浏览器渲染的页面（fetch: render）：生产只用 HTTP，不取这些页面（Q-251）。"""
    pages = [pg for p in cfg.get("programs", []) for pg in p.get("pages", [])] + list(cfg.get("common_parsers", ()))
    return {pg["url"] for pg in pages if pg.get("fetch") == "render"}


_TURN: dict = defaultdict(threading.Lock)


class Pages:
    """取页函数，加上本轮已取到的页面：一轮同步中同一页只取一次（公共页、列表发现与项目自己的同步都会用到）。
    只留取成功的，以及被站点验证页挡住的网址（同一轮不反复请求）；过了时限或新一轮开始后重新取。"""

    def __init__(self, fetch, ttl: float = 1800):
        self.fetch, self.ttl, self._kept = fetch, ttl, {}
        self._blocked: dict[str, float] = {}

    def __call__(self, url: str) -> str:
        return self.fetch(url)

    def kept(self, url: str) -> str | None:
        at, html = self._kept.get(url, (0, None))
        return html if html is not None and time.monotonic() - at < self.ttl else None

    def keep(self, url: str, html: str) -> None:
        self._kept[url] = (time.monotonic(), html)

    def blocked(self, url: str) -> bool:
        return url in self._blocked and time.monotonic() - self._blocked[url] < self.ttl

    def block(self, url: str) -> None:
        self._blocked[url] = time.monotonic()

    def clear(self) -> None:
        self._kept.clear()
        self._blocked.clear()


def acquire(cfg: dict, url: str, fetch, store=None) -> str:
    """取一页（第 ③ 步）：按配置跳过要渲染的页面，按配置的特征识别站点验证页。失败抛 FetchFailed。
    store（page_store.Store）记下每次取页的结果，页面落在数据盘。"""
    def note(outcome, html=None, detail=None):
        if store is not None:
            store.record(cfg.get("code", ""), url, outcome, html, detail)
    if url in render_pages(cfg):
        note("render")
        raise FetchFailed(url, "render")
    with _TURN[cfg.get("code", "")]:  # 多个任务同时执行时，同一所学校的页面仍依次取
        if isinstance(fetch, Pages) and (html := fetch.kept(url)) is not None:
            return html
        if isinstance(fetch, Pages) and fetch.blocked(url):
            raise FetchFailed(url, "verification")
        try:
            html = fetch(url)
        except FetchFailed as ex:
            note(ex.kind, detail=ex.detail)
            raise
        if any(marker in html for marker in cfg.get("verification_markers", ())):
            note("verification", html)
            if isinstance(fetch, Pages):
                fetch.block(url)
            raise FetchFailed(url, "verification")
        note("ok", html)
        if isinstance(fetch, Pages):
            fetch.keep(url, html)
        return html


def parse_program(cfg: dict, name: str, entry: str | None, fetch, store=None) -> Parsed:
    """取页面并解析；对不上或取不到的项列为待核对，其余照常（2.2）。"""
    mod = parser(cfg)
    defaults = cfg.get("defaults", {})
    out = Parsed(entry=entry, values=dict(defaults))
    covered = set()
    preferred = cfg.get("item_sources", {})
    program = configured(cfg, name)
    options = {page["url"]: page["options"] for page in (program["pages"] if program else []) if "options" in page}
    supplements = {(page["parser"], page["url"]) for page in (program["pages"] if program else []) if page.get("supplement")}
    common = [(pg["parser"], pg["url"], pg.get("scope", SCHOOL)) for pg in cfg.get("common_parsers", ())]
    for kind, url, scope in [(k, u, PROGRAMME) for k, u in pages(cfg, name, entry)] + common:
        items = {item for item in mod.ITEMS[kind] if preferred.get(item, kind) == kind}
        covered |= items
        if fills := (kind, url) in supplements:  # 只补前面的页面没给出的项；这一页也没写的，保留前面的原因
            items &= set(out.pending)
            if not items:
                continue
        page = Parsed(entry=entry, page_items=items)
        _read(cfg, mod, kind, url, page, fetch, store, options.get(url, {}))
        for item in sorted(items - page.said - set(defaults)) if not fills else ():
            page.miss(item, SILENT, url)
        out.merge(page, scope)
    out.add_extras()
    for item in mod.REQUIRED:
        if item not in covered:
            out.miss(item, NO_PAGE, None)
    for item in list(out.pending):
        out.values.pop(item, None)
        out.sources.pop(item, None)
    by_season = {**({out.season: out.rounds} if out.season else {}), **out.rounds_by_season}
    if any(str(x.get("closes_on") or "") >= f"{s}-01" for s, rounds in by_season.items() for x in rounds or ()):
        out.pending.setdefault("rounds", Missing(LATE, out.sources.get("rounds") or entry, UNCLEAR))  # 照官网的写法入库，同时提示核对
    return out


def _read(cfg, mod, kind, url, page, fetch, store, options) -> None:
    """取一页并解析；页面取不到或规则出错时，该页负责的项都列待核对。"""
    def all_missed(reason):
        page.pending = {}
        for item in page.page_items:
            page.miss(item, reason, url)
    if not allowed(cfg, url):
        return all_missed("页面不在该校配置允许的范围内")
    try:
        html = acquire(cfg, url, fetch, store)
    except FetchFailed as ex:  # 保留上次核实值，相关项按失败类别待核对
        return all_missed(FETCH_REASONS[ex.kind])
    except Exception as ex:  # 未分类的取页失败（如录下的页面里没有该网址）
        return all_missed(f"页面抓取失败（{type(ex).__name__}）")
    try:
        mod.PARSERS[kind](html, url, page, **options)
    except Exception as ex:  # 规则出错是代码问题，不转 AI（第 5 节）
        all_missed(f"解析规则出错（{type(ex).__name__}）")


# ---------- 扩展点实现（Q-236）：输入输出用模型的对象和成员名称 ----------

SITE_LIST = "ext.apply.site_list"
SITE_PARSER = "ext.apply.site_parser"
MATERIAL_DETAILS = ("copies", "necessity", "note")
SUB_ITEMS = ("season", "streams")  # 定位要求用，不是要求项
REQUIREMENT_ROUNDS = "申请批次"
REQUIREMENT_SOURCES = "要求项出处"
REQUIREMENT_PENDING = "待核对项"


class SiteError(Explained):
    """无法定位要求所属的申请季或分支，任务按失败重试（第 5 节）。"""




_SIMPLIFIED = OpenCC("hk2s")


def programme_name(cfg: dict, parsed, english: str) -> str:
    """项目名称统一为简体中文（Q-267）：官网的中文名（学校配置写明的优先，如同校重名的）转成简体，括号用全角；
    官网没有中文名的用英文名，不翻译。"""
    slug = urlsplit(parsed.entry or "").path.rsplit("/", 1)[-1]
    official = cfg.get("program_names", {}).get(slug) or parsed.values.get("program_name")
    if not official:
        return english
    name = _SIMPLIFIED.convert(official).replace("(", "（").replace(")", "）").strip(" *")
    return re.sub(r"\s+(?=（)|(?<=）)\s+", "", name)


def unit_name(cfg: dict, unit: str | None) -> str | None:
    """开设学院：官网中文名（页面只有英文的，由学校配置 unit_names 给出官网中文名）转成简体；配置没有的保留官网写法。"""
    return _SIMPLIFIED.convert(cfg.get("unit_names", {}).get(unit, unit)) if unit else unit


def _records(projection, obj, columns, rows):
    """解析结果（列名）-> 模型的成员名称；官网没给的为空。"""
    members = {m.column: m for m in projection.object(obj).members.values()}
    return [{members[c].name: members[c].name_of(x.get(c)) for c in columns} for x in rows]


def round_records(projection, rounds):
    return _records(projection, REQUIREMENT_ROUNDS, ("round_name", "applicant_scope", "opens_on", "closes_on",
                                                     *(c for c in ("results_on", "rolling") if any(r.get(c) for r in rounds))), rounds)


def present(projection, cfg: dict, name: str, r: Parsed, urls: list[str], more: tuple = ()) -> dict:
    """解析结果 -> 扩展点的输出（模型的对象和成员名称）。more：出处另带的列。"""
    names = {m.column: m for m in projection.object("项目要求").members.values() if m.column and not m.list}
    prog_names = {m.column: m for m in projection.object("申请项目").members.values() if m.column and not m.list}
    columns = ("item", "source_page", "source_scope", *more)
    values = {names[c].name: names[c].name_of(v) for c, v in r.values.items() if c in names}
    sources = _records(projection, REQUIREMENT_SOURCES, columns,
                      [{"item": k, "source_page": u, "source_scope": r.scopes.get(k), **({"quote": r.quotes[k]} if k in r.quotes else {})}
                       for k, u in r.sources.items() if k not in SUB_ITEMS])
    cause = projection.object(REQUIREMENT_PENDING).members["原因类别"].name_of
    pending = [{"要求项": k, "待核对原因": x.reason, "原因类别": cause(x.cause), "来源页面": x.page}
               for k, x in r.pending.items() if k not in SUB_ITEMS]
    requirements = []
    for season in r.rounds_by_season or (r.season,):
        season_values = values
        if r.rounds_by_season:
            batches = r.rounds_by_season[season or ""]
            shared = {REQUIREMENT_ROUNDS: round_records(projection, batches or []),
                      REQUIREMENT_SOURCES: sources, REQUIREMENT_PENDING: pending}
            if batches:
                shared[REQUIREMENT_SOURCES] = sources + _records(
                    projection, REQUIREMENT_SOURCES, columns,
                    [{"item": "rounds", "source_page": r.sources["season"], "source_scope": PROGRAMME}])
            else:
                shared[REQUIREMENT_PENDING] = pending + [{
                    "要求项": "rounds", "待核对原因": "本申请季未读出可核实的批次日期", "原因类别": cause(UNCLEAR), "来源页面": r.sources["season"],
                }]
            season_values = {**values, **shared}
        requirements.extend({"申请季": season, "分支": stream, **season_values} for stream in r.streams)
    return {
        "学校": {"学校名称": cfg["school_name"], "学校英文名称": cfg.get("school_en"), "学校简称": cfg.get("short_names"), "国家或地区": cfg["region"]},
        "申请项目": {"项目名称": programme_name(cfg, r, name), "项目英文名称": name,
                    "官网页面集合": urls,
                    **{prog_names[c].name: v for c, v in r.values.items() if c in prog_names and c != "program_name"},
                    **({prog_names["offering_unit"].name: unit_name(cfg, r.values["offering_unit"])} if "offering_unit" in r.values else {})},
        "项目要求": requirements,
        "申请批次": round_records(projection, r.rounds if "rounds" in r.sources else []),
        "最低申请条件项": [{"成绩项": k, "最低值": v}
                    for k, v in (r.min_conditions.items() if "min_conditions" in r.sources else ())],
        "语言成绩要求": _records(projection, "语言成绩要求", ("exam", "min_score", *SHARED), r.language_scores if "language_scores" in r.sources else []),
        "文书要求": _records(projection, "文书要求", ("document_name", "necessity", "points", "length_limit", "format", "submission"),
                        r.documents if "documents" in r.sources else []),
        "材料要求": _records(projection, "材料要求", ("material", "category", *MATERIAL_DETAILS),
                        [{"category": "other", **(m if isinstance(m, dict) else {"material": m})} for m in r.materials]
                        if "materials" in r.sources else []),
        "要求项出处": sources,
        "待核对项": pending,
    }


def extensions(projection, schools: dict, fetch, store=None) -> dict:
    def school_cfg(inputs):
        return schools.get((inputs.get("学校") or {}).get("学校名称"))

    def site_list(inputs):
        cfg = school_cfg(inputs)
        if cfg is None or parser(cfg) is None:
            return {"列表中的项目": []}
        return {"列表中的项目": [{"项目名称": n, "官网页面集合": [u]} for n, u in list_programs(cfg, fetch, store).items()]}

    def site_parser(inputs):
        cfg = school_cfg(inputs)
        prog = inputs.get("申请项目") or {}
        name = prog.get("项目名称") or ""
        if cfg is None:
            raise SiteError(f"学校不在配置中：{inputs.get('学校')}")
        entry = entry_page(cfg, name, (prog.get("官网页面集合") or [None])[0])
        r = parse_program(cfg, name, entry, fetch, store)
        if r.season is None or "season" in r.pending:
            raise SiteError(f"{name}：{r.pending.get('season', ('没读出申请季',))[0]}")
        if "streams" in r.pending:
            raise SiteError(f"{name}：{r.pending['streams'][0]}")
        return present(projection, cfg, name, r, [u for _, u in pages(cfg, name, entry)])

    return {SITE_LIST: site_list, SITE_PARSER: site_parser}
