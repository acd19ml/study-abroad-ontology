"""Handoff contract between job-inventory and job-semantic-extraction, plus source helpers.

The two skills run independently and share only the published handoff file. This module is copied
verbatim into both skills so that each can be installed alone; lab/skills/tests checks the copies
are identical. Fields are described in references/handoff.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import yaml

CONTRACT_VERSION = 2
PURPOSES = ["业务", "待判断", "技术支撑", "框架维护", "迁移"]  # processing order
SHARED_TYPES = ["framework", "dispatcher", "base", "table"]  # processing order
EVIDENCE_KINDS = {"代码", "注释", "登记", "配置", "表结构", "提交历史", "过程源码", "平台导出"}
TRIGGER_UNKNOWN = "触发方式未知"  # handed over, but never counted as a scheduled task
STATUSES = {"范围内已闭合", "尚未闭合"}  # a failed inventory is never published
FEEDBACK_KINDS = ["漏检", "缺口得到解答", "粒度调整", "入口或归类有误"]
SKIP_DIRS = {".git", ".svn", "target", "build", "node_modules"}


def digest(data) -> str:
    return hashlib.sha1(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:12]


def handoff_fingerprint(handoff: dict) -> str:
    return digest({k: v for k, v in handoff.items() if k not in ("fingerprint", "published_at")})


def load_handoff(path: str | Path) -> dict:
    h = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if h.get("contract_version") != CONTRACT_VERSION:
        raise SystemExit(f"交接契约版本是 {h.get('contract_version')}，本 skill 支持 {CONTRACT_VERSION}")
    if h.get("status") not in STATUSES:
        raise SystemExit(f"交接文件的发现状态不可用：{h.get('status')}")
    if h.get("fingerprint") != handoff_fingerprint(h):
        raise SystemExit("交接文件内容与指纹不一致，可能被改动过")
    return h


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
