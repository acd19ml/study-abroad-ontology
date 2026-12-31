"""Shared helpers for the metagraph-job-extract scripts.

Format rules live in references/doc-template.md and evidence-template.md; keep this module in sync with them.
The task document itself is checked by standard.py.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

from contract import (EVIDENCE_KINDS, PURPOSES, SHARED_TYPES, content_hash, digest, git_changed,  # noqa: F401
                      parse_repo_args, read_source, split_row)

SKILL_VERSION = "2.1"  # written into evidence files by progress.py done, together with the standard version; agents do not write either
SKILL_DIR = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_DIR / "references"

REGISTRY = "登记资料"  # lists handed over from the asset catalogue; the only proof for codes the code base does not hold
EVIDENCE_KINDS = EVIDENCE_KINDS - {"平台导出"} | {REGISTRY}  # V2 admits the list, the repositories, procedure sources and registries
CHECK_HEADER = ["编号", "项", "内容", "取法", "核实状态", "证据"]  # technical checks and shared units
FACT_HEADER = ["编号", "位置", "内容", "取法", "核实状态", "证据"]  # facts of a task; 位置 points into the task document
EVIDENCE_HEADER = ["证据编号", "支持什么", "位置", "关键原文"]
GAP_HEADER = ["编号", "位置", "原因", "待核项"]  # 待核项 repeats an entry of appendix B of the task document
LEDGER_HEADER = ["证据", "类型", "代码原文", "业务含义", "含义来源", "去向"]  # 代码登记表: every call, condition, loop, handler, formula and comment read
KEPT_HEADER = ["警告", "保留理由"]  # a warning that stays has a reason; the text is copied as printed
METHOD_VALUES = {"抄", "转", "推", "归", "生", "约定"}
STATES = {"已核实", "待核实", "存在冲突", "不适用", "未发现"}  # 未发现: looked, not there; 待核实: cannot tell yet
UNPROVEN = {"未发现", "待核实"}
# the only reasons for leaving something open; everything else is in the code and has to be read
REASONS = {"平台登记", "环境取值", "登记资料", "业务含义", "存在冲突"}
NO_SOURCE = "缺来源"  # written 缺来源：<仓或文件>

RECORD_HEADINGS = ["## 1 事实与依据", "## 2 未核实与冲突", "## 3 技术检查", "## 4 证据明细"]
SHARED_HEADINGS = ["## 1 概要", "## 2 内容", "## 3 被哪些任务引用", "## 4 仍未核实的内容", "## 5 依据区"]
INLINE_MARKER = re.compile(
    r"〔编号\s*([^｜〕]+?)\s*｜取法\s*([^｜〕]+?)\s*｜核实状态\s*([^｜〕]+?)\s*｜证据\s*([^〕]+?)\s*〕"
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


CHECKED = "validation"  # front matter written by progress.py done, never by hand


def seal(fm: dict, body: str, doc: Path | None) -> str:
    """What was validated, so that a file that never passed or was edited afterwards can be told apart."""
    return digest([{k: v for k, v in fm.items() if k != CHECKED}, body, doc.read_text(encoding="utf-8") if doc else ""])


def unchecked(fm: dict, body: str, doc: Path | None) -> str:
    """Why a finished file cannot be relied on, or an empty string."""
    said = fm.get(CHECKED)
    if not isinstance(said, dict):
        return "未经校验"
    return "" if said.get("digest") == seal(fm, body, doc) else "校验后改过"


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
    for header, second in ((FACT_HEADER, "at"), (CHECK_HEADER, "item")):
        for lineno, cells in _tables(body, header):
            cells = (cells + [""] * 6)[:6]
            out.append({"at": "", "item": "", **dict(zip(["id", second, "content", "method", "state", "evidence"], cells)),
                        "line": lineno, "form": "fact" if second == "at" else "check"})
    for lineno, line in enumerate(body.splitlines(), 1):
        for m in INLINE_MARKER.finditer(line):
            out.append({"id": m.group(1), "at": "", "item": "", "content": line[: m.start()].strip(),
                        "method": m.group(2), "state": m.group(3), "evidence": m.group(4), "line": lineno, "form": "inline"})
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


def section(body: str, heading: str) -> str:
    _, _, rest = ("\n" + body).partition(f"\n{heading}\n")
    return re.split(r"^## ", rest, maxsplit=1, flags=re.M)[0]


def split_list(cell: str) -> list[str]:
    return [x.strip() for x in cell.split("；") if x.strip()]


def is_task_doc(path: str | Path) -> bool:
    """The carrier of a task, from which its Markdown document is rendered."""
    return Path(path).parent.name == "carriers"


def record_path(doc: str | Path) -> Path:
    """Where a unit's evidence lives: a task keeps it in evidence/, a shared unit in the document itself."""
    doc = Path(doc)
    return doc.parent.parent / "evidence" / f"{doc.stem}.md" if is_task_doc(doc) else doc


def all_records(out: str | Path) -> list[Path]:
    out = Path(out)
    return sorted(list((out / "evidence").glob("*.md")) + list((out / "shared").glob("*.md")))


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
