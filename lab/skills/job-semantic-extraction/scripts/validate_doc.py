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

from common import (CONFIDENCE_VALUES, EVIDENCE_KINDS, INLINE_MARKER, JOB_HEADINGS, METHOD_VALUES,
                    PARAM_HEADER, PURPOSES, RELATION_HEADER, RELATIONS, RULE_LABELS,
                    SHARED_HEADINGS, content_hash, evidence_ids, parse_conclusions,
                    parse_evidence_table, parse_repo_args, read_doc, read_source, rule_blocks, table_rows, tier1_codes,
                    UNPROVEN)

TRIGGERS = ("定时任务", "常驻线程", "handler", "人工接口")
IDENTIFIER = re.compile(r"\b(?:[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|\w+_\w+)\b")
MUST_ANSWER = ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED", "IS-ENTRY", "IS-SILENT", "IS-STALL",
               "SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"]


def has_code(ids: set[str], code: str) -> bool:
    return any(i == code or i.startswith(code + "-") for i in ids)


def section(body: str, heading: str) -> tuple[int, int]:
    """1-based line range [start, end) of a level-2 section."""
    lines = body.splitlines()
    start = next((i for i, l in enumerate(lines, 1) if l.rstrip() == heading), 0)
    end = next((i for i, l in enumerate(lines, 1) if i > start and l.startswith("## ")), len(lines) + 1)
    return start, end


def check_job_parts(body: str, evidence: dict, conclusions: list[dict], errors: list[str]) -> set[str]:
    """Parameter table, relation table and rule blocks. Returns the evidence ids they cite."""
    cited: set[str] = set()

    def cite(where: str, cell: str, optional: bool = False) -> None:
        refs = evidence_ids(cell)
        cited.update(refs)
        if not refs and not optional:
            errors.append(f"{where}：没有引用证据编号")
        errors.extend(f"{where}：证据 {r} 不在文件头 evidence 中" for r in refs if r not in evidence)

    a, b = section(body, JOB_HEADINGS[4])
    params = table_rows(body, PARAM_HEADER)
    if not params and not any("没有影响处理的参数" in l for l in body.splitlines()[a:b - 1]):
        errors.append("第 5 节缺少参数表；确实没有时写“没有影响处理的参数”和查找范围")
    for n, row in params:
        where = f"第 {n} 行 参数 {row['参数']}"
        if not a < n < b:
            errors.append(f"{where}：参数表应放在第 5 节")
        errors.extend(f"{where}：“{k}”为空，不知道就写“待采集”" for k, v in row.items() if not v)
        cite(where, row["证据"])

    relations = table_rows(body, RELATION_HEADER)
    if not relations and "没有对外关系" not in body:
        errors.append("依据区缺少关系表；确实没有时写“没有对外关系”和查找范围")
    for n, row in relations:
        where = f"第 {n} 行 关系 {row['关系']} {row['目标']}"
        if row["关系"] not in RELATIONS:
            errors.append(f"{where}：关系只能是 {'、'.join(sorted(RELATIONS))}")
        if not row["目标"] or not row["条件"]:
            errors.append(f"{where}：目标和条件不能为空，无条件写“每次”")
        cite(where, row["证据"])

    a, b = section(body, JOB_HEADINGS[3])
    in_blocks = set()
    for n, name, text in rule_blocks(body):
        where = f"第 {n} 行 规则“{name}”"
        if not a < n < b:
            errors.append(f"{where}：规则写在第 4 节对应步骤下")
        errors.extend(f"{where}：缺少“{label}”" for label in RULE_LABELS if not re.search(rf"^- {label}：\S", text, re.M))
        ids = [m.group(1) for m in INLINE_MARKER.finditer(text)]
        if not any(i.startswith("RL-") for i in ids):
            errors.append(f"{where}：句末没有 RL- 编号的结论标记")
        in_blocks.update(ids)
    errors.extend(f"第 {c['line']} 行 {c['id']}：规则要用“#### 规则：…”的写法" for c in conclusions
                  if c["id"].startswith("RL-") and c["id"] not in in_blocks)
    return cited


def validate(path: str, repos: dict) -> dict:
    errors, warnings = [], []
    fm, body = read_doc(path)
    if not fm:
        return {"errors": ["缺少 YAML 文件头"], "warnings": [], "stats": {}}

    unit_type = fm.get("unit_type")
    is_job = unit_type == "job"
    if unit_type not in ("job", "table", "dispatcher", "base", "framework"):
        errors.append(f"unit_type 取值非法：{unit_type}")

    required = ["unit_id", "unit_type", "names", "status", "run", "evidence"]
    if is_job:
        required += ["entry", "purpose", "timing", "in_use", "shared_units"]
    for k in required:
        if k not in fm:
            errors.append(f"文件头缺少 {k}")
    run = fm.get("run") or {}
    for k in ["run_id", "inventory_fingerprint", "skill_version", "model", "sources"]:
        if k not in run:
            errors.append(f"文件头 run 缺少 {k}")
    evidence = {str(e.get("id")): e for e in fm.get("evidence") or []}
    if len(evidence) != len(fm.get("evidence") or []):
        errors.append("文件头 evidence 有重复或缺失的编号")
    if is_job and fm.get("purpose") not in PURPOSES:
        errors.append(f"purpose 取值非法：{fm.get('purpose')}")
    partial = str(fm.get("status", "")).startswith("部分完成")
    if not partial and fm.get("status") != "完成":
        errors.append(f"status 取值非法：{fm.get('status')}")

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

    cited: set[str] = set()
    for c in conclusions:
        where = f"第 {c['line']} 行 {c['id'] or '(无编号)'}"
        if not c["id"]:
            errors.append(f"{where}：缺少编号")
        if c["method"] not in METHOD_VALUES:
            errors.append(f"{where}：取法取值非法“{c['method']}”")
        if c["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"{where}：置信度取值非法“{c['confidence']}”")
        if not c["evidence"]:
            errors.append(f"{where}：证据为空（未发现时写查过哪里，待采集时写缺什么来源）")
        refs = evidence_ids(c["evidence"])
        if c["confidence"] not in UNPROVEN and not refs:
            errors.append(f"{where}：置信度为“{c['confidence']}”，但没有引用证据编号")
        for ref in refs:
            if ref not in evidence:
                errors.append(f"{where}：证据 {ref} 不在文件头 evidence 中")
        cited.update(refs)
        kinds = {evidence[r].get("kind") for r in refs if r in evidence}
        if kinds == {"平台导出"} and not re.match(r"(SCH-|A\d|F1)", c["id"]):
            errors.append(f"{where}：平台导出只能支持登记、时间和启停，不能支持处理逻辑")
        if c["content"].strip("。") == "未发现" and c["confidence"] != "未发现":
            errors.append(f"{where}：查过没有的，置信度写“未发现”；“待采集”只用于缺来源、无法判断")
        if c["confidence"] == "确定" and c["method"] in ("归", "推"):
            errors.append(f"{where}：归纳或推出的结论不能标“确定”")
        if c["id"].startswith("ST-") and not any(t in c["item"] + c["content"] for t in TRIGGERS):
            errors.append(f"{where}：状态迁移未写明触发方（{'/'.join(TRIGGERS)}）")

    if is_job:
        for code in tier1_codes():
            if not has_code(idset, code):
                errors.append(f"第一档扩展维度缺失：{code}（查过没有写“未发现”，缺来源写“待采集”）")
        for code in MUST_ANSWER:
            if not has_code(idset, code):
                errors.append(f"必答项缺失：{code}")

    if is_job:
        cited.update(check_job_parts(body, evidence, conclusions, errors))

    # body text stays in business language; identifiers belong to the evidence section
    basis_heading = headings[-1]
    prose = body.split(basis_heading, 1)[0]
    param_lines = {n for n, _ in table_rows(body, PARAM_HEADER)}  # parameter names are part of the answer there
    for n, line in enumerate(prose.splitlines(), 1):
        if is_job and not line.startswith("# ") and n not in param_lines:
            plain = re.sub(r"〔[^〕]*〕|(?<![\w-])[A-Z]{1,3}[A-Z0-9]*-[\w-]+", "", line)
            found = IDENTIFIER.findall(plain)
            if found:
                warnings.append(f"正文第 {n} 行有代码标识 {found[:3]}，应移到依据区并换成业务说法")

    # evidence blocks: one row each in the basis section, unique location, real content
    blocks = parse_evidence_table(body)
    for i in sorted(set(evidence) - set(blocks)):
        errors.append(f"证据 {i} 在依据区没有说明支持什么")
    for i in sorted(set(blocks) - set(evidence)):
        errors.append(f"依据区的 {i} 不在文件头 evidence 中")
    for i, b in blocks.items():
        if not b["supports"]:
            errors.append(f"证据 {i} 没有写支持什么")
    for i in sorted(set(evidence) - cited):
        warnings.append(f"证据 {i} 没有被任何结论引用")
    sources = run.get("sources") or {}
    for i, d in evidence.items():
        src = d.get("source")
        loc = f"证据 {i} {src}:{d.get('path')}"
        if d.get("kind") not in EVIDENCE_KINDS:
            errors.append(f"{loc}：kind 取值非法 {d.get('kind')}")
        if not d.get("hash"):
            errors.append(f"{loc}：缺少 hash")
        if src not in sources:
            errors.append(f"{loc}：run.sources 中没有该来源的快照")
        if src not in repos:
            if repos:
                errors.append(f"{loc}：未提供对应来源的本地路径")
            continue
        text = read_source(repos[src][0], str(d.get("path")), sources.get(src))
        if text is None:
            errors.append(f"{loc}：在快照 {sources.get(src)} 中找不到")
            continue
        last = re.split(r"[#.]", str(d.get("symbol") or ""))[-1]
        if last and last not in text:
            errors.append(f"{loc}：文件中找不到符号 {d.get('symbol')}")
        if d.get("hash") and content_hash(text, d.get("lines")) != d["hash"]:
            errors.append(f"{loc}：hash 与快照内容不一致（用 impact.py hash 重新计算）")

    stats = {"conclusions": len(conclusions), "evidence": len(evidence),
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
