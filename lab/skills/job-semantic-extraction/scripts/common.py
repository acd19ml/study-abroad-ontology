"""Shared helpers for the job-semantic-extraction scripts.

Document format rules live in references/doc-template.md; keep this module in sync with it.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import yaml

SKILL_DIR = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_DIR / "references"

CONCLUSION_HEADER = ["编号", "项", "内容", "依据", "取法", "置信度", "证据"]
COVERAGE_HEADER = ["编号", "元模型字段", "本文位置", "状态"]

BASIS_VALUES = {"注释", "代码", "登记", "配置", "表结构", "提交历史", "运行汇总"}
METHOD_VALUES = {"抄", "转", "推", "归", "生", "约定"}
CONFIDENCE_VALUES = {"确定", "推断", "约定", "待采集", "冲突"}
COVERAGE_STATUS = {"有", "未发现", "待采集", "不适用"}

JOB_HEADINGS = [
    "## 1 概要",
    "## 2 调度与触发",
    "## 3 执行逻辑",
    "## 4 数据处理",
    "## 5 任务数据与状态迁移",
    "## 6 业务规则与配置",
    "## 7 外部交互与依赖",
    "## 8 异常与运维",
    "## 9 生命周期",
    "## 10 业务归属",
    "## 11 其他",
    "## 12 待人补充",
    "## 13 审阅要点",
    "## 附：元模型覆盖对照",
]
SHARED_HEADINGS = ["## 1 概要", "## 2 内容", "## 3 被哪些任务引用", "## 4 审阅要点"]
SHARED_TYPES = ["framework", "dispatcher", "base", "table"]  # processing order

INLINE_MARKER = re.compile(
    r"〔编号\s*([^｜〕]+?)\s*｜依据\s*([^｜〕]+?)\s*｜取法\s*([^｜〕]+?)\s*｜置信度\s*([^｜〕]+?)\s*｜证据\s*([^〕]+?)\s*〕"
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
    return [c.strip() for c in s.split("|")]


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
        cells = (cells + [""] * 7)[:7]
        out.append(dict(zip(["id", "item", "content", "basis", "method", "confidence", "evidence"], cells), line=lineno, form="table"))
    for lineno, line in enumerate(body.splitlines(), 1):
        for m in INLINE_MARKER.finditer(line):
            out.append({"id": m.group(1), "item": "", "content": line[: m.start()].strip(), "basis": m.group(2),
                        "method": m.group(3), "confidence": m.group(4), "evidence": m.group(5), "line": lineno, "form": "inline"})
    return out


def parse_coverage(body: str) -> list[dict]:
    return [dict(zip(["id", "field", "where", "status"], (c + [""] * 4)[:4]), line=n) for n, c in _tables(body, COVERAGE_HEADER)]


def evidence_refs(evidence: str) -> list[tuple[str, str, str | None]]:
    """'src:path#symbol；src2:PKG.PROC' -> [(src, path, symbol), ...]"""
    refs = []
    for part in re.split(r"[；;]", evidence or ""):
        part = part.strip().strip("`")
        if ":" not in part:
            continue
        src, rest = part.split(":", 1)
        if "#" in rest:
            path, symbol = rest.split("#", 1)  # the symbol itself may contain '#' (Class#method)
        else:
            path, symbol = rest, None
        refs.append((src.strip(), path.strip(), (symbol or "").strip() or None))
    return refs


def match_dependency(ref: tuple[str, str, str | None], depends_on: list[dict]) -> dict | None:
    src, path, symbol = ref
    for d in depends_on or []:
        if d.get("source") == src and str(d.get("path")) == path and (symbol is None or d.get("symbol") in (None, symbol)):
            return d
    return None


def unit_doc_path(out: str | Path, unit_id: str, unit_type: str) -> Path:
    safe = re.sub(r"[/#:\\]", "_", unit_id)
    if unit_type == "job":
        return Path(out) / "jobs" / f"{safe}.md"
    return Path(out) / "shared" / f"{unit_type}-{safe}.md"


def all_docs(out: str | Path) -> list[Path]:
    out = Path(out)
    return sorted(list((out / "jobs").glob("*.md")) + list((out / "shared").glob("*.md")))


# ---------- reference files ----------

def baseline_fields(path: Path | None = None) -> list[str]:
    text = (path or REFERENCES / "coverage-baseline.md").read_text(encoding="utf-8")
    fields = []
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            first = split_row(line)[0]
            m = re.fullmatch(r"`([A-Za-z][\w.-]*)`", first)
            if m:
                fields.append(m.group(1))
    return fields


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


# ---------- hashing and git ----------

def is_git(repo: str | Path) -> bool:
    return (Path(repo) / ".git").exists()


def read_source(repo: str | Path, path: str, commit: str | None = None) -> str | None:
    if commit and is_git(repo):
        r = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    p = Path(repo) / path
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else None


def content_hash(text: str, lines: str | None = None) -> str:
    rows = text.splitlines()
    if lines:
        a, b = (int(x) for x in str(lines).split("-"))
        rows = rows[a - 1: b]
    norm = "\n".join(r.rstrip() for r in rows)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def git_changed(repo: str | Path, old: str, new: str) -> set[str] | None:
    r = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", old, new], capture_output=True, text=True)
    return set(r.stdout.split()) if r.returncode == 0 else None


def parse_repo_args(items: list[str] | None) -> dict[str, tuple[str, str | None]]:
    """['name=/path@commit', 'name2=/path'] -> {name: (path, commit or None)}"""
    out = {}
    for it in items or []:
        name, rest = it.split("=", 1)
        if "@" in rest:
            path, commit = rest.rsplit("@", 1)
        else:
            path, commit = rest, None
        out[name] = (path, commit)
    return out
