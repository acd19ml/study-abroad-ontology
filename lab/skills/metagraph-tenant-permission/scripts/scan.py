"""认仓、找表。只读代码仓，结果写到 <产出目录>/_state/scan.json。"""
import argparse
import csv
import json
import os
import subprocess
from pathlib import Path

import tables

SKIP = {".git", ".svn", "node_modules", "target", "build", "dist"}
LAYERS = ("租户", "标品", "待定")


def is_repo(p):
    return any((p / n).exists() for n in (".git", "pom.xml", "src"))


def repos_of(paths):
    found = []
    for p in (Path(p).resolve() for p in paths):
        if not p.is_dir():
            raise SystemExit(f"目录不存在：{p}")
        found += [p] if is_repo(p) else sorted(c for c in p.iterdir() if c.is_dir() and not c.name.startswith("."))
    names = [p.name for p in found]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise SystemExit(f"仓名重复，请分次运行：{'、'.join(twice)}")
    return found


def version(repo):
    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    top = git("rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.strip()).resolve() != repo:
        return "不是 Git 仓，没有提交号"
    commit = git("rev-parse", "HEAD")
    if commit.returncode:
        return "Git 仓，还没有提交"
    dirty = "，有未提交的改动" if git("status", "--porcelain").stdout.strip() else ""
    return f"{git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()} @ {commit.stdout.strip()}{dirty}"


def walk(repo):
    for base, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for f in sorted(files):
            yield Path(base) / f


def judge(repo, files, markers):
    """仓名和目录结构两类证据一致才下结论。"""
    named = "dsl" in repo.name.lower()
    custom = (repo / "src" / "custom").is_dir()
    marker = [m for m in markers if any(f.name == m for f in files)]
    dsl = custom and (bool(marker) or not markers)
    pom = repo / "pom.xml"
    maven = pom.exists() and "<modules>" in pom.read_text("utf-8", "ignore")
    evidence = [f"仓名{'含' if named else '不含'} dsl", f"{'有' if custom else '没有'} src/custom"]
    if markers:
        evidence.append(f"有 {'、'.join(marker)}" if marker else f"没有 {'、'.join(markers)}")
    evidence.append(f"{'有' if maven else '没有'}多模块的根 pom.xml")
    layer = "租户" if named and dsl else "标品" if not named and maven and not custom and not marker else "待定"
    return layer, evidence


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--repos", required=True, nargs="+", help="代码仓，或存放代码仓的目录")
    ap.add_argument("--dsl-marker", action="append", default=[], help="DSL 工程描述文件的文件名，可重复")
    ap.add_argument("--layer", action="append", default=[], metavar="仓名=租户|标品", help="用户指定的判断结果")
    a = ap.parse_args()
    repos, out = repos_of(a.repos), a.out.resolve()
    if any(out == r or r in out.parents for r in repos):
        raise SystemExit("产出目录不能放在代码仓内")
    fixed = dict(x.partition("=")[::2] for x in a.layer)
    unknown = [f"{k}={v}" for k, v in fixed.items() if k not in {r.name for r in repos} or v not in LAYERS]
    if unknown:
        raise SystemExit(f"--layer 的仓名或取值不对：{'、'.join(unknown)}")

    result = []
    for repo in repos:
        files = list(walk(repo))
        layer, evidence = judge(repo, files, a.dsl_marker)
        if repo.name in fixed:
            evidence.append(f"用户指定（脚本判断为{layer}）")
            layer = fixed[repo.name]
        found, suspects, binary, other = {}, [], 0, 0
        for f in (f for f in files if f.suffix.lower() == ".csv"):
            rel, text = f.relative_to(repo).as_posix(), tables.decode(f.read_bytes())
            if text is None:
                binary += 1
                continue
            try:
                kind, _, suspect = tables.identify(tables.records(text))
            except csv.Error as e:
                suspects.append({"path": rel, "reason": f"无法解析：{e}"})
                continue
            if kind:
                found.setdefault(kind, []).append(rel)
            elif suspect:
                suspects.append({"path": rel, "reason": f"像{suspect}表，但缺少关键列"})
            else:
                other += 1
        result.append({"name": repo.name, "path": str(repo), "version": version(repo), "layer": layer, "evidence": evidence,
                       "tables": found, "suspects": suspects, "binary_csv": binary, "other_csv": other})

    state = out / "_state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "scan.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in result:
        print(f"{r['name']}：{r['layer']}（{'；'.join(r['evidence'])}）")
        for t in tables.KEYS:
            print(f"  {t}：{'、'.join(r['tables'].get(t, [])) or '未发现'}")
        print(f"  其他 CSV：{r['other_csv']} 个；不是文本的 CSV：{r['binary_csv']} 个")
        for s in r["suspects"]:
            print(f"  需要查看：{s['path']}，{s['reason']}")


if __name__ == "__main__":
    main()
