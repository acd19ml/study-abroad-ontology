"""官网取得（模块设计 2.1、2.2）：学校配置、允许访问的页面、按该校解析规则解析一个项目。

解析规则是扩展点 ext.apply.site_parser，每校一个文件 extensions/site_parsers/<学校编号>.py，提供：
  list_programs(html, url) -> {项目名称: 入口页}
  PARSERS = {页面类型: fn(html, url, out: Parsed)}；ITEMS = {页面类型: [该页负责的要求项]}；REQUIRED = [必须有页面提供的要求项]
"""
from __future__ import annotations

import importlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

SCHOOLS = Path(__file__).resolve().parents[2] / "config" / "schools"
NO_PAGE = "无法确定页面，待后台维护人员补充"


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


def parser(cfg: dict):
    name = cfg.get("parser")
    return importlib.import_module(f"{__package__}.extensions.site_parsers.{name}") if name else None


def configured(cfg: dict, name: str) -> dict | None:
    return next((p for p in cfg.get("programs", []) if p["name"] == name), None)


def allowed(cfg: dict, url: str) -> bool:
    """只访问配置列出的页面和按配置允许跟随的链接；库中记录的链接不能扩大范围（实现设计 1.7）。"""
    if url == cfg.get("list_page") or any(url == pg["url"] for p in cfg.get("programs", []) for pg in p["pages"]):
        return True
    return any(re.match(pat, url) for pat in cfg.get("follow", []))


def list_programs(cfg: dict, fetch) -> dict[str, str]:
    found = parser(cfg).list_programs(fetch(cfg["list_page"]), cfg["list_page"])
    return {name: url for name, url in found.items() if allowed(cfg, url)}


def entry_page(cfg: dict, name: str, known: str | None) -> str | None:
    p = configured(cfg, name)
    return p["pages"][0]["url"] if p else known


def pages(cfg: dict, name: str, entry: str | None) -> list[tuple[str, str]]:
    p = configured(cfg, name)
    if p:
        return [(pg["parser"], pg["url"]) for pg in p["pages"]]
    return [(cfg["entry_parser"], entry)] if entry else []


@dataclass
class Parsed:
    season: str | None = None
    values: dict = field(default_factory=dict)  # 项目要求的成员 -> 值
    sources: dict = field(default_factory=dict)  # 要求项 -> 来源页面
    rounds: list = field(default_factory=list)
    streams: list = field(default_factory=lambda: [""])  # 没有分支的项目为一个空字符串分支（数据表约定）
    materials: list = field(default_factory=list)
    min_conditions: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)  # 要求项 -> (原因, 页面)

    def set(self, item: str, value, url: str):
        if item == "season":
            self.season = value
        elif item in ("rounds", "materials", "min_conditions", "streams"):
            setattr(self, item, value)
        else:
            self.values[item] = value
        self.sources[item] = url

    def miss(self, item: str, reason: str, url: str | None):
        self.pending.setdefault(item, (reason, url))


def entry_season(cfg: dict, name: str, entry: str | None, fetch) -> str | None:
    """只读入口页的申请季（发现时判断已有项目是否缺少新的一季）。取不到时为 None。"""
    first = pages(cfg, name, entry)[:1]
    if not first or not allowed(cfg, first[0][1]):
        return None
    out = Parsed()
    try:
        parser(cfg).PARSERS[first[0][0]](fetch(first[0][1]), first[0][1], out)
    except Exception:
        return None
    return out.season


def parse_program(cfg: dict, name: str, entry: str | None, fetch) -> Parsed:
    """取页面并解析；对不上或取不到的项列为待核对，其余照常（2.2）。"""
    mod = parser(cfg)
    out = Parsed(values=dict(cfg.get("defaults", {})))
    covered = set()
    for kind, url in pages(cfg, name, entry):
        covered |= set(mod.ITEMS[kind])
        if not allowed(cfg, url):
            for item in mod.ITEMS[kind]:
                out.miss(item, "页面不在该校配置允许的范围内", url)
            continue
        try:
            html = fetch(url)
        except Exception as ex:  # 超时、404 等：保留上次核实值，相关项待核对
            for item in mod.ITEMS[kind]:
                out.miss(item, f"页面抓取失败（{type(ex).__name__}）", url)
            continue
        try:
            mod.PARSERS[kind](html, url, out)
        except Exception as ex:  # 规则出错是代码问题，不转 AI（第 5 节）
            for item in mod.ITEMS[kind]:
                out.miss(item, f"解析规则出错（{type(ex).__name__}）", url)
    for item in mod.REQUIRED:
        if item not in covered:
            out.miss(item, NO_PAGE, None)
    for item in list(out.pending):
        out.values.pop(item, None)
        out.sources.pop(item, None)
    return out
