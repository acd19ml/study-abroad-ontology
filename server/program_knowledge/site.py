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
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import yaml

from server.tasks import Explained

from .fetch import FetchFailed

SCHOOLS = Path(__file__).resolve().parents[2] / "config" / "schools"
NO_PAGE = "无法确定页面，待后台维护人员补充"
SILENT = "解析规则没有给出结论"
# 采集失败的待核对原因（fetch.FetchFailed.kind）；取不到不影响上次核实值（2.2 第 2 步）
FETCH_REASONS = {
    "network": "官网页面暂时取不到（网络），沿用上次核实值",
    "certificate": "官网页面证书校验失败，沿用上次核实值",
    "gone": "官网页面不存在或已跳转，待后台维护人员补充",
    "verification": "官网返回站点验证页，沿用上次核实值",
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
    return {name: url for name, url in found.items() if allowed(cfg, url)}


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


@dataclass
class Parsed:
    entry: str | None = None
    season: str | None = None
    values: dict = field(default_factory=dict)  # 项目要求的成员 -> 值
    sources: dict = field(default_factory=dict)  # 要求项 -> 来源页面
    rounds: list = field(default_factory=list)
    rounds_by_season: dict[str, list[dict] | None] = field(default_factory=dict)
    streams: list = field(default_factory=lambda: [""])  # 没有分支的项目为一个空字符串分支（数据表约定）
    materials: list = field(default_factory=list)
    min_conditions: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)  # 要求项 -> (原因, 页面)
    page_items: set[str] | None = field(default=None, repr=False)
    said: set[str] = field(default_factory=set, repr=False)  # 本页已给出结论的项

    def set(self, item: str, value, url: str):
        if self.page_items is not None and item not in self.page_items:
            return
        self.said.add(item)
        if item == "season":
            self.season = value
        elif item in ("rounds", "materials", "min_conditions", "streams"):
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
        self.set(item, None, url)

    def miss(self, item: str, reason: str, url: str | None):
        if self.page_items is None or item in self.page_items:
            self.said.add(item)
            self.pending.setdefault(item, (reason, url))


def render_pages(cfg: dict) -> set[str]:
    """学校配置声明要浏览器渲染的页面（fetch: render）：生产只用 HTTP，不取这些页面（Q-251）。"""
    pages = [pg for p in cfg.get("programs", []) for pg in p.get("pages", [])] + list(cfg.get("common_parsers", ()))
    return {pg["url"] for pg in pages if pg.get("fetch") == "render"}


_TURN: dict = defaultdict(threading.Lock)


class Pages:
    """取页函数，加上本轮已取到的页面：一轮同步中同一页只取一次（公共页、列表发现与项目自己的同步都会用到）。
    只留取成功的；过了时限或新一轮开始后重新取。"""

    def __init__(self, fetch, ttl: float = 1800):
        self.fetch, self.ttl, self._kept = fetch, ttl, {}

    def __call__(self, url: str) -> str:
        return self.fetch(url)

    def kept(self, url: str) -> str | None:
        at, html = self._kept.get(url, (0, None))
        return html if html is not None and time.monotonic() - at < self.ttl else None

    def keep(self, url: str, html: str) -> None:
        self._kept[url] = (time.monotonic(), html)

    def clear(self) -> None:
        self._kept.clear()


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
        try:
            html = fetch(url)
        except FetchFailed as ex:
            note(ex.kind, detail=ex.detail)
            raise
        if any(marker in html for marker in cfg.get("verification_markers", ())):
            note("verification", html)
            raise FetchFailed(url, "verification")
        note("ok", html)
        if isinstance(fetch, Pages):
            fetch.keep(url, html)
        return html


def parse_program(cfg: dict, name: str, entry: str | None, fetch, store=None) -> Parsed:
    """取页面并解析；对不上或取不到的项列为待核对，其余照常（2.2）。"""
    mod = parser(cfg)
    out = Parsed(entry=entry, values=dict(cfg.get("defaults", {})))
    covered = set()
    preferred = cfg.get("item_sources", {})
    program = configured(cfg, name)
    options = {page["url"]: page["options"] for page in (program["pages"] if program else []) if "options" in page}
    common = [(pg["parser"], pg["url"]) for pg in cfg.get("common_parsers", ())]
    for kind, url in pages(cfg, name, entry) + common:
        items = {item for item in mod.ITEMS[kind] if preferred.get(item, kind) == kind}
        covered |= items
        out.page_items = items
        if not allowed(cfg, url):
            for item in items:
                out.miss(item, "页面不在该校配置允许的范围内", url)
            continue
        try:
            html = acquire(cfg, url, fetch, store)
        except FetchFailed as ex:  # 保留上次核实值，相关项按失败类别待核对
            for item in items:
                out.miss(item, FETCH_REASONS[ex.kind], url)
            continue
        except Exception as ex:  # 未分类的取页失败（如录下的页面里没有该网址）
            for item in items:
                out.miss(item, f"页面抓取失败（{type(ex).__name__}）", url)
            continue
        out.said = set()
        try:
            mod.PARSERS[kind](html, url, out, **options.get(url, {}))
        except Exception as ex:  # 规则出错是代码问题，不转 AI（第 5 节）
            for item in items:
                out.miss(item, f"解析规则出错（{type(ex).__name__}）", url)
            continue
        for item in sorted(items - out.said - set(cfg.get("defaults", {}))):
            out.miss(item, SILENT, url)
    out.page_items = None
    for item in mod.REQUIRED:
        if item not in covered:
            out.miss(item, NO_PAGE, None)
    for item in list(out.pending):
        out.values.pop(item, None)
        out.sources.pop(item, None)
    return out


# ---------- 扩展点实现（Q-236）：输入输出用模型的对象和成员名称 ----------

SITE_LIST = "ext.apply.site_list"
SITE_PARSER = "ext.apply.site_parser"
SUB_ITEMS = ("season", "streams")  # 定位要求用，不是要求项
REQUIREMENT_ROUNDS = "申请批次"
REQUIREMENT_SOURCES = "要求项出处"
REQUIREMENT_PENDING = "待核对项"


class SiteError(Explained):
    """无法定位要求所属的申请季或分支，任务按失败重试（第 5 节）。"""


def _round_records(rounds):
    return [{"批次名称": x["round_name"], "开放日期": x.get("opens_on"), "截止日期": x.get("closes_on")} for x in rounds]


def extensions(projection, schools: dict, fetch, store=None) -> dict:
    req = projection.object("项目要求")
    names = {m.column: m for m in req.members.values() if m.column and not m.list}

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
        values = {names[c].name: names[c].name_of(v) for c, v in r.values.items() if c in names}
        official_name = cfg.get("program_names", {}).get(urlsplit(entry or "").path.rsplit("/", 1)[-1], name)
        if "materials" in r.sources:
            values["材料要求"] = r.materials
        sources = [{"要求项": k, "来源页面": u} for k, u in r.sources.items() if k not in SUB_ITEMS]
        pending = [{"要求项": k, "待核对原因": why, "来源页面": u}
                   for k, (why, u) in r.pending.items() if k not in SUB_ITEMS]
        requirements = []
        for season in r.rounds_by_season or (r.season,):
            season_values = values
            if r.rounds_by_season:
                batches = r.rounds_by_season[season]
                shared = {REQUIREMENT_ROUNDS: _round_records(batches or []),
                          REQUIREMENT_SOURCES: sources, REQUIREMENT_PENDING: pending}
                if batches:
                    shared[REQUIREMENT_SOURCES] = sources + [{"要求项": "rounds", "来源页面": r.sources["season"]}]
                else:
                    shared[REQUIREMENT_PENDING] = pending + [{
                        "要求项": "rounds", "待核对原因": "本申请季未读出可核实的批次日期", "来源页面": r.sources["season"],
                    }]
                season_values = {**values, **shared}
            requirements.extend({"申请季": season, "分支": stream, **season_values} for stream in r.streams)
        return {
            "学校": {"学校名称": cfg["school_name"], "学校英文名称": cfg.get("school_en"), "国家或地区": cfg["region"]},
            "申请项目": {"项目名称": official_name, "项目英文名称": name,
                        "官网页面集合": [u for _, u in pages(cfg, name, entry)]},
            "项目要求": requirements,
            "申请批次": _round_records(r.rounds if "rounds" in r.sources else []),
            "最低申请条件项": [{"成绩项": k, "最低值": v}
                        for k, v in (r.min_conditions.items() if "min_conditions" in r.sources else ())],
            "要求项出处": sources,
            "待核对项": pending,
        }

    return {SITE_LIST: site_list, SITE_PARSER: site_parser}
