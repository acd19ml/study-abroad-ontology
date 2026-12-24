"""Shared helpers for the job-semantic-extraction scripts.

Document format rules live in references/doc-template.md; keep this module in sync with it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

from contract import (EVIDENCE_KINDS, PURPOSES, SHARED_TYPES, content_hash, git_changed,  # noqa: F401
                      parse_repo_args, read_source)

SKILL_DIR = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_DIR / "references"

CONCLUSION_HEADER = ["编号", "项", "内容", "取法", "置信度", "证据"]
EVIDENCE_HEADER = ["证据编号", "支持什么", "位置", "关键原文"]
METHOD_VALUES = {"抄", "转", "推", "归", "生", "约定"}
CONFIDENCE_VALUES = {"确定", "推断", "约定", "未发现", "待采集", "冲突"}  # 未发现: looked, not there; 待采集: source missing
UNPROVEN = {"未发现", "待采集"}
PARAM_HEADER = ["参数", "含义", "是否必填", "默认值", "允许范围", "不传或为空时", "谁覆盖谁", "证据"]
RELATION_HEADER = ["关系", "目标", "条件", "适用计划", "证据"]
RELATIONS = {"读", "写", "触发", "依赖", "调用"}
RULE_LABELS = ["适用条件", "判断", "满足时", "不满足时"]

JOB_HEADINGS = [
    "## 1 任务做什么",
    "## 2 什么时候执行",
    "## 3 每次处理哪些事项",
    "## 4 按什么顺序处理",
    "## 5 参数和配置怎样影响处理",
    "## 6 改变什么、影响谁",
    "## 7 没处理成功怎么办",
    "## 8 仍未核实的内容",
    "## 9 依据区",
]
SHARED_HEADINGS = ["## 1 概要", "## 2 内容", "## 3 被哪些任务引用", "## 4 仍未核实的内容", "## 5 依据区"]
INLINE_MARKER = re.compile(
    r"〔编号\s*([^｜〕]+?)\s*｜取法\s*([^｜〕]+?)\s*｜置信度\s*([^｜〕]+?)\s*｜证据\s*([^〕]+?)\s*〕"
)


# ---------- documents ----------

def read_doc(path: str | Path) -> tuple[dict, str]:
    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    fm = yaml.safe_load(text[4:end]) or {}
    return fm, text[end + 5:]


def write_doc(path: str | Path, fm: dict, body: str) -> None:
    head = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False).rstrip("\n")
    tmp = Path(str(path) + ".writing")
    tmp.write_text(f"---\n{head}\n---\n{body}", encoding="utf-8")
    os.replace(tmp, path)


def split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def _tables(body: str, header: list[str]):
    lines = body.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and split_row(lines[i]) == header:
            i += 2  # header + separator
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                yield i + 1, split_row(lines[i])
                i += 1
        else:
            i += 1


def parse_conclusions(body: str) -> list[dict]:
    out = []
    for lineno, cells in _tables(body, CONCLUSION_HEADER):
        cells = (cells + [""] * 6)[:6]
        out.append(dict(zip(["id", "item", "content", "method", "confidence", "evidence"], cells), line=lineno, form="table"))
    for lineno, line in enumerate(body.splitlines(), 1):
        for m in INLINE_MARKER.finditer(line):
            out.append({"id": m.group(1), "item": "", "content": line[: m.start()].strip(),
                        "method": m.group(2), "confidence": m.group(3), "evidence": m.group(4), "line": lineno, "form": "inline"})
    return out


def evidence_ids(cell: str) -> list[str]:
    """'E-01；E-02' -> ['E-01', 'E-02']; other text (missing source, search scope) is ignored."""
    return re.findall(r"(?<![\w-])E-[A-Za-z0-9]+(?![\w-])", cell or "")


def parse_evidence_table(body: str) -> dict[str, dict]:
    out = {}
    for _, cells in _tables(body, EVIDENCE_HEADER):
        cells = (cells + [""] * 4)[:4]
        out[cells[0]] = dict(zip(["id", "supports", "at", "quote"], cells))
    return out


def table_rows(body: str, header: list[str]) -> list[tuple[int, dict]]:
    return [(n, dict(zip(header, (cells + [""] * len(header))[:len(header)]))) for n, cells in _tables(body, header)]


def rule_blocks(body: str) -> list[tuple[int, str, str]]:
    """[(line, name, text)] for every '#### 规则：…' block, up to the next heading."""
    out, lines = [], body.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("#### 规则："):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("#")), len(lines))
            out.append((i + 1, line[len("#### 规则："):].strip(), "\n".join(lines[i + 1:end])))
    return out


def unit_doc_path(out: str | Path, unit_id: str, unit_type: str) -> Path:
    safe = re.sub(r"[/#:\\]", "_", unit_id)
    if unit_type == "job":
        return Path(out) / "jobs" / f"{safe}.md"
    return Path(out) / "shared" / f"{unit_type}-{safe}.md"


def all_docs(out: str | Path) -> list[Path]:
    out = Path(out)
    return sorted(list((out / "jobs").glob("*.md")) + list((out / "shared").glob("*.md")))


# ---------- reference files ----------

def tier1_codes(path: Path | None = None) -> list[str]:
    text = (path or REFERENCES / "extension-dims.md").read_text(encoding="utf-8")
    codes, current_all, current_some = [], False, set()
    for line in text.splitlines():
        if line.startswith("## "):
            current_all = "（第一档）" in line
            current_some = set(re.findall(r"([A-Z]\d+) 第一档", line))
            continue
        if line.lstrip().startswith("|"):
            first = split_row(line)[0]
            if re.fullmatch(r"[A-Z]\d+", first) and (current_all or first in current_some):
                codes.append(first)
    return codes
