#!/usr/bin/env python3
"""Discovery scan: full file inventory, dependencies, and rule hits. Read-only on the source trees.

Usage:
  python scan.py --out DIR --repos app=/path/to/app common=/path/to/common [--rules project-rules.yaml ...]

DIR is <产物根目录>/<范围>/job-inventory. Writes to DIR/_state/:
  scan.yaml    snapshots, rule files and their hashes, counts
  files.jsonl  every file with how it was checked (规则检索 / 排除 / 受阻)
  deps.yaml    every declared dependency; the 归类 and 依据 filled in by the agent survive a rescan
  hits.jsonl   every hit; blocked files appear as hits of rule BLOCKED so that they need a disposition too

A hit is a candidate, not a task. Rule format: see references/clock-rules.yaml.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

import yaml

from contract import INVENTORY, check_out, check_scope, decode, is_git, parse_repo_args, snapshot, tree_files

REFERENCES = Path(__file__).resolve().parent.parent / "references"
MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp", ".svg", ".woff", ".woff2", ".ttf", ".eot", ".otf", ".mp3", ".mp4", ".pdf"}
ARCHIVES = {".jar", ".war", ".ear", ".zip", ".gz", ".tar", ".7z", ".rar", ".class"}
BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts", "libs.versions.toml")


def rule_files(extra: list[str]) -> list[Path]:
    return [REFERENCES / "clock-rules.yaml", *map(Path, extra)]


def load_rules(paths: list[Path]) -> tuple[list[dict], list[re.Pattern]]:
    rules, deps, seen = [], [], set()
    for p in paths:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        for r in data.get("rules") or []:
            if r["id"] in seen:
                raise SystemExit(f"规则编号重复：{r['id']}（{p}）")
            seen.add(r["id"])
            rules.append({**r, "re": re.compile(r["pattern"])})
        clock = (data.get("dependencies") or {}).get("clock")
        if clock:
            deps.append(re.compile(clock))
    return rules, deps


def rules_digest(paths: list[Path]) -> dict[str, str]:
    return {p.name: hashlib.sha1(p.read_bytes()).hexdigest()[:12] for p in paths}


def list_files(repo: Path) -> list[tuple[str, str | None]]:
    """[(relative path, blocked reason or None)]"""
    if not is_git(repo):
        return [(p.relative_to(repo).as_posix(), "符号链接" if p.is_symlink() else None) for p in tree_files(repo)]
    raw = subprocess.run(["git", "-C", str(repo), "ls-files", "-s", "-z"], capture_output=True, check=True).stdout
    out = []
    for item in raw.split(b"\0"):
        if item:
            meta, name = item.split(b"\t", 1)
            mode = meta.split()[0]
            out.append((name.decode("utf-8", "replace"), {b"160000": "子模块，未包含内容", b"120000": "符号链接"}.get(mode)))
    return out


def dependencies(path: str, text: str) -> set[str]:
    name = path.rsplit("/", 1)[-1]
    if name == "pom.xml":
        root = ET.fromstring(text.encode("utf-8") if not text.lstrip().startswith("<?xml") else re.sub(r"<\?xml[^>]*\?>", "", text, count=1).strip())
        found = set()
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1] in ("dependency", "parent", "plugin"):
                kv = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in el}
                if kv.get("artifactId"):
                    found.add(f"{kv.get('groupId') or 'org.apache.maven.plugins'}:{kv['artifactId']}")
        return found
    found = set(re.findall(r"""["']([\w.-]+:[\w.-]+)(?::[^"']*)?["']""", text))
    return found | {f"{g}:{n}" for g, n in re.findall(r"""group\s*[:=]\s*["']([^"']+)["']\s*,\s*name\s*[:=]\s*["']([^"']+)["']""", text)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repos", nargs="+", required=True, help="<仓库编号>=<本地路径>")
    ap.add_argument("--rules", nargs="*", default=[], help="项目规则文件，可多个")
    ap.add_argument("--allow-source-change", action="store_true", help="同一范围去掉了某个来源时使用")
    a = ap.parse_args()
    repos = parse_repo_args(a.repos)
    out = check_out(a.out, INVENTORY, repos)
    if (out / "_state" / "lookup.yaml").exists():
        raise SystemExit(f"范围“{out.parent.name}”已用于按人工清单查找；全仓盘点另用一个范围名")
    last = out / "_state" / "scan.yaml"
    if last.exists():
        check_scope(out, set(yaml.safe_load(last.read_text(encoding="utf-8"))["snapshots"]), set(repos), a.allow_source_change)

    paths = rule_files(a.rules)
    rules, clock_deps = load_rules(paths)
    files, hits, deps, snaps = [], [], {}, {}
    seen: Counter = Counter()

    def hit(rule: str, name: str, src: str, path: str, line: int, text: str, reverse: bool) -> None:
        key = f"{rule}|{src}|{path}|{text}"
        seen[key] += 1  # identical lines in one file get distinct, line-number-independent ids
        hid = "H-" + hashlib.sha1(f"{key}|{seen[key]}".encode()).hexdigest()[:10]
        hits.append({"id": hid, "rule": rule, "name": name, "source": src, "path": path, "line": line, "text": text, "reverse": reverse})

    for src, (loc, _) in repos.items():
        repo = Path(loc)
        if not repo.is_dir():
            raise SystemExit(f"找不到代码仓 {src}：{loc}")
        try:
            snaps[src] = snapshot(repo)
        except ValueError as e:
            raise SystemExit(str(e))
        for path, blocked in list_files(repo):
            ext = Path(path).suffix.lower()
            row = {"source": src, "path": path, "check": "规则检索", "reason": ""}
            files.append(row)
            if not blocked and ext in MEDIA:
                row.update(check="排除", reason="图片、字体等媒体文件")
                continue
            if not blocked and ext in ARCHIVES:
                blocked = "压缩包或编译产物，未展开"
            text = None
            if not blocked:
                try:
                    data = (repo / path).read_bytes()
                    if b"\0" in data[:8192]:
                        blocked = "二进制文件"
                    else:
                        text = decode(data)
                except OSError as e:
                    blocked = f"无法读取：{e.strerror}"
            if blocked:
                row.update(check="受阻", reason=blocked)
                hit("BLOCKED", "未能检查的文件", src, path, 0, blocked, False)
                continue
            base = path.rsplit("/", 1)[-1]
            active = [r for r in rules if any(fnmatch(base, g) for g in r["files"])]
            row["rules"] = [r["id"] for r in active]
            for r in active:
                if r.get("match") == "path" and r["re"].search(base):
                    hit(r["id"], r["name"], src, path, 0, base, bool(r.get("reverse")))
            content_rules = [r for r in active if r.get("match") != "path"]
            for n, line in enumerate(text.splitlines(), 1):
                for r in content_rules:
                    if r["re"].search(line):
                        hit(r["id"], r["name"], src, path, n, line.strip()[:300], bool(r.get("reverse")))
            if base in BUILD_FILES or base.endswith(".gradle"):
                try:
                    for d in dependencies(path, text):
                        deps.setdefault(d, set()).add(f"{src}:{path}")
                except ET.ParseError as e:
                    row.update(check="受阻", reason=f"构建文件无法解析：{e}")
                    hit("BLOCKED", "未能检查的文件", src, path, 0, row["reason"], False)

    state = out / "_state"
    state.mkdir(parents=True, exist_ok=True)
    dep_file = state / "deps.yaml"
    old = {d["坐标"]: d for d in (yaml.safe_load(dep_file.read_text(encoding="utf-8")) or [])} if dep_file.exists() else {}
    rows = []
    for d in sorted(deps):
        known = any(p.search(d) for p in clock_deps)
        prev = old.get(d) or {}
        keep = prev.get("归类") not in (None, "待归类")
        rows.append({"坐标": d, "归类": prev["归类"] if keep else ("已知时钟" if known else "待归类"),
                     "依据": prev.get("依据", "") if keep else ("坐标匹配，是否在用须核实" if known else ""),
                     "声明位置": sorted(deps[d])})

    def dump(name: str, items: list[dict]) -> None:
        (state / name).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items), encoding="utf-8")

    dump("files.jsonl", files)
    dump("hits.jsonl", hits)
    dep_file.write_text(yaml.safe_dump(rows, allow_unicode=True, sort_keys=False), encoding="utf-8")
    by_rule = Counter(h["rule"] for h in hits)
    summary = {"snapshots": snaps, "rule_files": rules_digest(paths), "rule_paths": [str(p.resolve()) for p in paths[1:]],
               "files": dict(Counter(f"{f['source']}/{f['check']}" for f in files)),
               "hits": {r["id"]: by_rule.get(r["id"], 0) for r in rules} | {"BLOCKED": by_rule.get("BLOCKED", 0)},
               "dependencies": len(rows)}
    (state / "scan.yaml").write_text(yaml.safe_dump(summary, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(yaml.safe_dump(summary, allow_unicode=True, sort_keys=False))


if __name__ == "__main__":
    main()
