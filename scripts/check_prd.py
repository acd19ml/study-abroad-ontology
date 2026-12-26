"""需求文档的检查（需求标准第 5 节）：编号唯一、有出处、已排期、引用的编号存在；太长或写了实现用语的只提示。"""
from __future__ import annotations

import re

STORY = re.compile(r"^\*\*(US-\d{4}) ")
CRITERION = re.compile(r"^- (AC\d+)(?:（[^）]*）)?：")
ROW = re.compile(r"^\| ((?:BR|NFR|OQ)-\d+) \|")
DATED = r"Q-\d+|\b[BC]\d+\b|\bC\b|用户|合同|第 [\d.]+ 节|待确认"
SOURCE = re.compile(rf"（[^（）]*(?:{DATED}|(?:BR|NFR|US)-\d+)[^（）]*）|(?:见|按|同) ?(?:US|BR|NFR)-\d+")
LONG = 200
TECHNICAL = re.compile(r"数据库|数据表|接口路径|字段名|\bAPI\b|\bSSE\b|\bJSON\b|\bRedis\b|PostgreSQL|[a-z]+_[a-z_]+|/[a-z]+/")


def _stories(doc: str) -> dict[str, dict]:
    """故事 -> 说明和各条验收标准。"""
    out: dict[str, dict] = {}
    now = None
    for line in doc.splitlines():
        if m := STORY.match(line):
            now = out.setdefault(m[1], {"times": 0, "text": [], "criteria": []})
            now["times"] += 1
        elif line.startswith("#"):
            now = None
        if now is None:
            continue
        if m := CRITERION.match(line):
            now["criteria"].append((m[1], line))
        else:
            now["text"].append(line)
    return out


def _numbers(text: str) -> set[str]:
    """引用的编号；“US-1801～1805”“BR-01～BR-05”展开。"""
    out = set(re.findall(r"\b(?:US-\d{4}(?:-AC\d+)?|(?:BR|NFR|OQ|Q)-\d+)\b", text))
    for kind, a, b in re.findall(r"\b(US|BR|NFR|OQ|Q)-(\d+)[～~](?:\1-)?(\d+)\b", text):
        if kind != "US":
            out |= {f"{kind}-{n:0{len(a)}d}" for n in range(int(a), int(b) + 1)}
    return out


def _part(doc: str, title: str) -> str:
    m = re.search(rf"^## [\d.]+ {title}.*?(?=^## |\Z)", doc, re.M | re.S)
    return m.group(0) if m else ""


def check(doc: str, questions: str) -> tuple[list[str], list[str]]:
    """（不通过的，只提示的）。questions：问题记录的全文，出处引用的编号要在其中。"""
    wrong, hints = [], []
    stories = _stories(doc)
    rows = [m[1] for line in doc.splitlines() if (m := ROW.match(line))]
    wrong += [f"{x} 编号重复" for x in sorted({x for x in rows if rows.count(x) > 1} | {k for k, s in stories.items() if s["times"] > 1})]
    known = {*stories, *rows, *_numbers("\n".join(x for x in questions.splitlines() if x.startswith("#") or re.match(r"[|\-*] ?\**Q-", x)))}
    for k, s in stories.items():
        ids = [i for i, _ in s["criteria"]]
        wrong += [f"{k}-{x} 编号重复" for x in sorted({x for x in ids if ids.count(x) > 1})]
        if not ids:
            wrong.append(f"{k} 没有验收标准")
        known |= {f"{k}-{x}" for x in ids}
        said = re.search(r"^- 出处：.*\S", "\n".join(s["text"]), re.M)
        for i, line in s["criteria"]:
            if not said and not SOURCE.search(line):
                wrong.append(f"{k}-{i} 没有出处")
            if len(line) > LONG:
                hints.append(f"{k}-{i} 有 {len(line)} 字，看能否拆成几条")
            if m := TECHNICAL.search(line):
                hints.append(f"{k}-{i} 出现实现用语“{m[0]}”")
    plan = _numbers(_part(doc, "发布计划"))
    planned = {x[:7] for x in plan if x.startswith("US-")}
    wrong += [f"{k} 没有排期，也没有写暂不做的理由" for k in sorted(stories.keys() - planned)]
    closed = set(re.findall(r"OQ-\d+", next((p for p in _part(doc, "未决问题").split("\n\n") if "已关闭" in p), "")))
    wrong += [f"引用的 {x} 不存在" for x in sorted(_numbers(doc) - known - closed)]
    return wrong, hints
