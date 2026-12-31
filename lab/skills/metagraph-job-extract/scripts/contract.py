"""Handoff contract between metagraph-job-inventory and metagraph-job-extract, output layout, and source helpers.

The two skills run independently and share only Job.md, the published task list. This module is copied
verbatim into both skills so that each can be installed alone; lab/skills/tests checks the copies
are identical. The format is described in references/handoff.md.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

PURPOSES = ["业务", "待判断", "技术支撑", "框架维护", "迁移"]  # processing order
SHARED_TYPES = ["framework", "dispatcher", "base", "table"]  # processing order
EVIDENCE_KINDS = {"代码", "注释", "登记", "配置", "表结构", "提交历史", "过程源码", "平台导出"}
TRIGGER_UNKNOWN = "触发方式未知"  # handed over, but never counted as a scheduled task
TRIGGER_REF = "被其他流程引用触发"  # no period of its own; the metamodel still calls it a Job (category REF)
TIMINGS = ["时间触发关系已核实", "可调度实现已核实，时间未知", TRIGGER_UNKNOWN, TRIGGER_REF]
TRIGGER_LABELS = dict(zip(TIMINGS, ("按时间（已核实）", "时间未知", "未知", "被引用（REF）")))  # how Job.md words it
CHOICES = ["纳入", "排除", "待定"]
FEEDBACK_KINDS = ["漏检", "缺口得到解答", "粒度调整", "入口或归类有误"]
BUILD = {"pom.xml", "build.gradle", "build.gradle.kts"}
SKIP_DIRS = {".git", ".svn", "target", "build", "node_modules"}


def digest(data) -> str:
    return hashlib.sha1(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:12]


# ---------- Job.md ----------

TITLE = "# 清单 · Job（定时任务）"
HEAD_KEYS = ["类型", "范围", "检查项", "发现对账", "对象统计"]
SOURCE_COLS = ["检查项 ID", "来源别名与基线", "检查结果", "缺口或说明"]
OBJECT_COLS = ["对象 ID", "类型", "名称", "所属范围", "来源标识", "证据位置", "选择", "备注"]
QUESTION_COLS = ["问题 ID", "关联对象或检查项", "需要确认的事实", "处理结果"]
CODE_FILE = re.compile(r"\.(java|kt|groovy|scala|cj|py|sh|sql|prc|pck|pkb|pks)$", re.I)
SECTIONS = ["## 一、发现情况", "## 二、对象清单", "## 三、待澄清项"]


def md_row(cells) -> str:
    return "| " + " | ".join(re.sub(r"\s+", " ", str(c)).strip().replace("|", "\\|") or "—" for c in cells) + " |"


def md_table(header: list[str], rows: list) -> list[str]:
    return [md_row(header), "|" + "---|" * len(header), *(md_row(r) for r in rows)]


def split_row(line: str) -> list[str]:
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def part(v) -> str:
    """A value inside a cell that is itself a list separated by '；'."""
    return re.sub(r"\s+", " ", str(v)).strip().replace("；", "，")


def key_parts(key: str) -> tuple[str, str, str, str]:
    """应用:主标识[:分派参数][:部署单元] -> those four, empty where the key has none"""
    app, name, *scope = key.split(":")
    return app, name, next((s for s in scope if "=" in s), ""), next((s for s in scope if "=" not in s), "")


def source_key(app: str, name: str, *scope: str) -> str:
    """应用:主标识[:作用域]"""
    return ":".join([str(app), str(name), *(s for s in scope if s)])


def parse_job_md(text: str) -> tuple[dict, list[str]]:
    """Job.md -> ({sources, objects, questions, head}, notes). Unusable structure raises SystemExit.

    People may edit the file. A total that no longer adds up is therefore only a note; a table that
    cannot be read reliably, or an object to be mined without a code location, stops the reader.
    """
    lines = text.lstrip("\ufeff").splitlines()
    errors, notes = [], []

    def table(header: list[str]) -> list[dict]:
        at = [i for i, l in enumerate(lines) if l.lstrip().startswith("|") and split_row(l) == header]
        if len(at) != 1:
            errors.append(f"表头“{' | '.join(header)}”应出现一次，实际 {len(at)} 次")
            return []
        rows = []
        for n in range(at[0] + 2, len(lines)):
            if not lines[n].lstrip().startswith("|"):
                break
            cells = split_row(lines[n])
            if len(cells) != len(header):
                errors.append(f"第 {n + 1} 行有 {len(cells)} 列，应为 {len(header)} 列；单元格中的竖线须写成 \\|")
            elif any(c != "—" for c in cells):
                rows.append(dict(zip(header, cells), line=n + 1))
        return rows

    if not lines or lines[0].strip() != TITLE:
        errors.append(f"第一行应为“{TITLE}”")
    head = {r["项"]: r["值"] for r in table(["项", "值"])}
    if list(head) != HEAD_KEYS:
        errors.append(f"文件头应依次为 {HEAD_KEYS}")
    if [l.strip() for l in lines if l.startswith("## ")] != SECTIONS:
        errors.append(f"章节应依次为 {SECTIONS}")
    sources = []
    for r in table(SOURCE_COLS):
        alias = r["来源别名与基线"]
        base = re.search(r"（基线 ([^）]+)）", alias)
        sources.append({"check": r["检查项 ID"], "id": re.split(r"[\s（]", alias)[0], "snapshot": base and base[1],
                        "result": r["检查结果"], "note": r["缺口或说明"]})
    by_check = {s["check"]: s for s in sources}
    if len(by_check) != len(sources):
        errors.append("检查项 ID 重复")
    objects = []
    for r in table(OBJECT_COLS):
        i, where = r["对象 ID"], f"第 {r['line']} 行 {r['对象 ID']}"
        if not re.fullmatch(r"JOB-\d{4,}", i) or r["类型"] != "Job":
            errors.append(f"{where}：对象 ID 应为 JOB-四位流水，类型应为 Job")
        if r["选择"] not in CHOICES:
            errors.append(f"{where}：选择只能是 {'、'.join(CHOICES)}")
        evidence = []
        for x in (r["证据位置"].split("；") if r["证据位置"] != "—" else []):
            m = re.fullmatch(r"(\S+?)@(.+)", x.strip())
            if not m or m[1] not in by_check:
                errors.append(f"{where}：证据位置“{x}”应为 检查项@位置，且检查项已登记")
                continue
            path, _, anchor = m[2].partition("#")
            evidence.append({"source": by_check[m[1]]["id"], "path": path, "anchor": anchor})
        note = dict(x.split("=", 1) for x in r["备注"].split("；") if "=" in x)
        # the schedule configuration comes first when there is one; the entry is the first code file
        first = next((e for e in evidence if CODE_FILE.search(e["path"])), evidence[0] if evidence else {})
        if r["选择"] == "纳入" and not (first.get("anchor") and any(s["id"] == first.get("source") and s["snapshot"] for s in sources)):
            errors.append(f"{where}：选择为纳入，证据位置中须有入口（检查项@代码文件#入口），且该检查项有基线")
        objects.append({"id": i, "name": r["名称"], "scope": r["所属范围"], "app": r["来源标识"].partition(":")[0], "key": r["来源标识"],
                        "evidence": evidence, "repo": first.get("source"), "entry_path": first.get("path"), "entry": first.get("anchor"),
                        "choice": r["选择"], "note": note, "purpose": note.get("用途") if note.get("用途") in PURPOSES else "待判断",
                        "timing": next((t for t, label in TRIGGER_LABELS.items() if label == note.get("触发方式")), TRIGGER_UNKNOWN),
                        "shared": [tuple(x.split("/", 1)) for x in note.get("共用", "").split("，") if x.split("/", 1)[0] in SHARED_TYPES and "/" in x]})
    for f in ("id", "key"):
        seen = [o[f] for o in objects]
        dup = sorted({x for x in seen if seen.count(x) > 1})
        if dup:
            errors.append(f"{'对象 ID' if f == 'id' else '来源标识'}重复：{dup}")
    questions = table(QUESTION_COLS)
    if errors:
        raise SystemExit("Job.md 无法可靠解析：\n  " + "\n  ".join(errors))

    n = {c: sum(o["choice"] == c for o in objects) for c in CHOICES}
    want = f"候选 {len(objects)} = 纳入 {n['纳入']} + 排除 {n['排除']} + 待定 {n['待定']}"
    if head["对象统计"] != want:
        notes.append(f"对象统计写的是“{head['对象统计']}”，按表格应为“{want}”")
    m = re.match(r"原始命中 (\d+) = 候选 (\d+) \+ 去重合并 (\d+) \+ 无效剔除 (\d+)", head["发现对账"])
    if not m or int(m[1]) != sum(map(int, m.groups()[1:])) or int(m[2]) != len(objects):
        notes.append(f"发现对账不成立：{head['发现对账']}")
    asked = " ".join(q["关联对象或检查项"] for q in questions)
    notes += [f"{o['id']} 为待定，但没有待澄清项" for o in objects if o["choice"] == "待定" and o["id"] not in asked]
    return {"head": head, "sources": sources, "objects": objects, "questions": questions}, notes


def table_records(text: str) -> list[dict]:
    """Rows of a CSV or tab-separated export: {row, lines: "a-b" in the file, cells}.

    row is the number a spreadsheet shows: the header is 1, empty rows count, a line break inside a cell does not.
    """
    text = text.lstrip("\ufeff")
    first = text.partition("\n")[0]
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=max(",\t;", key=first.count))
    head, out, start = None, [], 1
    for n, cells in enumerate(reader, 1):
        if head is None:
            head = [" ".join(c.split()) for c in cells]
        elif any(c.strip() for c in cells):
            out.append({"row": n, "lines": f"{start}-{reader.line_num}", "cells": dict(zip(head, [c.strip() for c in cells] + [""] * len(head)))})
        start = reader.line_num + 1
    return out


# ---------- output layout ----------

INVENTORY, EXTRACT = "job-inventory", "job-extract"  # <产物根目录>/<范围>/<one of these>; _state/human/ was left by extract 1.4 to 1.6
SCOPE = re.compile(r"[^\W_][\w.-]*")
_OLD = r"S2A-TASK-[^/]+\.md"  # documents of extract 1.x, until they are converted
LAYOUT = {
    INVENTORY: r"Job\.md|inventory\.md|_state/(?:(?:scan|deps|lookup|inventory|closure|project-rules)\.yaml|(?:files|hits)\.jsonl|tmp/.+)",
    EXTRACT: rf"index\.md|relations\.csv|entities\.csv|human-questions\.csv|feedback\.yaml|carriers/[^/]+\.json|evidence/[^/]+\.md|jobs/{_OLD}|shared/[^/]+\.md|runs/[^/]+\.md"
             rf"|_state/(?:(?:Job\.md|progress\.yaml|dependency-index\.yaml)|human/[^/]+\.txt|history/.+|tmp/.+"
             r"|work/[^/]+/(?:carriers/[^/]+\.json|(?:Job|evidence|shared)/[^/]+\.md|tmp/.+))",
}


def check_out(out: str | Path, kind: str, repos: dict) -> Path:
    """The directory a run writes to: <产物根目录>/<范围>/<kind>, never inside a source tree."""
    p = Path(out).resolve()
    if p.name != kind or not SCOPE.fullmatch(p.parent.name):
        raise SystemExit(f"产出目录须为 <产物根目录>/<范围>/{kind}，实际为 {p}")
    for name, (loc, _) in repos.items():
        if p.is_relative_to(Path(loc).resolve()):
            raise SystemExit(f"产出目录在代码仓 {name} 内，会弄脏代码；换到代码仓之外")
    return p


def check_scope(out: Path, old: set[str], new: set[str], allow: bool) -> None:
    """One scope directory belongs to one group of sources. Adding a source is fine; losing one means another group."""
    if (lost := sorted(old - new)) and not allow:
        raise SystemExit(f"范围“{out.parent.name}”已用于来源 {'、'.join(sorted(old))}，这次没有 {'、'.join(lost)}。"
                         "盘点另一组仓时换一个范围名；确实是同一范围去掉了来源，加 --allow-source-change")


def stray_files(out: str | Path, kind: str) -> list[str]:
    """Files that the layout has no place for, including loose files next to the skill directories."""
    out = Path(out)
    files = [p for p in out.rglob("*") if (p.is_file() or p.is_symlink()) and p.name != ".DS_Store"]
    found = [r for p in files if not re.fullmatch(LAYOUT[kind], r := p.relative_to(out).as_posix())]
    return sorted(found) + sorted(f"../{p.name}" for p in out.parent.iterdir() if p.is_file() and p.name != ".DS_Store")


def refuse_stray(out: str | Path, kind: str) -> None:
    if stray := stray_files(out, kind):
        raise SystemExit("产出目录中有约定以外的文件：\n  " + "\n  ".join(stray)
                         + "\n自己写的过程脚本和中间结果，删掉或移到 _state/tmp/；不是自己写的，先问用户")


def clear_tmp(out: str | Path) -> None:
    """_state/tmp/ holds throwaway files only and is emptied when a run finishes."""
    tmp = Path(out) / "_state" / "tmp"
    if tmp.is_dir() and not tmp.is_symlink():
        shutil.rmtree(tmp)


def write_yaml(path: str | Path, data) -> None:
    """Replace atomically so that a concurrent reader never sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.writing")
    tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    os.replace(tmp, path)


# ---------- hashing and git ----------

def is_git(repo: str | Path) -> bool:
    return (Path(repo) / ".git").exists()


def decode(data: bytes) -> str:
    """UTF-8 first; older Chinese code bases are often GBK."""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def tree_files(root: str | Path) -> list[Path]:
    """All regular files of a non-Git source tree, except VCS and build output directories."""
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        out += [Path(d) / n for n in sorted(names)]
    return out


def snapshot(repo: str | Path) -> str:
    """Commit id for a clean Git worktree, otherwise a hash of the tree's contents."""
    if is_git(repo):
        def git(*args):
            return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()
        if git("status", "--porcelain", "--untracked-files=no"):
            raise ValueError(f"{repo} 有未提交的改动，请用干净的工作区（例如 git worktree）")
        return git("rev-parse", "HEAD")
    h = hashlib.sha1()
    for p in tree_files(repo):
        if p.is_symlink():
            continue
        h.update(p.relative_to(repo).as_posix().encode() + b"\0" + hashlib.sha1(p.read_bytes()).digest())
    return "content-" + h.hexdigest()[:12]


def read_source(repo: str | Path, path: str, commit: str | None = None) -> str | None:
    if commit and is_git(repo):
        r = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True)
        return decode(r.stdout) if r.returncode == 0 else None
    p = Path(repo) / path
    return decode(p.read_bytes()) if p.is_file() else None


def content_hash(text: str, lines: str | None = None) -> str:
    rows = text.splitlines()
    if lines:
        a, b = (int(x) for x in str(lines).split("-"))
        rows = rows[a - 1: b]
    norm = "\n".join(r.rstrip() for r in rows)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def git_changed(repo: str | Path, old: str, new: str) -> set[str] | None:
    r = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", "--no-renames", "-z", old, new], capture_output=True)
    return {x.decode("utf-8", "replace") for x in r.stdout.split(b"\0") if x} if r.returncode == 0 else None


def find_repos(root: str | Path) -> dict[str, Path]:
    """The source trees below a workspace: Git repositories, build trees outside Git, database snapshots.

    A workspace that is itself a repository counts only when it holds no other one.
    """
    root, found = Path(root).resolve(), []
    top = is_git(root)
    for d, dirs, names in os.walk(root):
        here = Path(d)
        if here != root and (is_git(here) or not top and (BUILD & set(names) or "manifest.yaml" in names and "source" in dirs)):
            found.append(here)
            dirs[:] = []
        else:
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not x.startswith("."))
    if not found and (top or BUILD & {x.name for x in root.iterdir()}):
        found = [root]
    out: dict[str, Path] = {}
    for p in found:
        clean = lambda s: re.sub(r"[^\w.-]+", "-", s)
        name = clean(p.name) if clean(p.name) not in out else clean(f"{p.parent.name}-{p.name}")
        while name in out:
            name += "-2"
        out[name] = p
    return out


def parse_repo_args(items: list[str] | None) -> dict[str, tuple[str, str | None]]:
    """['name=/path@commit', 'name2=/path', '/workspace'] -> {name: (path, commit or None)}; a bare directory stands for every source tree in it."""
    out = {}
    for it in items or []:
        if "=" not in it:
            if not Path(it).is_dir():
                raise SystemExit(f"--repos 写成 仓库编号=路径，或一个存放代码仓的目录：{it}")
            out |= {name: (str(p), None) for name, p in find_repos(it).items()}
            continue
        name, rest = it.split("=", 1)
        if "@" in rest:
            path, commit = rest.rsplit("@", 1)
        else:
            path, commit = rest, None
        out[name] = (path, commit)
    return out
