#!/usr/bin/env python3
"""Validate a unit: a task document with its evidence file, or a shared-unit document.

Drafts live in <产出目录>/_state/work/<unit>/. A task document in jobs/ is checked together with the file of the same name in evidence/.
Formats: references/doc-template.md, references/evidence-template.md, references/shared-units.md.
Prints a JSON report; exit code 1 when there are errors.

Usage:
  python validate_doc.py <草稿目录>/jobs/X.md --repos repo-a=/path/to/repo-a [repo-b=/path ...]
With --repos, evidence locations are checked against the snapshots recorded in the front matter.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from common import (CONDITION_HEADER, EVIDENCE_KINDS, GAP_HEADER, METHOD_VALUES, NO_SOURCE, PURPOSES, REASONS, RECORD_HEADINGS, REGISTRY,
                    SHARED_HEADINGS, SHARED_TYPES, STATES, UNPROVEN, content_hash, evidence_ids, is_task_doc,
                    parse_conclusions, parse_evidence_table, parse_repo_args, read_doc, read_source, record_path,
                    split_list, table_rows, tier1_codes)
from contract import TIMINGS, TRIGGER_REF, TRIGGER_UNKNOWN
from standard import LOCATION, STANDARD_VERSION, TaskDoc, file_name, rows

TRIGGERS = ("定时任务", "常驻线程", "handler", "人工接口")
MUST_FACTS = ["SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "IS-ENTRY", "IS-SILENT", "IS-STALL", "IS-MIDWAY",
              "RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"]
MUST_CHECKS = ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED"]

CONFIG_READ = re.compile(r"@Value\b|lookup|\bget\w*(?:Config|Property|Param|Switch)\w*\(", re.I)
# a field compared in SQL; Java conditions name variables, so they are not looked at
COMPARED = re.compile(r"(?:\b\w+\.)?\b([a-z]\w*)\s*(?:[<>=!]|\b(?:in|is|like|between|not)\b)", re.I)
JAVA = re.compile(r"==|&&|\|\||\w\(|\bif\b")
ECHO = re.compile(r"(?:为|是|等于)\s*[`'\"“]?(?:\d+|[A-Z]{1,2})[`'\"”]?。?")  # “状态为 0”: a translation, not a meaning
SQL_CONDITION = re.compile(r"\b(?:where|having|exists)\b|\bjoin\b", re.I)


def has_code(ids: set[str], code: str) -> bool:
    return any(i == code or i.startswith(code + "-") for i in ids)


def section(body: str, heading: str) -> str:
    _, _, rest = ("\n" + body).partition(f"\n{heading}\n")
    return re.split(r"^## ", rest, maxsplit=1, flags=re.M)[0]


def cut(text: str, lines: str | None) -> str:
    if not lines:
        return text
    a, b = (int(x) for x in str(lines).split("-"))
    return "\n".join(text.splitlines()[a - 1:b])


def registered(task: TaskDoc) -> list[str]:
    """Positions whose value can only come from a registry, never from reading code."""
    out = [f for f in ("productCode", "businessObject", "taskType") if task.fields.get(f)]
    return out + [f"relatedEntities.{e.get('tableName')}.entityCode" for e in rows(task.fields, "relatedEntities") if e.get("entityCode")]


def check_gaps(task: TaskDoc, body: str, open_facts: dict[str, str], fm: dict, repos: dict, errors: list[str]) -> bool:
    """Every open position has a permitted reason and is told to the reader in chapter 14. Returns whether a source is missing."""
    gaps, listed, items, no_source = table_rows(section(body, RECORD_HEADINGS[1]), GAP_HEADER), set(), set(), False
    told = {r["待核项"] for r in task.gaps}
    sources = (fm.get("run") or {}).get("sources") or {}
    for _, g in gaps:
        where, at = f"缺口 {g['编号']}", split_list(g["位置"])
        listed.update(at)
        items.add(g["待核项"])
        if not all(g.values()):
            errors.append(f"{where}：每一列都要填")
            continue
        reason, _, what = g["原因"].partition("：")
        if reason == NO_SOURCE:
            no_source = True
            src, _, path = what.strip().partition(":")
            if not what.strip():
                errors.append(f"{where}：写明缺哪个仓或文件，如“缺来源：repo-b”")
            elif src in sources and not path:
                errors.append(f"{where}：{src} 已经提供，不算缺来源；须到其中查清，确实缺文件的写“缺来源：{src}:路径”")
            elif src in sources and src in repos and read_source(repos[src][0], path, sources[src]) is not None:
                errors.append(f"{where}：{what.strip()} 就在提供的来源中，须读完再下结论")
        elif g["原因"] not in REASONS:
            errors.append(f"{where}：原因只能是 {'、'.join(sorted(REASONS))} 或“{NO_SOURCE}：仓或文件”")
        elif reason in ("平台登记", "环境取值", "登记资料"):
            errors += [f"{where}：{p} 写在代码里，不能以“{reason}”为由留空；读代码写清，缺源码的写“{NO_SOURCE}：仓或文件”"
                       for p in at if p.startswith(("RULE_", "STEP_", "dataOperations", "状态.", "04章一", "05章")) or re.fullmatch(r"relatedEntities\..+\.tableName", p)]
        for p in at:
            if (open_facts.get(p) == "存在冲突") != (reason == "存在冲突") and p in open_facts:
                errors.append(f"{where}：{p} 的原因与核实状态不一致")
        if g["待核项"] not in told:
            errors.append(f"{where}：待核项“{g['待核项']}”没有列在标准文档 14 章的待核清单中")
    errors += [f"14 章的待核项“{x}”在证据文件第 2 节没有对应的缺口" for x in sorted(told - items)]
    errors += [f"缺口的位置“{p}”在标准文档中不存在" for p in sorted(listed - task.positions())]
    errors += [f"“{p}”待核实或有冲突，但没有列入第 2 节" for p in sorted(set(open_facts) - listed)]
    if "存在冲突" in open_facts.values() and not any(r["核实状态"] == "存在冲突" for r in task.proof):
        errors.append("有存在冲突的事实，标准文档 14 章的证据表须列出冲突的两份依据")
    if not gaps and str(fm.get("status", "")).startswith("部分完成"):
        errors.append("部分完成的任务须在第 2 节写明缺口")
    return no_source


def check_locations(task: TaskDoc, facts: list[dict], evidence: dict, errors: list[str]) -> None:
    """A code location in the document must lie in a fragment that the evidence file cites for that item."""
    accepted = dict(task.need_evidence())
    for at, text in task.located():
        cited = [evidence[i] for c in facts if any(p == a or p.startswith(a + ".") for p in split_list(c["at"]) for a in accepted.get(at, {at})) for i in evidence_ids(c["evidence"]) if i in evidence]
        for name, a, b in LOCATION.findall(text):
            first, last = int(a), int(b or a)
            for e in cited:
                x, _, y = str(e.get("lines") or "1-999999").partition("-")
                if Path(str(e.get("path"))).name == name and int(x) <= last and first <= int(y or x):
                    break
            else:
                errors.append(f"{at} 的代码位置 {name}:{a} 没有对应的证据片段")


def check_basis(task: TaskDoc, body: str, open_facts: dict[str, str], errors: list[str], warnings: list[str]) -> list[tuple[str, str]]:
    """The rule basis table: every rule rests on code quoted here, and every meaning is found or listed as missing."""
    cites, quoted = [], {c: [] for c in task.rules}
    text = section(body, RECORD_HEADINGS[2])
    basis = table_rows(text, CONDITION_HEADER)
    if not basis and "没有规则依据" not in text:
        errors.append("第 3 节缺少规则依据对照表；任务确实没有条件、计算和赋值时写“没有规则依据”和查找范围")
    gaps = {g["待核项"]: g for _, g in table_rows(section(body, RECORD_HEADINGS[1]), GAP_HEADER)}
    plain = lambda x: x.replace("_", "").lower()
    for n, c in basis:
        where, raw, meaning = f"规则依据“{c['条件原文'] or n}”", c["条件原文"], c["业务含义"]
        cites.append((where, c["证据"]))
        if not all(c.values()):
            errors.append(f"{where}：每一列都要填")
            continue
        aside = re.match(r"(不是规则|缺来源)：\S", c["去向"])
        to = [] if aside else split_list(c["去向"])
        if set(to) - set(task.rules):
            errors.append(f"{where}：去向须为标准文档中的规则编码，或“不是规则：理由”“缺来源：仓或文件”")
            continue
        for r in to:
            quoted[r].append(plain(raw))
        if "待核实" in meaning or "未核实" in meaning:
            gap = gaps.get(meaning.removeprefix("待核实："))
            if not meaning.startswith("待核实：") or not gap or gap["原因"].partition("：")[0] not in ("业务含义", "登记资料", NO_SOURCE) or set(to) - set(split_list(gap["位置"])):
                errors.append(f"{where}：含义查不到时写“待核实：待核项”，待核项列入第 2 节，位置含该规则，原因为业务含义、登记资料或缺来源")
        elif ECHO.search(meaning):
            warnings.append(f"{where}：业务含义“{meaning}”像是只翻译了字段名和取值；查不到含义的写“待核实：待核项”")
        if to and not JAVA.search(raw):
            known = {plain(f) for r in to for v in task.rule_entities(r)[0].values() for f in v}
            if lost := [f for f in COMPARED.findall(raw.strip("`")) if plain(f) not in known and f.lower() not in ("and", "or", "not", "where", "exists")]:
                warnings.append(f"{where}：字段 {'、'.join(dict.fromkeys(lost))} 没有出现在 {'、'.join(to)} 的关联实体中")
    for r, raws in quoted.items():
        if not raws:
            if r not in open_facts:
                errors.append(f"{r} 在规则依据对照表中没有依据；把它的条件、公式或赋值原文登记进去")
            continue
        if lost := [f for v in task.rule_entities(r)[0].values() for f in v if not any(plain(f) in x for x in raws)]:
            warnings.append(f"{r} 的关联实体写了 {'、'.join(lost)}，对照表的条件原文中没有")
    return cites


def check_task(task: TaskDoc, fm: dict, body: str, conclusions: list[dict], evidence: dict, repos: dict,
               errors: list[str], warnings: list[str]) -> list[tuple[str, str]]:
    """The task document against the standard, and the evidence file against the task document.
    Returns the (where, evidence cell) pairs of the rule basis table."""
    facts = [c for c in conclusions if c["form"] == "fact"]
    positions = task.positions()
    open_facts = {p: c["state"] for c in facts if c["state"] in ("待核实", "存在冲突") for p in split_list(c["at"])}
    found, warned, missing = task.check(set(open_facts))
    errors += [f"标准文档：{e}" for e in found]
    warnings += [f"标准文档：{w}" for w in warned]
    missing |= check_gaps(task, body, open_facts, fm, repos, errors)
    if missing and not str(fm.get("status", "")).startswith("部分完成"):
        errors.append("缺少来源或必填内容，status 须为“部分完成（缺来源）”")
    if fm.get("code") != task.fields.get("code"):
        errors.append("证据文件的 code 与标准文档不一致")
    entry = LOCATION.sub("", task.entry.get("入口方法", ""))
    if lost := [x for x in re.split(r"[#.]", str(fm.get("entry") or "")) if x and x not in entry]:
        errors.append(f"05 章的入口方法与清单的入口不一致，缺少 {'、'.join(lost)}")

    if not rows(task.fields, "scheduling") and fm.get("timing") == TIMINGS[0]:
        errors.append("清单写明按时间触发已核实，3.1 不能没有计划")
    for name, label in (("scheduling", "计划"), ("relatedEntities", "表"), ("relatedConfigurations", "配置"), ("potentialIssues", "问题")):
        if not rows(task.fields, name) and not any(c["at"] == name and c["state"] in UNPROVEN for c in facts):
            errors.append(f"没有{label}时，须有一条位置为 {name} 的事实，写明{label}未知，或查过哪里没有")

    category, timing = task.fields.get("category"), fm.get("timing")
    if category and (timing == TRIGGER_UNKNOWN or (category == "REF") != (timing == TRIGGER_REF)):
        errors.append(f"category 为 {category}，与清单的触发方式“{timing}”不一致；触发方式未知时写（空）")
    if not category and timing != TRIGGER_UNKNOWN and "category" not in open_facts:
        warnings.append("清单已写明触发方式，标准文档没有 category")
    if (fm.get("run") or {}).get("standard_version") != STANDARD_VERSION:
        errors.append(f"run.standard_version 须为当前标准版本 {STANDARD_VERSION}")

    pointed: set[str] = set()
    for c in facts:
        where = f"第 {c['line']} 行 {c['id']}"
        if c["at"] in ("—", ""):
            if c["state"] not in ("未发现", "不适用") or c["id"].startswith("RE-"):
                errors.append(f"{where}：须写明在标准文档中的位置")
            continue
        for p in split_list(c["at"]):
            pointed.add(p)
            if p not in positions:
                errors.append(f"{where}：标准文档中没有位置“{p}”")
    for what, accepted in task.need_evidence():
        if not any(p == a or p.startswith(a + ".") for p in pointed for a in accepted):
            errors.append(f"标准文档的“{what}”没有对应的事实与依据")
    check_locations(task, facts, evidence, errors)
    return check_basis(task, body, open_facts, errors, warnings)


def validate(path: str, repos: dict) -> dict:
    errors, warnings = [], []
    is_job, record = is_task_doc(path), record_path(path)
    for p in {Path(path), record}:
        if not p.exists():
            return {"errors": [f"缺少文件 {p}"], "warnings": [], "stats": {}}
        if p == record and not read_doc(p)[0]:
            return {"errors": [f"{p} 缺少 YAML 文件头"], "warnings": [], "stats": {}}
        if m := re.search(r"〈[^〉\n]*〉", p.read_text(encoding="utf-8")):
            errors.append(f"{p.name} 中还有没替换的模板占位：{m[0]}")
    fm, body = read_doc(record)

    if fm.get("unit_type") not in (("job",) if is_job else SHARED_TYPES):
        errors.append(f"unit_type 取值非法：{fm.get('unit_type')}")
    required = ["unit_id", "unit_type", "status", "run", "evidence"]
    required += ["code", "entry", "purpose", "timing", "in_use", "shared_units"] if is_job else ["names"]
    errors += [f"文件头缺少 {k}" for k in required if k not in fm]
    run = fm.get("run") or {}
    errors += [f"文件头 run 缺少 {k}" for k in ("run_id", "inventory_fingerprint", "skill_version", "model", "sources") if k not in run]
    evidence = {str(e.get("id")): e for e in fm.get("evidence") or []}
    if len(evidence) != len(fm.get("evidence") or []):
        errors.append("文件头 evidence 有重复或缺失的编号")
    if is_job and fm.get("purpose") not in PURPOSES:
        errors.append(f"purpose 取值非法：{fm.get('purpose')}")
    if not str(fm.get("status", "")).startswith("部分完成") and fm.get("status") != "完成":
        errors.append(f"status 取值非法：{fm.get('status')}")

    # headings: present, exact, in order
    headings = RECORD_HEADINGS if is_job else SHARED_HEADINGS
    present = [l.rstrip() for l in body.splitlines() if l.startswith("## ")]
    if present != headings:
        errors.append(f"{record.name} 的章节须依次为 {headings}，实际为 {present}")

    conclusions = parse_conclusions(body)
    ids = [c["id"] for c in conclusions]
    if dup := sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"结论编号重复：{dup}")

    cited: set[str] = set()

    def cite(where: str, cell: str, needed: bool) -> list[str]:
        refs = evidence_ids(cell)
        cited.update(refs)
        if needed and not refs:
            errors.append(f"{where}：没有引用证据编号")
        errors.extend(f"{where}：证据 {r} 不在文件头 evidence 中" for r in refs if r not in evidence)
        return refs

    for c in conclusions:
        where = f"第 {c['line']} 行 {c['id'] or '(无编号)'}"
        if not c["id"]:
            errors.append(f"{where}：缺少编号")
        if c["method"] not in METHOD_VALUES:
            errors.append(f"{where}：取法取值非法“{c['method']}”")
        if c["state"] not in STATES:
            errors.append(f"{where}：核实状态取值非法“{c['state']}”")
        if not c["evidence"]:
            errors.append(f"{where}：证据为空（未发现写查过哪里，待核实写缺什么，不适用写理由）")
        refs = cite(where, c["evidence"], c["state"] in ("已核实", "存在冲突") and c["method"] not in ("生", "约定"))
        kinds = {evidence[r].get("kind") for r in refs if r in evidence}
        if kinds == {REGISTRY} and not re.match(r"(code|name|nameEn|aliases|productCode|applicationCode|businessObject|taskType|relatedEntities|relatedConfigurations|RULE_)", c["at"]):
            errors.append(f"{where}：登记资料只能支持编码、名称和归属，不能支持处理逻辑")
        if kinds == {"平台导出"} and not (re.match(r"A\d|F1", c["id"]) or c["at"].startswith(("scheduling", "aliases"))):
            errors.append(f"{where}：平台导出只能支持登记、时间和启停，不能支持处理逻辑")
        if c["content"].strip("。") == "未发现" and c["state"] != "未发现":
            errors.append(f"{where}：查过没有的，核实状态写“未发现”；“待核实”只用于缺来源、无法判断")
        if c["id"].startswith("ST-") and not any(t in c["item"] + c["content"] for t in TRIGGERS):
            errors.append(f"{where}：状态迁移未写明触发方（{'/'.join(TRIGGERS)}）")

    if is_job:
        task = TaskDoc(path)
        if task.versions and task.fields.get("name"):
            want = file_name(task.fields["name"], task.versions[-1]["版本"])
            if Path(path).name != want:
                errors.append(f"文件名须为 {want}，证据文件同名")
        proven = {p for c in conclusions if any(evidence[r].get("kind") == REGISTRY for r in evidence_ids(c["evidence"]) if r in evidence) for p in split_list(c["at"])}
        errors += [f"标准文档的 {p} 只能取自登记资料，不能从代码推算；没有登记资料就省略" for p in registered(task) if p not in proven]
        by_form = {f: {c["id"] for c in conclusions if c["form"] == f} for f in ("fact", "check")}
        errors += [f"第 1 节缺少必答项：{c}" for c in MUST_FACTS if not has_code(by_form["fact"], c)]
        errors += [f"第 3 节缺少检查项：{c}（查过没有写“未发现”，缺来源写“待核实”）"
                   for c in tier1_codes() + MUST_CHECKS if not has_code(by_form["check"], c)]
        for where, cell in check_task(task, fm, body, conclusions, evidence, repos, errors, warnings):
            cite(where, cell, True)
    configured = {i for c in conclusions if "relatedConfigurations" in c["at"] for i in evidence_ids(c["evidence"])}
    mapped = {i for _, c in table_rows(body, CONDITION_HEADER) for i in evidence_ids(c["证据"])}

    # evidence blocks: one row each in the basis section, unique location, real content
    blocks = parse_evidence_table(body)
    errors += [f"证据 {i} 没有在证据表中说明支持什么" for i in sorted(set(evidence) - set(blocks))]
    errors += [f"证据表中的 {i} 不在文件头 evidence 中" for i in sorted(set(blocks) - set(evidence))]
    errors += [f"证据 {i} 没有写支持什么" for i, b in blocks.items() if not b["supports"]]
    warnings += [f"证据 {i} 没有被任何结论引用" for i in sorted(set(evidence) - cited)]
    sources = run.get("sources") or {}
    for i, d in evidence.items():
        src = d.get("source")
        loc = f"证据 {i} {src}:{d.get('path')}"
        if d.get("kind") not in EVIDENCE_KINDS:
            errors.append(f"{loc}：kind 取值非法 {d.get('kind')}")
        if d.get("kind") == "平台导出" and not (d.get("environment") and d.get("captured_at")):
            errors.append(f"{loc}：平台导出须写明 environment 和 captured_at")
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
        if is_job and i not in configured and CONFIG_READ.search(cut(text, d.get("lines"))):
            warnings.append(f"{loc}：片段中像是读取了配置，但没有支持任何 relatedConfigurations；纯技术配置可以忽略")
        if is_job and i not in mapped and SQL_CONDITION.search(cut(text, d.get("lines"))):
            warnings.append(f"{loc}：片段中像是有 SQL 条件，但没有出现在规则依据对照表中")

    stats = {"conclusions": len(conclusions), "evidence": len(evidence),
             "pending": sum(c["state"] == "待核实" for c in conclusions)}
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
