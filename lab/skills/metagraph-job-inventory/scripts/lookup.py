#!/usr/bin/env python3
"""Look up every row of a list kept by people (人工清单) in all the source trees of a workspace. Read-only on the sources.

Usage:
  python lookup.py --out DIR --repos <工作区> --csv FILE --entry-col 代码入口 [--url-col 任务URL] [--name-col 任务名称] [--unit-col 部署单元]
                   [--exclude 仓库编号 ...]

DIR is <产物根目录>/<范围>/job-inventory, a scope of its own. --repos also takes name=path. No other column of the list is read.
Writes to DIR/_state/:
  lookup.yaml     snapshots, and for each row how it was searched, the candidates and the clues; never edited by hand
  inventory.yaml  sources, the material and one record per row under lookup; what was judged before survives

A candidate is a place where the name occurs, not yet the task. The method: references/lookup-procedure.md.
"""
from __future__ import annotations

import argparse
import difflib
import re
import subprocess
from collections import Counter, defaultdict
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import yaml

from contract import INVENTORY, check_out, check_scope, decode, digest, is_git, parse_repo_args, snapshot, table_records, write_yaml
from scan import ARCHIVES, MEDIA, list_files

MODE = "按人工清单查找"
FOUND, NO_SOURCE, DISPATCHER, SEVERAL, NOWHERE, NO_ENTRY, UNREAD = RESULTS = (
    "找到", "找到调用处，缺过程源码", "只找到分发入口", "多处重名", "查不到", "没有可查的入口", "写法不认识")
WITH_TASK = (FOUND, NO_SOURCE)  # the others become pending objects
MATERIAL = "MAT-001"
STEPS = ("完整类名", "类名", "注册名", "过程名", "方法名", "放宽")
CODE = (".java", ".kt", ".groovy", ".scala")
CONFIG = ("pom.xml", "*.gradle", "*.gradle.kts", "*.properties", "*.yml", "*.yaml")
KEEP = 30  # places listed per row and step; the count is always complete
WORD = re.compile(r"[A-Za-z_$][\w$]*", re.A)
CLASS = re.compile(r"\b(?:class|interface|enum|object|record)\s+([A-Za-z_]\w*)", re.A)
PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M | re.A)
FULL = re.compile(r"((?:[a-z_]\w*\.)+)([A-Z]\w*)(?:[#.:]+(\w+))?\s*(?:\(.*\))?", re.A | re.S)
SHORT = re.compile(r"([A-Z]\w*)(?:[#.:]+(\w+))?\s*(?:\(.*\))?", re.A | re.S)
ROUTINE = re.compile(r"(?:create\s+(?:or\s+replace\s+)?)?(?:procedure|function)\s+([\w$.\"]+)|\W*call\s+([\w$.]+)", re.I | re.A)
SIGNATURE = re.compile(r"(?:(?:public|protected|private|static|final|synchronized)\s+)+[\w<>\[\],.? ]*?(\w+)\s*\(", re.A)
SUFFIX = re.compile(r"(?:Impl|Task|Job|Handler|Processor|Service)+$", re.I)


def one_entry(s: str) -> dict | None:
    """What one way of writing an entry names: {steps: {step: names}, package}. None when the form is not known."""
    s = re.sub(r"\.(?:java|class)$", "", s.strip(" \t\r\"'“”`;；"))
    if m := ROUTINE.match(s):
        return {"过程名": [(m[1] or m[2]).replace('"', "")]}
    if m := FULL.fullmatch(s):
        return {"完整类名": [m[1] + m[2]], "类名": [m[2]]}
    if (m := SHORT.fullmatch(s)) and "_" not in m[1] and re.search(r"[a-z]", m[1]):
        return {"类名": [m[1]]}
    if m := SIGNATURE.match(s):
        return {"方法名": [m[1]]}
    if "_" in s and (m := re.fullmatch(r"([\w$]+(?:\.[\w$]+)*)\s*(?:\(.*\))?", s, re.A | re.S)):
        return {"过程名": [m[1]]}
    if m := re.fullmatch(r"(?:(\w+)[.#])?(\w+)\s*\(.*\)", s, re.A | re.S):
        return {"注册名": [m[1]] if m[1] else [], "方法名": [m[2]]}
    if m := re.fullmatch(r"([a-z]\w*)[.#]([a-z]\w*)", s, re.A):
        return {"注册名": [m[1]], "方法名": [m[2]]}
    if re.fullmatch(r"[A-Za-z]\w+", s, re.A):
        return {"注册名": [s]}
    return None


def read_entry(cell: str) -> tuple[dict, list[str]]:
    """({step: names}, parts whose form is not known); a cell may hold several entries."""
    names, unread = defaultdict(list), []
    for x in re.split(r"[\n；、]|[,;，](?![^(]*\))", cell):
        if not re.search(r"[A-Za-z]", x):  # “无”“待补充” name nothing
            continue
        got = one_entry(x)
        if got is None:
            unread.append(x.strip())
        for k, v in (got or {}).items():
            names[k] += [n for n in v if n not in names[k]]
    return names, unread


def read_url(url: str) -> tuple[dict, dict]:
    """({step: names}, parameters). The last part of an address is a registered name or a class name."""
    u = urlsplit(url.strip())
    last = u.path.rstrip("/").rsplit("/", 1)[-1]
    params = dict(parse_qsl(u.query, keep_blank_values=True))
    if m := FULL.fullmatch(last):
        return {"完整类名": [m[1] + m[2]], "类名": [m[2]]}, params
    last = last.rsplit(".", 1)[-1]  # a type may be written before the name
    return ({"注册名": [last]} if re.fullmatch(r"[A-Za-z][\w-]+", last, re.A) else {}), params


def bare(s: str) -> str:
    return re.sub(r"[-_\s]", "", s).lower()


class Index:
    """One pass over every text file: declared classes, places of the wanted names, traces of the deployment units."""

    def __init__(self, repos: dict[str, str], wanted: set[str], units: set[str]):
        self.classes, self.places = defaultdict(list), defaultdict(list)  # name -> [(repo, path, line, package)]; lower-case name -> [(repo, path, line, text, word)]
        self.units, self.files = defaultdict(set), Counter()
        low = {w.lower() for w in wanted}
        for repo, loc in repos.items():
            for u in units:
                if bare(u) == bare(repo):
                    self.units[u].add(f"{repo}（仓名）")
            for path, blocked in list_files(Path(loc)):
                ext, base = Path(path).suffix.lower(), path.rsplit("/", 1)[-1]
                for u in units:
                    if bare(u) in {bare(x) for x in path.split("/")[:-1]}:
                        self.units[u].add(f"{repo}（目录）")
                if blocked or ext in MEDIA | ARCHIVES:
                    self.files["没有查"] += bool(blocked) or ext in ARCHIVES
                    continue
                try:
                    data = (Path(loc) / path).read_bytes()
                except OSError:
                    data = b"\0"
                if b"\0" in data[:8192]:
                    self.files["没有查"] += 1
                    continue
                self.files["查过"] += 1
                text = decode(data)
                if ext in CODE:
                    package = m[1] if (m := PACKAGE.search(text)) else ""
                    for m in CLASS.finditer(text):
                        self.classes[m[1]].append((repo, path, text.count("\n", 0, m.start()) + 1, package))
                if any(fnmatch(base, g) for g in CONFIG):
                    for u in units:
                        if re.search(rf"(?<![\w-]){re.escape(u)}(?![\w-])", text, re.I):
                            self.units[u].add(f"{repo}（配置）")
                if low & {w.lower() for w in set(WORD.findall(text))}:
                    for n, line in enumerate(text.splitlines(), 1):
                        for w in dict.fromkeys(WORD.findall(line)):
                            if w.lower() in low:
                                self.places[w.lower()].append((repo, path, n, line.strip()[:200], w))


def search(names: dict, ix: Index) -> list[dict]:
    """Candidates in the order of STEPS, from the most to the least certain; one per file and name."""
    out, seen = [], set()

    def add(step: str, name: str, repo: str, path: str, line: int, text: str) -> None:
        if (repo, path, name.lower()) not in seen:
            seen.add((repo, path, name.lower()))
            out.append({"step": step, "name": name, "repo": repo, "path": path, "line": line, "text": text})

    for full in names.get("完整类名", []):
        package, cls = full.rsplit(".", 1)
        for r, p, n, pk in ix.classes.get(cls, []):
            if pk == package:
                add("完整类名", cls, r, p, n, f"类 {full}")
    for cls in names.get("类名", []):
        for r, p, n, pk in ix.classes.get(cls, []):
            add("类名", cls, r, p, n, f"类 {pk}.{cls}")
        if not ix.classes.get(cls):
            for r, p, n, text, w in ix.places.get(cls.lower(), []):
                if w == cls:
                    add("类名", cls, r, p, n, text)
    for name in names.get("注册名", []):
        cls = name[0].upper() + name[1:]
        for r, p, n, pk in ix.classes.get(cls, []):
            add("注册名", name, r, p, n, f"类 {pk}.{cls}")
        for r, p, n, text, w in ix.places.get(name.lower(), []):
            if w == name:
                add("注册名", name, r, p, n, text)
    for name in names.get("过程名", []):
        last = name.split(".")[-1]
        found = ix.places.get(last.lower(), [])
        defined = re.compile(rf"\b(?:procedure|function)\s+(?:[\w$\"]+\.)?\"?{re.escape(last)}\b", re.I)
        for r, p, n, text, w in sorted(found, key=lambda x: not defined.search(x[3])):  # the source first
            add("过程名", last, r, p, n, ("过程源码：" if defined.search(text) else "") + text)
    for name in names.get("方法名", []):
        for r, p, n, text, w in ix.places.get(name.lower(), []):
            if w == name:
                add("方法名", name, r, p, n, text)
    if not out:
        for name in dict.fromkeys(x for k in ("类名", "注册名", "方法名") for x in names.get(k, [])):
            stem = SUFFIX.sub("", name).lower()
            for cls, found in ix.classes.items():
                if cls.lower() == name.lower() or len(stem) > 5 and SUFFIX.sub("", cls).lower() == stem:
                    for r, p, n, pk in found:
                        add("放宽", name, r, p, n, f"类 {pk}.{cls}")
            for r, p, n, text, w in ix.places.get(name.lower(), []):
                add("放宽", name, r, p, n, text)
    return out


def once_there(repos: dict[str, str], names: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """File names that the history of a repository deleted or renamed: ({class: places}, repositories where this says nothing)."""
    found, silent = defaultdict(list), []
    if not names:
        return found, silent
    for repo, loc in repos.items():
        if not is_git(loc):
            silent.append(f"{repo}（不是 Git 仓）")
            continue
        git = ["git", "-C", loc]
        if subprocess.run([*git, "rev-parse", "--is-shallow-repository"], capture_output=True, text=True).stdout.strip() == "true":
            silent.append(f"{repo}（只有部分历史）")
        try:
            r = subprocess.run([*git, "-c", "core.quotepath=off", "log", "--no-renames", "--diff-filter=D", "--name-only", "--format=@%h %cs", "--",
                                *(f":(glob)**/{n}{ext}" for n in sorted(names) for ext in CODE)], capture_output=True, text=True, errors="replace", timeout=120)
        except subprocess.TimeoutExpired:
            r = None
        if r is None or r.returncode:
            silent.append(f"{repo}（没查成）")
            continue
        at = ""
        for line in filter(None, r.stdout.splitlines()):
            if line.startswith("@"):
                at = line[1:]
            else:
                found[Path(line).stem].append(f"{repo}:{line}（{at} 删除或改名）")
    return found, silent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repos", nargs="+", required=True, help="存放代码仓的目录，或 <仓库编号>=<本地路径>")
    ap.add_argument("--csv", required=True, help="人工清单，逗号或制表符分隔")
    ap.add_argument("--entry-col", required=True)
    ap.add_argument("--url-col")
    ap.add_argument("--name-col")
    ap.add_argument("--unit-col")
    ap.add_argument("--exclude", nargs="*", default=[], help="不查的仓库编号，会写进结果")
    ap.add_argument("--allow-source-change", action="store_true", help="工作区去掉了某个仓时使用")
    a = ap.parse_args()
    given = parse_repo_args(a.repos)
    out = check_out(a.out, INVENTORY, given)
    state = out / "_state"
    if (state / "scan.yaml").exists():
        raise SystemExit(f"范围“{out.parent.name}”已用于全仓盘点；按人工清单查找另用一个范围名")
    if lost := sorted(set(a.exclude) - set(given)):
        raise SystemExit(f"没有这些仓：{'、'.join(lost)}；现有 {'、'.join(given)}")
    repos = {k: loc for k, (loc, _) in given.items() if k not in a.exclude}
    if not repos:
        raise SystemExit("没有找到代码仓")
    snaps, dirty = {}, []
    for k, loc in repos.items():
        try:
            snaps[k] = snapshot(loc)
        except (ValueError, subprocess.CalledProcessError) as e:
            dirty.append(f"{k}：{e if isinstance(e, ValueError) else '没有提交记录'}")
    if dirty:
        raise SystemExit("这些仓不能固定版本；处理后再查，或用 --exclude 排除：\n  " + "\n  ".join(dirty))
    last = state / "lookup.yaml"
    if last.exists():
        check_scope(out, set(yaml.safe_load(last.read_text(encoding="utf-8"))["snapshots"]), set(repos), a.allow_source_change)

    cols = {k: " ".join(v.split()) for k, v in (("entry", a.entry_col), ("url", a.url_col), ("name", a.name_col), ("unit", a.unit_col)) if v}
    records = table_records(decode(Path(a.csv).read_bytes()))
    if not records:
        raise SystemExit("清单中没有内容")
    for c in cols.values():
        if c not in records[0]["cells"]:
            raise SystemExit(f"没有列“{c}”，现有列：{list(records[0]['cells'])}")
    rows, seen = [], Counter()
    for x in records:
        cell = {k: x["cells"].get(cols[k], "") if k in cols else "" for k in ("entry", "url", "name", "unit")}
        cell |= {k: " ".join(cell[k].split()) for k in ("name", "unit")}
        key = digest(cell)
        seen[key] += 1  # the same line twice is still two rows
        by_entry, unread = read_entry(cell["entry"])
        by_url, params = read_url(cell["url"])
        rows.append({"id": f"ROW-{key}" + (f"-{seen[key]}" if seen[key] > 1 else ""), "row": x["row"], **cell, "params": params, "unread": unread, "by": (by_entry, by_url)})

    named = lambda by: {x for k in ("类名", "注册名") for n in by.get(k, []) for x in (n, n[0].upper() + n[1:])}  # names a class file may have
    names = {}  # row -> class names worth asking the history for
    wanted = {n.split(".")[-1] for r in rows for names in r["by"] for v in names.values() for n in v}
    ix = Index(repos, wanted, {r["unit"] for r in rows if r["unit"]})
    for r in rows:
        by_entry, by_url = r.pop("by")
        ours, theirs = search(by_entry, ix), search(by_url, ix)
        found = ours + [c for c in theirs if (c["repo"], c["path"]) not in {(o["repo"], o["path"]) for o in ours}]
        for c in found:
            c["from"] = "代码入口" if c in ours else "URL"
        r["looked_for"] = {k: v for k in STEPS[:-1] if (v := list(dict.fromkeys(by_entry.get(k, []) + by_url.get(k, []))))}
        r["count"] = dict(Counter(c["step"] for c in found))
        r["candidates"] = [c for n, c in enumerate(found) if sum(x["step"] == c["step"] for x in found[:n]) < KEEP]
        files = [{(c["repo"], c["path"]) for c in x} for x in (ours, theirs)]
        r["differ"] = bool(all(files) and not files[0] & files[1])
        names[r["id"]] = named(by_entry if any(by_entry.values()) else by_url)
        r["entry_missing"] = bool(any(by_entry.values()) and not ours)
        r["unit_seen"] = sorted(ix.units.get(r["unit"], []))
        r["result"] = None if found else NO_ENTRY if not (r["looked_for"] or r["unread"] or re.search(r"[A-Za-z]", r["url"])) else UNREAD if r["unread"] or not r["looked_for"] else NOWHERE
    missing = [r for r in rows if r["result"] == NOWHERE or r["entry_missing"]]
    history, silent = once_there(repos, {n for r in missing for n in names[r["id"]]})
    for r in missing:
        if not names[r["id"]]:  # a routine has no file of its own name
            continue
        r["near"] = sorted({x for n in names[r["id"]] for x in difflib.get_close_matches(n, ix.classes, 3, 0.85)})
        r["deleted"] = [x for n in sorted(names[r["id"]]) for x in history.get(n, [])][:10]

    data = {"mode": MODE, "list": Path(a.csv).name, "columns": cols, "snapshots": snaps, "excluded": a.exclude, "files": dict(ix.files),
            "history_unknown": silent, "rows": rows}
    write_yaml(last, data)
    keep = state / "inventory.yaml"
    inv = (yaml.safe_load(keep.read_text(encoding="utf-8")) or {}) if keep.exists() else {}
    old_sources = {s["id"]: s for s in inv.get("sources") or []}
    inv["mode"], inv["searched"] = MODE, digest(data)
    inv["sources"] = [{"app": k, "name": k, "scope": "全部", **old_sources.get(k, {}), "id": k, "location": str(Path(loc).resolve()), "snapshot": snaps[k]} for k, loc in repos.items()]
    inv["materials"] = [{"id": MATERIAL, "kind": "人工清单", "location": Path(a.csv).name, "use": "决定查找哪些任务"},
                        *(m for m in inv.get("materials") or [] if m["id"] != MATERIAL)]
    judged = {r["id"]: r for r in inv.get("lookup") or []}
    now = []
    for r in rows:
        rec = judged.pop(r["id"], None) or {"id": r["id"], "result": None, "refs": [], "reason": ""}
        if rec["result"] is None or rec["result"] == rec.get("auto"):  # the script settles only what it cannot find
            rec["result"] = r["result"]
            rec.pop("auto", None)
            if r["result"]:
                rec["auto"] = r["result"]
        now.append({**rec, "row": r["row"], "name": r["name"] or r["entry"] or r["url"]})
    inv["lookup"] = now
    write_yaml(keep, inv)

    print(f"代码仓 {len(repos)} 个：{'、'.join(repos)}" + (f"；没有查 {'、'.join(a.exclude)}" if a.exclude else ""))
    print(f"文件：{'，'.join(f'{k} {v}' for k, v in ix.files.items())}")
    print(f"清单 {len(rows)} 行：" + "，".join(f"{k or '有候选，待核实'} {v}" for k, v in Counter(r["result"] for r in now).items()))
    if unseen := sorted({r["unit"] for r in rows if r["unit"] and not r["unit_seen"]}):
        print(f"工作区里没有痕迹的部署单元：{'、'.join(unseen)}")
    if judged:
        print("清单中已经没有的旧记录：", *(f"第 {r['row']} 行 {r['name']}　{r['result']}　{'，'.join(r['refs'])}" for r in judged.values()),
              "改了名称或入口的，把原来的判断搬到新记录；对应的任务不在清单上了，写入 retired", sep="\n  ")


if __name__ == "__main__":
    main()
