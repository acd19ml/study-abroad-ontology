#!/usr/bin/env python3
"""Validate a unit: a task document with its evidence file, or a shared-unit document.

Drafts live in <产出目录>/_state/work/<unit>/. A task document in jobs/ is checked together with the file of the same name in evidence/.
Formats: references/doc-template.md, references/evidence-template.md, references/shared-units.md.
Prints a JSON report; exit code 1 when there are errors, or warnings (listed in "unanswered") that were neither fixed nor
kept with a reason in section 3 of the evidence file.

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

from code_points import SIDE, Reading, check_ledger, describe
from common import (EVIDENCE_KINDS, GAP_HEADER, KEPT_HEADER, METHOD_VALUES, NO_SOURCE, PURPOSES, REASONS, RECORD_HEADINGS, REGISTRY,
                    SHARED_HEADINGS, SHARED_TYPES, STATES, UNPROVEN, content_hash, evidence_ids, is_task_doc,
                    parse_conclusions, parse_evidence_table, parse_repo_args, read_doc, read_source, record_path,
                    section, split_list, table_rows, tier1_codes)
from human_notes import check as check_human
from contract import TIMINGS, TRIGGER_REF, TRIGGER_UNKNOWN
from standard import LOCATION, STANDARD_VERSION, TaskDoc, file_name, points, rows

TRIGGERS = ("定时任务", "常驻线程", "handler", "人工接口")
MUST_FACTS = ["SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "IS-ENTRY", "IS-SILENT", "IS-STALL", "IS-MIDWAY",
              "RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"]
MUST_CHECKS = ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED"]

ROUTES = {"直接处理", "流程引擎", "分发", "消息", "存储过程", "其他系统"}
CONFIG_READ = re.compile(r"@Value\b|lookup|\bget\w*(?:Config|Property|Param|Switch)\w*\(", re.I)
# a field compared in SQL; Java conditions name variables, so they are not looked at
COMPARED = re.compile(r"(?:\b\w+\.)?\b([a-z]\w*)\s*(?:[<>=!]|\b(?:in|is|like|between|not)\b)", re.I)
JAVA = re.compile(r"==|&&|\|\||\w\(|\bif\b")
ECHO = re.compile(r"(?:为|是|等于)\s*[`'\"“]?(?:\d+|[A-Z]{1,2})[`'\"”]?。?")  # “状态为 0”: a translation, not a meaning
DB_TIME = re.compile(r"\b(?:sysdate|systimestamp|current_date|current_timestamp|now\s*\(|getdate\s*\()", re.I)
CITED_ROW = re.compile(r"\s*\|\s*E-[A-Za-z0-9]+:\d")
# words that speak against “未发现” for a check
PROBES = {"A5": re.compile(r"\b\w*(?:tryLock|setnx|distributedLock|redisLock)\w*|for\s+update", re.I), "A7": re.compile(r"\b\w*(?:ThreadPool|Executor|CompletableFuture)\w*|parallelStream|@Async"),
          "B4": re.compile(r"\b\w*retry\w*|重试", re.I), "B5": re.compile(r"delete\s+from|归档|\barchive\w*", re.I),
          "C1": re.compile(r"\b\w*(?:RestTemplate|HttpClient|FeignClient|messageSender)\w*|\.send\w*\(", re.I), "C2": re.compile(r"\b\w*(?:sendMail|sendEmail|sendSms|notify)\w*|邮件|短信", re.I)}
NO_KEEP = "未提供 --repos"  # not about the document, so it needs no reason


def has_code(ids: set[str], code: str) -> bool:
    return any(i == code or i.startswith(code + "-") for i in ids)


def cut(text: str, lines: str | None) -> str:
    if not lines:
        return text
    a, b = (int(x) for x in str(lines).split("-"))
    return "\n".join(text.splitlines()[a - 1:b])


def registered(task: TaskDoc) -> list[str]:
    """Positions whose value can only come from a registry, never from reading code."""
    out = [f for f in ("productCode", "businessObject", "taskType") if task.fields.get(f)]
    return out + [f"relatedEntities.{e.get('tableName')}.entityCode" for e in rows(task.fields, "relatedEntities") if e.get("entityCode")]


def not_missing(what: str, sources: dict, repos: dict) -> str:
    """Why something written as a missing source is not missing, or an empty string."""
    src, _, path = what.partition(":")
    if src in sources and not path:
        return f"{src} 已经提供，不算缺来源；须到其中查清，确实缺文件的写“缺来源：{src}:路径”"
    if src in sources and src in repos and read_source(repos[src][0], path, sources[src]) is not None:
        return f"{what} 就在提供的来源中，须读完再下结论"
    return ""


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
            if not what.strip():
                errors.append(f"{where}：写明缺哪个仓或文件，如“缺来源：repo-b”")
            elif wrong := not_missing(what.strip(), sources, repos):
                errors.append(f"{where}：{wrong}")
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
    for at, text in task.located() + task.relation_locations():
        cited = [evidence[i] for c in facts if any(p == a or p.startswith(a + ".") for p in split_list(c["at"]) for a in accepted.get(at, {at})) for i in evidence_ids(c["evidence"]) if i in evidence]
        for name, a, b in LOCATION.findall(text):
            first, last = int(a), int(b or a)
            for e in cited:
                x, _, y = str(e.get("lines") or "1-999999").partition("-")
                if Path(str(e.get("path"))).name == name and int(x) <= last and first <= int(y or x):
                    break
            else:
                errors.append(f"{at} 的代码位置 {name}:{a} 没有对应的证据片段")
    for r in task.proof:
        for name, a, b in LOCATION.findall(r["依据定位"]):
            if not any(Path(str(e.get("path"))).name == name and (lambda x, y: int(x) <= int(b or a) and int(a) <= int(y or x))(*(str(e.get("lines") or "1-999999").split("-") + [""])[:2]) for e in evidence.values()):
                errors.append(f"14 章“{r['关键事实']}”的依据定位 {name}:{a} 没有对应的证据片段")


def unsaid(task: TaskDoc, rule: str, rows_of_rule: list[dict]) -> list[str]:
    """Conditions registered for a rule whose meaning cannot be recognised in its text. A guess by shared wording, hence only a warning."""
    said = points(task.rules[rule][1])
    squash = lambda s: re.sub(r"[\W_]", "", s)
    text = squash(task.rules[rule][0] + "".join(said.get(k, "") for k in ("适用条件", "规则内容", "补充口径", "规则结果")))

    def told(s: str) -> bool:
        s = squash(re.sub(r"待核实：|为?有效|必须|不处理|只取|只", "", s))
        pairs = [s[i:i + 2] for i in range(len(s) - 1)]
        return not pairs or sum(x in text for x in pairs) * 2 >= len(pairs)
    names: dict[str, list[str]] = {}
    for entity, cell in re.findall(r"^\|\s*([^（|]+)（[^|]*\|([^|]*)\|", said.get("关联实体", ""), re.M):
        for name, field in re.findall(r"([^、（|]+)（`([^`]+)`）", cell):
            names.setdefault(field.replace("_", "").lower(), []).append(entity.strip() + name.strip())
    out = []
    for r in rows_of_rule:
        fields = [names[k] for f in COMPARED.findall(r["代码原文"].strip("`")) if (k := f.replace("_", "").lower()) in names]
        if not told(r["业务含义"]) and not (fields and all(told(n) for f in fields for n in f)):
            out.append(f"{r['证据']} {r['业务含义'].removeprefix('待核实：')}")
    return list(dict.fromkeys(out))


def check_basis(task: TaskDoc, body: str, open_facts: dict[str, str], ledger_rows: list[dict], sources: dict, repos: dict,
                errors: list[str], warnings: list[str]) -> bool:
    """The ledger against the task document: where every row went, and what every rule rests on. Returns whether a source is missing."""
    quoted, lacking, conditions = {c: [] for c in task.rules}, False, {c: [] for c in task.rules}
    all_gaps = [g for _, g in table_rows(section(body, RECORD_HEADINGS[1]), GAP_HEADER)]
    gaps, positions = {g["待核项"]: g for g in all_gaps}, task.positions()
    plain = lambda x: x.replace("_", "").lower()
    for r in ledger_rows:
        where, raw, meaning = f"登记“{r['证据']} {r['代码原文'][:40]}”", r["代码原文"], r["业务含义"]
        to, kind = split_list(r["去向"]), r["类型"]
        placed = [x for x in to if x in positions]
        for x in to:
            word, colon, why = x.partition("：")
            if x in positions or word in ("继续读", "别的应用", "终点", "无关") and why.strip():
                continue
            if word == NO_SOURCE and why.strip():
                lacking = True
                if wrong := not_missing(why.strip(), sources, repos):
                    errors.append(f"{where}：{wrong}")
                if not any(g["原因"].startswith(NO_SOURCE) for g in all_gaps):
                    errors.append(f"{where}：写了缺来源，第 2 节没有对应的缺口")
            elif not (word == "不是规则" and why.strip()):
                errors.append(f"{where}：去向“{x}”不对；写标准文档中的位置，或“继续读：”“缺来源：”“别的应用：”“终点：”“无关：”“不是规则：”加说明")
        if kind in ("条件", "循环", "计算") and not placed and not any(x.startswith(("不是规则", NO_SOURCE)) for x in to):
            errors.append(f"{where}：须写到规则或标准文档的其他位置；不影响处理哪些数据和结果的写“不是规则：理由”")
        if kind == "异常" and not any(x.startswith(("potentialIssues.", "重跑.")) for x in placed) and not any(x.startswith("无关") for x in to):
            errors.append(f"{where}：异常处理的去向须为 potentialIssues 或重跑中的一项；不影响结果的写“无关：理由”")
        rules = [x for x in placed if x in task.rules]
        for x in rules:
            quoted[x].append(plain(raw))
            if kind in ("条件", "循环", "计算"):
                conditions[x].append(r)
        if meaning.startswith("待核实："):
            gap = gaps.get(meaning.removeprefix("待核实："))
            if not gap or gap["原因"].partition("：")[0] not in ("业务含义", "登记资料", NO_SOURCE) or set(rules) - set(split_list(gap["位置"])):
                errors.append(f"{where}：含义查不到时写“待核实：待核项”，待核项列入第 2 节，位置含该规则，原因为业务含义、登记资料或缺来源")
        elif ECHO.search(meaning):
            warnings.append(f"{where}：业务含义“{meaning}”像是只翻译了字段名和取值；查不到含义的写“待核实：待核项”")
        if rules and kind == "条件" and not JAVA.search(raw):
            known = {plain(f) for x in rules for v in task.rule_entities(x)[0].values() for f in v}
            if lost := [f for f in COMPARED.findall(raw.strip("`")) if plain(f) not in known and f.lower() not in ("and", "or", "not", "where", "exists", "rownum")]:
                warnings.append(f"{where}：字段 {'、'.join(dict.fromkeys(lost))} 没有出现在 {'、'.join(rules)} 的关联实体中")
    for c, found in conditions.items():
        if left := unsaid(task, c, found):
            warnings.append(f"{c} 的规则内容和补充口径中没有看到这些登记过的条件：{'；'.join(left)}。漏了就写进去；已经换了说法写到的，写明是哪一句")
    for r, raws in quoted.items():
        if not raws:
            if r not in open_facts:
                errors.append(f"{r} 在代码登记表中没有依据；把它的条件、公式或赋值原文登记进去")
            continue
        if lost := [f for v in task.rule_entities(r)[0].values() for f in v if not any(plain(f) in x for x in raws)]:
            warnings.append(f"{r} 的关联实体写了 {'、'.join(lost)}，登记表的代码原文中没有")
    if lacking and re.search(r"(?<!未)(?<!没有)(?<!不能)(?<!没能)全部追到", task.chapters.get("05", "")):
        errors.append("05 章写了全部追到，但登记表中有缺来源的调用；写明断在哪里")
    return lacking


def check_facts(task: TaskDoc, fm: dict, body: str, conclusions: list[dict], reading: Reading, ledger_rows: list[dict], errors: list[str], warnings: list[str]) -> None:
    """Answers against the code that was read: per path, over the whole chain, and with the table really in the evidence."""
    facts = [c for c in conclusions if c["form"] == "fact"]
    paths = fm.get("paths") or []
    if paths and (not isinstance(paths, list) or len(paths) < 2):
        errors.append("文件头 paths 只在有两条以上处理路径时写，写成名称列表")
        paths = []
    for p in paths:
        errors += [f"必答项 {c} 没有回答处理路径“{p}”；每条路径各写一条，内容以“{p}：”开头"
                   for c in MUST_FACTS if not any(has_code({f["id"]}, c) and f["content"].startswith(f"{p}：") for f in facts)]
    entries = {s for found in reading.at.values() for s in found if s.name == reading.entry}
    started = [r for r in ledger_rows if r["类型"] == "调用" and "继续读：" in r["去向"] and any(s in entries for s in reading.at.get(r["id"], []))]
    if not paths and len(started) > 1:
        warnings.append(f"入口里有 {len(started)} 个继续读的调用；各自取数的，在文件头写 paths，必答项按路径各答一次")

    files = {Path(s.path[1]).name for s in reading.points}
    whole = "\n".join(reading.text[i] for i in reading.at)
    for c in conclusions:
        where = f"第 {c['line']} 行 {c['id']}"
        if any(re.fullmatch(r"(?:未|没有?)(?:检查|查)(?:过)?。?", x.strip()) for x in (c["content"], c["evidence"])):
            errors.append(f"{where}：没有检查不是答案；去查，或写“待核实”和缺什么")
        if c["state"] == "不适用" and not re.search(r"[\u4e00-\u9fff]", c["evidence"]):
            errors.append(f"{where}：不适用须写理由")
        code = c["id"].split("-")[0] if re.match(r"[A-Z]\d", c["id"]) else "-".join(c["id"].split("-")[:2])
        if c["state"] != "未发现" or not (code in MUST_FACTS + MUST_CHECKS or re.fullmatch(r"[BC]\d", code) or code in ("A3", "A5", "A6", "A7")):
            continue
        if "全部追踪方法" not in c["evidence"] and (lost := sorted(f for f in files if f not in c["evidence"])):
            errors.append(f"{where}：“未发现”须查过全部追踪方法，还缺 {'、'.join(lost[:4])}；查完写“查过全部追踪方法”")
        elif code in PROBES and (m := PROBES[code].search(whole)):
            warnings.append(f"{where}：写了未发现，读过的代码中却有“{m[0]}”，核对一次")

    said = lambda code: " ".join(f["content"] for f in facts if has_code({f["id"]}, code))
    raws = " ".join(r["代码原文"] for r in ledger_rows if r["类型"] == "条件")
    if (m := DB_TIME.search(raws)) and "数据库" not in said("SEL-TIME"):
        warnings.append(f"条件中用了 {m[0]}，是数据库执行时的时间，SEL-TIME 没有写到数据库时间")
    if m := re.findall(r"\b(?:nvl|coalesce|ifnull)\s*\([^()]*\)", raws, re.I):
        warnings.append(f"条件中有 {'、'.join(dict.fromkeys(m))}：为空时按默认值比较，核对 SEL-NULL 和规则的补充口径")

    # a table is read or written only where its name is seen
    tail = lambda t: t.removeprefix("object:").split(".")[-1].lower()
    for o in rows(task.fields, "dataOperations"):
        cited = {i for f in facts if f"dataOperations.{o['code']}" in split_list(f["at"]) and f["state"] == "已核实" for i in evidence_ids(f["evidence"])}
        texts = [reading.text[i].lower() for i in cited if i in reading.text]
        if texts and not any(re.search(rf"(?<!\w){re.escape(tail(o['表']))}(?!\w)", t) for t in texts):
            errors.append(f"dataOperations.{o['code']} 引用的证据中没有出现表名 {o['表']}；引用读写它的语句或声明表名的映射")
    ledger_free = "\n".join(l for l in section(body, RECORD_HEADINGS[2]).splitlines() if not CITED_ROW.match(l))
    known = {tail(t) for t in task.tables()} | set(re.findall(r"[a-z_]\w+", (task.part("10", "10.2") + ledger_free).lower()))
    errors += [f"{i} 的 SQL 用到表 {t}，08 章和 10.2 都没有登记；不需要登记的在第 3 节写明理由" for t, i in sorted(reading.tables().items()) if tail(t) not in known]
    calls = " ".join(m.lower() for i in reading.at for m in re.findall(r"\bcall\s+([\w.$]+)", reading.text[i], re.I))
    for r in task.relations:
        if r["关系类型"] == "CALLS" and "过程" in r["目标"] and reading.text:
            for name in re.findall(r"[A-Za-z_][\w.]*", r["目标"]):
                if name.lower() not in calls:
                    errors.append(f"10.1 的过程名 {name} 没有出现在调用语句中；写 call 后面的真实过程名，不写 DAO 方法名")


def check_task(task: TaskDoc, fm: dict, body: str, conclusions: list[dict], evidence: dict, repos: dict,
               errors: list[str], warnings: list[str]) -> list[dict]:
    """The task document against the standard, and the evidence file against the task document. Returns the rows of the ledger."""
    facts = [c for c in conclusions if c["form"] == "fact"]
    positions = task.positions()
    open_facts = {p: c["state"] for c in facts if c["state"] in ("待核实", "存在冲突") for p in split_list(c["at"])}
    found, warned, missing = task.check(set(open_facts))
    errors += [f"标准文档：{e}" for e in found]
    warnings += [f"标准文档：{w}" for w in warned]
    missing |= check_gaps(task, body, open_facts, fm, repos, errors)
    book = check_ledger(fm, body, repos)
    errors += book["errors"] + [f"没有登记：{describe(i, p)}" for i, p in book["missing"]]
    warnings += book["warnings"]
    missing |= check_basis(task, body, open_facts, book["rows"], (fm.get("run") or {}).get("sources") or {}, repos, errors, warnings)
    check_facts(task, fm, body, conclusions, book["reading"], book["rows"], errors, warnings)
    errors += check_human(record_path(task.path), fm, body, "\n".join(task.lines), positions, set(open_facts), book["rows"])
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
    for c in facts:
        if any(evidence.get(i, {}).get("role") == SIDE for i in evidence_ids(c["evidence"])) and re.match(r"STEP_|dataOperations|状态\.", c["at"]) \
                and all(evidence.get(i, {}).get("role") == SIDE for i in evidence_ids(c["evidence"])):
            errors.append(f"第 {c['line']} 行 {c['id']}：旁证不在调用链上，不能单独支持步骤、数据操作和状态变化")
    return book["rows"]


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
    errors += [f"文件头 run 缺少 {k}" for k in ("run_id", "inventory_fingerprint", "skill_version", "sources") if k not in run]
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
        for r in check_task(task, fm, body, conclusions, evidence, repos, errors, warnings):
            cited.update(evidence_ids(r["证据"] + "；" + r["含义来源"] + "；" + r["去向"]))
        route, versus = fm.get("route"), str(fm.get("route_vs_list") or "")
        if not isinstance(route, list) or not route or set(route) - ROUTES:
            errors.append(f"文件头 route 写实际的派活方式，列表，只能取 {'、'.join(sorted(ROUTES))}")
        if versus != "一致" and not re.match(r"不符：\S", versus):
            errors.append("文件头 route_vs_list 写“一致”或“不符：清单写的是什么、实际是什么”；不符的还要反馈")
        errors += [f"证据 {i} 的 role 只能是 {SIDE}，在调用链上的不写" for i, e in evidence.items() if e.get("role") not in (None, SIDE)]
    configured = {i for c in conclusions if "relatedConfigurations" in c["at"] for i in evidence_ids(c["evidence"])}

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

    stats = {"conclusions": len(conclusions), "evidence": len(evidence),
             "pending": sum(c["state"] == "待核实" for c in conclusions)}
    if not repos:
        warnings.append("未提供 --repos，未核对证据位置")
    warnings, unanswered = list(dict.fromkeys(warnings)), []
    if is_job:  # a warning is either acted on, and gone, or kept for a stated reason
        kept = {r["警告"] for _, r in table_rows(section(body, RECORD_HEADINGS[2]), KEPT_HEADER) if r["保留理由"]}
        unanswered = [w for w in dict.fromkeys(warnings) if w not in kept and not w.startswith(NO_KEEP)]
    return {"errors": errors, "warnings": warnings, "unanswered": unanswered, "stats": stats}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("doc")
    ap.add_argument("--repos", nargs="*", default=[], help="<来源名>=<本地路径>")
    a = ap.parse_args()
    report = validate(a.doc, parse_repo_args(a.repos))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(1 if report["errors"] or report.get("unanswered") else 0)


if __name__ == "__main__":
    main()
