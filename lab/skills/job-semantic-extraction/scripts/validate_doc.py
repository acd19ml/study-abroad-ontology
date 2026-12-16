#!/usr/bin/env python3
"""Validate a task or shared-unit document against references/doc-template.md.

Prints a JSON report; exit code 1 when there are errors.

Usage:
  python validate_doc.py jobs/X.md.tmp --repos repo-a=/path/to/repo-a [repo-b=/path ...]
With --repos, evidence locations are checked against the snapshots recorded in the front matter.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from common import (BASIS_VALUES, CONFIDENCE_VALUES, COVERAGE_STATUS, JOB_HEADINGS, METHOD_VALUES,
                    SHARED_HEADINGS, baseline_fields, content_hash, evidence_refs, match_dependency,
                    parse_conclusions, parse_coverage, parse_repo_args, read_doc, read_source, tier1_codes)

TRIGGERS = ("定时任务", "常驻线程", "handler", "人工接口")
MUST_ANSWER = ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED", "IS-ENTRY", "IS-SILENT", "IS-STALL"]


def has_code(ids: set[str], code: str) -> bool:
    return any(i == code or i.startswith(code + "-") for i in ids)


def validate(path: str, repos: dict) -> dict:
    errors, warnings = [], []
    fm, body = read_doc(path)
    if not fm:
        return {"errors": ["缺少 YAML 文件头"], "warnings": [], "stats": {}}

    unit_type = fm.get("unit_type")
    is_job = unit_type == "job"
    if unit_type not in ("job", "table", "dispatcher", "base", "framework"):
        errors.append(f"unit_type 取值非法：{unit_type}")

    required = ["unit_id", "unit_type", "names", "status", "run", "depends_on"]
    if is_job:
        required += ["mechanism", "entry", "in_use", "shared_units"]
    for k in required:
        if k not in fm:
            errors.append(f"文件头缺少 {k}")
    run = fm.get("run") or {}
    for k in ["run_id", "profile_version", "skill_version", "model", "sources"]:
        if k not in run:
            errors.append(f"文件头 run 缺少 {k}")
    depends_on = fm.get("depends_on") or []

    # headings: present, exact, in order
    headings = JOB_HEADINGS if is_job else SHARED_HEADINGS
    present = [l.rstrip() for l in body.splitlines() if l.startswith("## ")]
    if present != headings:
        missing = [h for h in headings if h not in present]
        extra = [h for h in present if h not in headings]
        if missing:
            errors.append(f"缺少章节：{missing}")
        if extra:
            errors.append(f"多出或标题不一致的章节：{extra}")
        if not missing and not extra:
            errors.append("章节顺序与模板不一致")

    conclusions = parse_conclusions(body)
    ids = [c["id"] for c in conclusions]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        errors.append(f"结论编号重复：{dup}")
    idset = set(ids)

    for c in conclusions:
        where = f"第 {c['line']} 行 {c['id'] or '(无编号)'}"
        if not c["id"]:
            errors.append(f"{where}：缺少编号")
        if c["basis"] not in BASIS_VALUES:
            errors.append(f"{where}：依据取值非法“{c['basis']}”")
        if c["method"] not in METHOD_VALUES:
            errors.append(f"{where}：取法取值非法“{c['method']}”")
        if c["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"{where}：置信度取值非法“{c['confidence']}”")
        if not c["evidence"]:
            errors.append(f"{where}：证据为空（待采集时写缺的来源或查找范围）")
        if c["confidence"] != "待采集":
            refs = evidence_refs(c["evidence"])
            if not refs:
                errors.append(f"{where}：置信度为“{c['confidence']}”，但证据中没有 来源:路径#符号 形式的位置")
            for ref in refs:
                if not match_dependency(ref, depends_on):
                    errors.append(f"{where}：证据 {ref[0]}:{ref[1]}#{ref[2] or ''} 在 depends_on 中没有对应条目")
        if c["id"].startswith("ST-") and not any(t in c["item"] + c["content"] for t in TRIGGERS):
            errors.append(f"{where}：状态迁移未写明触发方（{'/'.join(TRIGGERS)}）")

    if is_job:
        for code in tier1_codes():
            if not has_code(idset, code):
                errors.append(f"第一档扩展维度缺失：{code}（没有时写“未发现”及查找范围）")
        for code in MUST_ANSWER:
            if not has_code(idset, code):
                errors.append(f"必答项缺失：{code}")
        coverage = parse_coverage(body)
        covered = {r["field"].strip("`") for r in coverage}
        missing = [f for f in baseline_fields() if f not in covered]
        if missing:
            errors.append(f"元模型覆盖对照缺少字段：{missing}")
        for r in coverage:
            if r["status"] not in COVERAGE_STATUS:
                errors.append(f"覆盖对照第 {r['line']} 行：状态取值非法“{r['status']}”")
            if r["status"] == "有":
                refs = set(re.findall(r"[A-Z][A-Z0-9]*(?:-[\w.]+)*", r["where"]))
                if not refs & idset:
                    errors.append(f"覆盖对照第 {r['line']} 行：状态为“有”，但本文位置中没有存在的结论编号")

    # evidence locations against snapshots
    for d in depends_on:
        src = d.get("source")
        if src not in repos:
            continue
        repo_path = repos[src][0]
        commit = (run.get("sources") or {}).get(src)
        text = read_source(repo_path, str(d.get("path")), commit)
        loc = f"depends_on {src}:{d.get('path')}"
        if text is None:
            errors.append(f"{loc}：在快照 {commit} 中找不到")
            continue
        sym = d.get("symbol")
        if sym:
            last = re.split(r"[#.]", str(sym))[-1]
            if last and last not in text:
                errors.append(f"{loc}：文件中找不到符号 {sym}")
        if d.get("hash") and content_hash(text, d.get("lines")) != d["hash"]:
            errors.append(f"{loc}：hash 与快照内容不一致（用 impact.py hash 重新计算）")
        if not d.get("hash"):
            errors.append(f"{loc}：缺少 hash")

    stats = {"conclusions": len(conclusions), "depends_on": len(depends_on),
             "pending": sum(1 for c in conclusions if c["confidence"] == "待采集")}
    if not repos:
        warnings.append("未提供 --repos，未核对证据位置")
    return {"errors": errors, "warnings": warnings, "stats": stats}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("doc")
    ap.add_argument("--repos", nargs="*", default=[], help="<来源名>=<本地路径>")
    a = ap.parse_args()
    report = validate(a.doc, parse_repo_args(a.repos))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
