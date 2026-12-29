#!/usr/bin/env python3
"""Check and render the task inventory. Record format: references/inventory-format.md.

Commands:
  check   --out DIR --repos name=path ...   run the closure checks, write _state/closure.yaml
                                            exit 0 范围内已闭合, 2 尚未闭合, 1 核验失败
  render  --out DIR                         write inventory.md, the working details, from the records and the last check
  publish --out DIR                         write Job.md, the task list that the extraction skill reads, and inventory.md;
                                            refuses while DIR holds files outside the layout, then empties _state/tmp/
  add-pending --out DIR --searched 说明     add a pending object for every reconcile record marked 文档提及，代码待匹配;
                                            after lookup.py: for every row without a task, --searched not needed, run again after changes
  hash    --repos name=path --file PATH [--lines A-B]
                                            content hash for an evidence entry
  import-platform --out DIR --csv FILE --material MAT-1 --url-col 列名 [--name-col 列名] [--app-col 列名]
                  [--keep-col 列名 ...]     keep plan id, expression, enabled, time zone … with the record
                                            add every row of a platform export to the reconcile records;
                                            only exact matches on 应用 + 注册名 + 分派参数 + 计划参数 are matched automatically;
                                            run it again with a newer file to renumber the rows and list those that are gone
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import yaml

from contract import (CODE_FILE, EVIDENCE_KINDS, HEAD_KEYS, INVENTORY, OBJECT_COLS, PURPOSES, QUESTION_COLS, SECTIONS, SHARED_TYPES, SOURCE_COLS, TIMINGS, TITLE,
                      TRIGGER_LABELS, TRIGGER_REF, TRIGGER_UNKNOWN, check_out, clear_tmp, content_hash, decode, digest, md_table, parse_job_md, parse_repo_args, part,
                      read_source, refuse_stray, snapshot, source_key, table_records, write_yaml)
from lookup import DISPATCHER, FOUND, MATERIAL, MODE, NO_ENTRY, NO_SOURCE, NOWHERE, SEVERAL, UNREAD, WITH_TASK, RESULTS as LOOKUP_RESULTS
from scan import rule_files, rules_digest

PLAN_TYPES = {"cron", "固定频率", "固定延迟", "指定时间", "业务日历", "其他", "未知"}
PLAN_SOURCES = {"仓内声明", "代码默认值", "平台导出", "数据库登记"}
PARAM_ROLES = {"已核实", "待判断"}
ROUTES = {"直接处理", "分发", "消息", "存储过程", "其他系统", "未核实"}
DISPOSITIONS = {"关联任务", "公共依据", "合并", "排除", "有安排但入口未核实", "待核实"}
VERDICTS = {"已对应", "文档提及，代码待匹配", "仅有聚合描述", "身份或粒度待统一", "版本不可直接比较", "名称或描述差异"}
WHEREABOUTS = {"清单漏记", "已停用", "技术任务未登记", "以别的入口登记", "触发方式不是定时", "暂不能判断"}
DEP_CLASSES = {"已知时钟", "已知与定时无关", "含义不明"}
NO_CODE = ("有安排但入口未核实", "待核实")
AGENT_CHECKS = ["机制检查", "关系展开", "独立漏项检查"]
RESULTS = {"通过", "不通过", "受阻", "未执行"}
CLOSED = ("范围内已闭合", "每行都有结果")  # the second for a run of lookup.py, which never claims to have found every task
NOT_IN_LOOKUP = ["时钟识别", "检索覆盖", "机制检查", "关系展开", "平台清单双向对账", "独立漏项检查"]
QUESTIONS = {DISPATCHER: "任务标识对应哪个处理程序，可查任务配置表或调度平台", SEVERAL: "是哪个仓或部署单元中的", NOWHERE: "代码在哪个仓；是否已改名、停用，或清单写错",
             NO_ENTRY: "代码入口是什么", UNREAD: "代码入口写的是什么"}
INTEGRITY = {"来源一致", "身份与证据", "记录一致"}  # failures here mean 核验失败


def load(out: str | Path) -> dict:
    p = Path(out) / "_state" / "inventory.yaml"
    if not p.exists():
        sys.exit(f"找不到 {p}")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def looked(out: Path, inv: dict) -> dict | None:
    """What lookup.py wrote, when this inventory follows a list kept by people."""
    p = out / "_state" / "lookup.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if inv.get("mode") == MODE and p.exists() else None


def check_rows(bad, inv: dict, found: dict, evidence: dict) -> None:
    """Every row of the list has one result, and nothing else is in the inventory."""
    tasks, pending = {t["id"]: t for t in inv.get("tasks") or []}, {p["id"] for p in inv.get("pending") or []}
    recs, name = {r.get("id"): r for r in inv.get("lookup") or []}, "逐行查找"
    if digest(found) != inv.get("searched"):
        bad(name, "lookup.yaml 与清单记录不是同一次查找的结果，重新运行 lookup.py")
    if set(recs) != {r["id"] for r in found["rows"]} or len(recs) != len(inv.get("lookup") or []):
        bad(name, "lookup 中的记录与清单的行不是一一对应，重新运行 lookup.py")
        return
    for r in found["rows"]:
        rec, who = recs[r["id"]], f"第 {r['row']} 行（{r['name'] or r['entry'] or r['url']}）"
        result, refs, here = rec.get("result"), rec.get("refs") or [], {(c["repo"], c["path"]) for c in r["candidates"]}
        if result not in LOOKUP_RESULTS:
            bad(name, f"{who} 没有结果，有 {len(r['candidates'])} 处候选待核实" if result is None else f"{who} 的结果非法：{result}")
            continue
        if not refs or set(refs) - (set(tasks) if result in WITH_TASK else pending):
            bad(name, f"{who} 的结果是“{result}”，refs 须写{'任务' if result in WITH_TASK else '待定对象'}编号" + ("" if result in WITH_TASK else "，运行 add-pending"))
            continue
        for t in [tasks[x] for x in refs] if result in WITH_TASK else []:
            at = {(t.get("repo"), t.get("entry_path"))} | {(evidence[e].get("source"), evidence[e].get("path")) for e in t.get("evidence") or [] if e in evidence}
            if not at & here and not rec.get("reason"):
                bad(name, f"{who} 对应 {t['id']}，但它的入口和证据都不在这一行的候选中；在 reason 写明为什么是它")
            if result == NO_SOURCE and not t.get("situation"):
                bad(name, f"{who} 缺过程源码，在 {t['id']} 的 situation 写明是哪个过程")
        if result in (DISPATCHER, SEVERAL) and not rec.get("reason"):
            bad(name, f"{who} 的结果是“{result}”，在 reason 写明" + ("找到哪个分发入口、按什么标识找过处理程序" if result == DISPATCHER else "为什么区分不开"))
        if result in (NOWHERE, NO_ENTRY, UNREAD) and here and not rec.get("reason"):
            bad(name, f"{who} 有 {len(here)} 处候选，结果却是“{result}”；在 reason 写明候选为什么都不是")
    used = {x for r in recs.values() for x in r.get("refs") or []}
    for i in sorted((set(tasks) | pending) - used):
        bad(name, f"{i} 没有对应清单中的任何一行；清单以外的任务不收入")


def text_map(v) -> dict[str, str]:
    return {str(k): str(x) for k, x in v.items()} if isinstance(v, dict) else {}


def task_key(t: dict) -> tuple:
    return (t.get("app"), t.get("entry"), tuple(sorted(text_map(t.get("dispatch")).items())))


def task_source_key(t: dict) -> str:
    """The name in the schedule configuration identifies a task; without one, the entry and what it is told to do."""
    if t.get("code"):
        return source_key(t.get("app"), t["code"], t.get("unit"))
    return source_key(t.get("app"), t.get("register") or t.get("entry"),
                      "&".join(f"{k}={v}" for k, v in sorted(text_map(t.get("dispatch")).items())), t.get("unit"))


def covers(rule: dict, h: dict) -> bool:
    return (rule.get("rule") in ("*", h["rule"]) and rule.get("source") in ("*", h["source"])
            and fnmatch(h["path"], str(rule.get("path"))))


def check_params(bad, who: str, field: str, v) -> None:
    if v is not None and not isinstance(v, dict):
        bad("身份与证据", f"{who} 的 {field} 须为键值对")
        return
    for k, x in (v or {}).items():
        if not isinstance(x, str):
            bad("身份与证据", f"{who} 的参数 {k} 须加引号写成字符串，避免 001 变成 1")


def check_plans(bad, t: dict, evidence_ids: set[str]) -> None:
    i, plans = t.get("id"), t.get("plans") or []
    for k, n in Counter(p.get("key") for p in plans).items():
        if not k or n > 1:
            bad("身份与证据", f"{i} 的计划标识缺失或重复：{k}")
    for p in plans:
        who = f"{i} 的计划 {p.get('key')}"
        if p.get("type") not in PLAN_TYPES:
            bad("身份与证据", f"{who} 类型非法：{p.get('type')}")
        if p.get("source") not in PLAN_SOURCES:
            bad("身份与证据", f"{who} 来源非法：{p.get('source')}")
        if p.get("type") != "未知" and not p.get("expression"):
            bad("身份与证据", f"{who} 缺少时间原文；不知道时间时类型写“未知”")
        if not p.get("description"):
            bad("身份与证据", f"{who} 缺少说明")
        if "enabled" in p and not isinstance(p["enabled"], bool):
            bad("身份与证据", f"{who} 的 enabled 只能是 true 或 false；不知道就不写")
        if p.get("source") in ("平台导出", "数据库登记") and not p.get("environment"):
            bad("身份与证据", f"{who} 取自{p['source']}，须写明环境，不清楚写“未注明”")
        if not p.get("evidence"):
            bad("身份与证据", f"{who} 没有证据")
        for e in p.get("evidence") or []:
            if e not in evidence_ids:
                bad("身份与证据", f"{who} 引用了不存在的证据 {e}")
        check_params(bad, who, "bindings", p.get("bindings"))
        both = set(text_map(p.get("bindings"))) & set(text_map(t.get("dispatch")))
        if both:
            bad("身份与证据", f"{who}：参数 {sorted(both)} 不能既决定做什么又只作计划参数")
    known = any(p.get("type") != "未知" for p in plans)
    if t.get("timing") == TIMINGS[0] and not known:
        bad("身份与证据", f"{i} 时间触发已核实，却没有任何已知时间的计划")
    if t.get("timing") == TIMINGS[1] and known:
        bad("身份与证据", f"{i} 已有已知时间的计划，定时依据不应写“时间未知”")
    if (t.get("dispatch") or any(p.get("bindings") for p in plans)) and not t.get("param_role"):
        bad("身份与证据", f"{i} 带参数，须写 param_role：参数作用读过代码写“已核实”，否则“待判断”")


def run_checks(out: Path, inv: dict, repos: dict) -> dict:
    state = out / "_state"
    problems: dict[str, list[str]] = {}
    results: dict[str, dict] = {}

    def bad(check: str, msg: str) -> None:
        problems.setdefault(check, []).append(msg)

    def ids(section: str) -> set[str]:
        got = [str(x.get("id")) for x in inv.get(section) or []]
        for i, n in Counter(got).items():
            if n > 1:
                bad("记录一致", f"{section} 编号重复：{i}")
            if i == "None":
                bad("记录一致", f"{section} 有记录缺编号")
        return set(got)

    tasks, findings = inv.get("tasks") or [], inv.get("findings") or []
    pending = inv.get("pending") or []
    task_ids, finding_ids, evidence_ids = ids("tasks"), ids("findings"), ids("evidence")
    pending_ids, retired_ids = ids("pending"), ids("retired")
    source_ids, material_ids, shared_ids = ids("sources"), ids("materials"), ids("shared_units")
    ids("gaps"), ids("reconcile")
    for s in inv.get("shared_units") or []:
        if s.get("type") not in SHARED_TYPES:
            bad("记录一致", f"共用说明 {s.get('id')} 类型非法：{s.get('type')}")
    for g in inv.get("gaps") or []:
        if not isinstance(g.get("affects_set"), bool) or not g.get("what"):
            bad("记录一致", f"缺口 {g.get('id')} 须写明 what 和 affects_set（true/false）")

    # sources
    found = looked(out, inv)
    if inv.get("mode") == MODE and not found:
        bad("记录一致", "找不到 _state/lookup.yaml，先运行 lookup.py")
    scan_file = state / "scan.yaml"
    scan = {"snapshots": found["snapshots"]} if found else yaml.safe_load(scan_file.read_text(encoding="utf-8")) if scan_file.exists() else {}
    snaps = scan.get("snapshots") or {}
    for s in inv.get("sources") or []:
        if snaps.get(s["id"]) != s.get("snapshot"):
            bad("来源一致", f"{s['id']}：清单快照 {s.get('snapshot')} 与扫描快照 {snaps.get(s['id'])} 不同")
        if s["id"] in repos:
            try:
                now = snapshot(repos[s["id"]][0])
                if now != s.get("snapshot"):
                    bad("来源一致", f"{s['id']}：代码仓当前是 {now}")
            except ValueError as e:
                bad("来源一致", str(e))
    for x in set(snaps) - source_ids:
        bad("来源一致", f"扫描过的 {x} 不在清单来源中")
    missing_repos = source_ids - set(repos)

    # objects without readable code
    for i in sorted((task_ids | pending_ids) & retired_ids) + sorted(task_ids & pending_ids):
        bad("身份与证据", f"{i} 重复使用：停用的编号不能再用，一个编号也不能既是任务又是待定对象")
    for i in sorted(task_ids | pending_ids):
        if not re.fullmatch(r"JOB-\d{4,}", i):
            bad("身份与证据", f"编号 {i} 应为 JOB-四位流水，如 JOB-0001")
    for p in pending:
        for k in ("name", "app", "key", "situation", "question", "at"):
            if not p.get(k):
                bad("身份与证据", f"待定对象 {p.get('id')} 缺少 {k}")
        for x in p.get("at") or []:
            if x.get("source") not in source_ids | material_ids or not x.get("locator"):
                bad("身份与证据", f"待定对象 {p.get('id')} 的位置须写已登记的来源和具体位置：{x}")
    keys = Counter([task_source_key(t) for t in tasks] + [source_key(p.get("app"), p.get("key")) for p in pending])
    for k, n in keys.items():
        if n > 1:
            bad("身份与证据", f"来源标识重复：{k}")

    # tasks and evidence
    if len({task_key(t) for t in tasks}) != len(tasks):
        dup = [k for k, n in Counter(map(task_key, tasks)).items() if n > 1]
        bad("身份与证据", f"“应用 + 入口 + 分派参数”重复：{dup}")
    for t in tasks:
        i = t.get("id")
        for k in ("name", "app", "repo", "entry", "entry_path", "target", "route", "purpose", "timing", "evidence"):
            if not t.get(k):
                bad("身份与证据", f"{i} 缺少 {k}")
        check_params(bad, str(i), "dispatch", t.get("dispatch"))
        check_plans(bad, t, evidence_ids)
        for k, allowed in (("purpose", PURPOSES), ("timing", TIMINGS), ("param_role", PARAM_ROLES), ("route", ROUTES)):
            for v in (t.get(k) if isinstance(t.get(k), list) else [t.get(k)]):
                if v and v not in allowed:
                    bad("身份与证据", f"{i} 的 {k} 取值非法：{v}")
        unclear = [x for x, yes in (("触发方式或时间", t.get("timing") != TIMINGS[0]), ("参数作用", t.get("param_role") == "待判断")) if yes]
        if unclear and not t.get("situation"):
            bad("身份与证据", f"{i} 的{'、'.join(unclear)}没有弄清，须在 situation 写明具体情况：看到了什么、查过哪里、缺什么")
        if t.get("repo") not in source_ids:
            bad("身份与证据", f"{i} 的 repo {t.get('repo')} 不在来源中")
        for e in t.get("evidence") or []:
            if e not in evidence_ids:
                bad("身份与证据", f"{i} 引用了不存在的证据 {e}")
        for s in t.get("shared_units") or []:
            if s not in shared_ids:
                bad("身份与证据", f"{i} 引用了不存在的共用说明 {s}")
    evidence_at = {e.get("id"): e for e in inv.get("evidence") or []}
    for t in tasks:
        cited = [evidence_at[e] for e in t.get("evidence") or [] if e in evidence_at]
        if cited and not any(e.get("source") == t.get("repo") and e.get("path") == t.get("entry_path") for e in cited):
            bad("身份与证据", f"{t.get('id')} 没有指向入口文件 {t.get('entry_path')} 的证据")
    for e in inv.get("evidence") or []:
        i, src = e.get("id"), e.get("source")
        for k in ("source", "path", "kind", "hash", "proves"):
            if not e.get(k):
                bad("身份与证据", f"证据 {i} 缺少 {k}")
        if e.get("kind") in ("登记", "配置") and not (e.get("symbol") or e.get("lines")):
            bad("身份与证据", f"证据 {i} 是{e['kind']}，须用 symbol 写配置项键，或写行号，否则下游无法定位")
        if e.get("kind") and e["kind"] not in EVIDENCE_KINDS:
            bad("身份与证据", f"证据 {i} 的 kind 取值非法：{e['kind']}")
        if src not in source_ids | material_ids:
            bad("身份与证据", f"证据 {i} 的来源 {src} 未登记")
        elif src in repos:
            text = read_source(repos[src][0], str(e.get("path")))
            if text is None:
                bad("身份与证据", f"证据 {i}：找不到 {src}:{e.get('path')}")
            elif content_hash(text, e.get("lines")) != e.get("hash"):
                bad("身份与证据", f"证据 {i}：hash 与内容不一致")
            elif e.get("symbol") and re.split(r"[#.]", str(e["symbol"]))[-1] not in text:
                bad("身份与证据", f"证据 {i}：文件中找不到 {e['symbol']}")
        else:
            missing_repos.add(str(src))

    # findings
    unresolved = []
    for f in findings:
        i, d = f.get("id"), f.get("disposition")
        if d not in DISPOSITIONS:
            bad("发现处置", f"{i} 处置非法或缺失：{d}")
        if not f.get("reason"):
            bad("发现处置", f"{i} 缺少理由")
        refs = f.get("refs") or []
        for r in refs:
            if r not in task_ids | finding_ids | shared_ids | pending_ids:
                bad("发现处置", f"{i} 指向不存在的 {r}")
        if d in ("关联任务", "合并") and not refs:
            bad("发现处置", f"{i} 处置为{d}，但没有写对应编号")
        if d in NO_CODE and not set(refs) & pending_ids:
            bad("发现处置", f"{i} 处置为{d}，须在 pending 中登记对象并写入 refs")
        if d in NO_CODE and f.get("affects_set") is not False:
            unresolved.append(i)
        for c in f.get("covers") or []:
            if not c.get("path") or str(c["path"]).strip("*/") == "" and c.get("rule") in (None, "*"):
                bad("发现处置", f"{i} 的 covers 范围过大，须限定规则或路径")

    # search coverage
    if found:
        check_rows(bad, inv, found, evidence_at)
        results["文件覆盖"] = {"note": "，".join(f"{k} {v}" for k, v in found["files"].items())}
    elif scan:
        files = [json.loads(x) for x in (state / "files.jsonl").read_text(encoding="utf-8").splitlines()]
        hits = [json.loads(x) for x in (state / "hits.jsonl").read_text(encoding="utf-8").splitlines()]
        direct = {h for f in findings for h in f.get("hits") or []}
        rules = [c for f in findings for c in f.get("covers") or []]
        for h in direct - {h["id"] for h in hits}:
            bad("发现处置", f"发现记录引用了不存在的命中 {h}（重新扫描后已消失）")
        todo = [h for h in hits if h["id"] not in direct and not any(covers(c, h) for c in rules)]
        for h in todo:
            name = {"BLOCKED": "文件覆盖"}.get(h["rule"], "独立漏项检查" if h["reverse"] else "检索覆盖")
            bad(name, f"{h['id']} {h['rule']} {h['source']}:{h['path']}:{h['line']} {h['text'][:80]}")
        try:
            if rules_digest(rule_files(scan.get("rule_paths") or [])) != scan.get("rule_files"):
                bad("检索覆盖", "扫描后规则文件有改动，须重新扫描")
        except OSError as e:
            bad("检索覆盖", f"读不到扫描时使用的规则文件：{e.filename}")
        deps = yaml.safe_load((state / "deps.yaml").read_text(encoding="utf-8")) or []
        for d in deps:
            if d.get("归类") not in DEP_CLASSES:
                bad("时钟识别", f"依赖未归类：{d['坐标']}")
            elif d["归类"] == "含义不明" and not d.get("依据"):
                bad("时钟识别", f"含义不明的依赖未写用法核查结果：{d['坐标']}")
        for s in source_ids - {c.get("repo") for c in inv.get("clocks") or []}:
            bad("时钟识别", f"{s} 没有时钟识别结论")
        results["文件覆盖"] = {"note": "，".join(f"{k} {v}" for k, v in Counter(f["check"] for f in files).items())}
        results["检索覆盖"] = {"note": f"命中 {len(hits)}，未处置 {len(todo)}"}
    else:
        for c in ("来源一致", "文件覆盖", "时钟识别", "检索覆盖"):
            results[c] = {"result": "未执行", "note": "没有扫描结果"}

    # reconciliation
    materials = inv.get("materials") or []
    recs = inv.get("reconcile") or []
    for r in recs:
        if r.get("verdict") not in VERDICTS:
            bad("原材料对账", f"{r.get('id')} 没有对账结论：{str(r.get('item'))[:80]}")
        if r.get("material") not in material_ids:
            bad("原材料对账", f"{r.get('id')} 的材料未登记")
        for x in r.get("refs") or []:
            if x not in task_ids | finding_ids | pending_ids:
                bad("原材料对账", f"{r.get('id')} 指向不存在的 {x}")
        if r.get("verdict") == "文档提及，代码待匹配" and not r.get("refs"):
            bad("原材料对账", f"{r.get('id')} 在代码中没有找到，须登记为待定对象（可用 add-pending）")
        if r.get("verdict") == "已对应" and not r.get("refs"):
            bad("原材料对账", f"{r.get('id')} 写已对应，但没有对应编号")
        if r.get("gone"):
            bad("原材料对账", f"{r.get('id')} 已不在最近导入的文件中：{str(r.get('item'))[:80]}；核实后删去这条记录")
    for m in materials:
        if m.get("kind") == "人工清单" and not (found and m["id"] == MATERIAL):
            bad("原材料对账", f"{m['id']} 是人工清单，不用于对账；要按它找任务，另用一个范围运行 lookup.py")
        if m.get("kind") in ("平台任务清单", "任务配置表", "存储过程源码") and not m.get("exported_at"):
            bad("原材料对账", f"{m['id']} 缺少导出日期")
        if m.get("kind") in ("平台任务清单", "挖掘反馈") and not any(r.get("material") == m["id"] for r in recs):
            bad("原材料对账", f"{m['id']} 没有逐项对账记录")
    if any(m.get("kind") == "平台任务清单" for m in materials):
        platform = {m["id"] for m in materials if m.get("kind") == "平台任务清单"}
        matched = {x for r in recs if r.get("material") in platform and r.get("verdict") in ("已对应", "名称或描述差异")
                   for x in r.get("refs") or []}
        only = {c.get("task"): c for c in inv.get("code_only") or []}
        for t in sorted(task_ids - matched):
            c = only.get(t)
            if not c:
                bad("平台清单双向对账", f"{t} 不在平台清单中，未说明去向")
            elif c.get("whereabouts") not in WHEREABOUTS:
                bad("平台清单双向对账", f"{t} 去向取值非法：{c.get('whereabouts')}")
            elif c["whereabouts"] != "暂不能判断" and not c.get("reason"):
                bad("平台清单双向对账", f"{t} 的去向缺少依据")
        for t in set(only) & matched:
            bad("平台清单双向对账", f"{t} 同时写成已对应和代码独有")
    else:
        results["平台清单双向对账"] = {"result": "不适用", "note": "未提供平台任务清单"}
    if not materials:
        results["原材料对账"] = {"result": "不适用", "note": "未提供材料"}
    elif found and not recs:
        results["原材料对账"] = {"result": "不适用", "note": "见逐行查找"}

    # checks only the agent can perform
    for name in AGENT_CHECKS:
        given = (inv.get("checks") or {}).get(name) or {}
        res = given.get("result", "未执行")
        if res not in RESULTS:
            bad("记录一致", f"checks.{name} 取值非法：{res}")
        if res == "通过" and not given.get("note"):
            bad("记录一致", f"checks.{name} 写通过，但没有说明查了什么")
        results[name] = {"result": res, "note": given.get("note", "")}

    order = ["来源一致", "文件覆盖", "时钟识别", "检索覆盖", "机制检查", "关系展开", "发现处置", "身份与证据",
             "原材料对账", "平台清单双向对账", "独立漏项检查", "记录一致"]
    if found:
        results |= {k: {"result": "不适用", "note": MODE} for k in NOT_IN_LOOKUP}
        order.insert(1, "逐行查找")
    final = {}
    for name in order:
        r = {"result": "通过", "note": "", **results.get(name, {})}
        if problems.get(name):
            r.update(result="不通过", problems=problems[name])
        final[name] = r
    if missing_repos and final["身份与证据"]["result"] == "通过":
        final["身份与证据"].update(result="未执行", note=f"未提供 {sorted(missing_repos)}，证据位置未核对")

    set_gaps = [g["id"] for g in inv.get("gaps") or [] if g.get("affects_set")]
    if any(final[n]["result"] == "不通过" for n in INTEGRITY):
        status = "核验失败"
    elif set_gaps or unresolved or any(r["result"] not in ("通过", "不适用") for r in final.values()):
        status = "尚未闭合"
    else:
        status = CLOSED[bool(found)]
    return {"status": status, "records": digest(inv), "checked_at": datetime.now().isoformat(timespec="seconds"),
            "gaps": set_gaps, "unresolved": unresolved, "checks": final}


def cell(v) -> str:
    if isinstance(v, dict):
        v = "，".join(f"{k}={x}" for k, x in v.items())
    elif isinstance(v, (list, tuple)):
        v = "，".join(map(str, v))
    return str("" if v is None else v).replace("|", "\\|").replace("\n", " ")


def table(header: list[str], rows: list[list]) -> list[str]:
    if not rows:
        return ["无", ""]
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *("| " + " | ".join(map(cell, r)) + " |" for r in rows), ""]


def plan_row(t: dict, p: dict) -> list:
    source = p.get("source", "") + ("（生效值未知）" if p.get("source") == "代码默认值" else "")
    enabled = {True: "已启用", False: "已停用"}.get(p.get("enabled"), "未知")
    return [t.get("id"), p.get("key"), p.get("type"), p.get("expression"), p.get("description"), p.get("timezone") or "未知",
            f"{source} {p.get('environment') or ''}".strip(), enabled, p.get("bindings") or "无", p.get("evidence")]


def task_row(t: dict) -> list:
    params = cell(t.get("dispatch") or "无") + ("（参数作用待判断）" if t.get("param_role") == "待判断" else "")
    entry = f"{t.get('entry_path')} {t.get('entry')}" + (f"；另有入口：{'，'.join(t['other_entries'])}" if t.get("other_entries") else "")
    return [t.get("id"), t.get("name"), f"{t.get('app')}/{t.get('repo')}", entry, params, t.get("target"), t.get("purpose"), t.get("timing"), t.get("evidence")]


def lookup_table(inv: dict, found: dict) -> list[str]:
    """Row by row: what was looked for, what came of it, and the clues where nothing did."""
    recs = {r["id"]: r for r in inv.get("lookup") or []}
    L = ["## 七、逐行查找结果", "", f"人工清单 {found['list']}，行号与表格软件显示的相同。全部候选见 `_state/lookup.yaml`。", ""]
    L += table(["结果", "行数"], list(Counter(r.get("result") or "待核实" for r in recs.values()).items()))
    L += table(["行号", "任务名称", "代码入口", "URL", "部署单元", "结果", "对应", "怎样查的", "说明和线索"],
               [[r["row"], r["name"], r["entry"], r["url"], r["unit"], recs.get(r["id"], {}).get("result") or "待核实", recs.get(r["id"], {}).get("refs"),
                 steps_said(r), "；".join(filter(None, [recs.get(r["id"], {}).get("reason"), *clues(r, found)]))] for r in found["rows"]])
    if found["history_unknown"]:
        L += [f"这些仓的提交历史查不全：{'、'.join(found['history_unknown'])}。", ""]
    return L


def steps_said(r: dict) -> str:
    return "，".join(f"{k} {'、'.join(v)}（{r['count'].get(k, 0)} 处）" for k, v in r["looked_for"].items()) + (f"，放宽后 {r['count']['放宽']} 处" if r["count"].get("放宽") else "")


def clues(r: dict, found: dict) -> list[str]:
    """Facts that help to tell why a row was not found; no cause is stated here."""
    out = []
    if r["unread"]:
        out.append(f"不认识的写法：{'、'.join(r['unread'])}")
    if r["differ"]:
        out.append("代码入口与 URL 指向不同的文件")
    if r["entry_missing"] and r["candidates"]:
        out.append("代码入口没有找到，只有 URL 对得上")
    if r["unit"] and (r["result"] or r["entry_missing"]):
        out.append(f"部署单元 {r['unit']} " + (f"出现在 {'、'.join(r['unit_seen'])}" if r["unit_seen"] else "在工作区里没有痕迹"))
    if "deleted" not in r:
        if r["result"] == NOWHERE or r["entry_missing"]:
            out.append("过程名没有查提交历史")
    else:
        out.append(f"历史中有同名文件：{'、'.join(r['deleted'])}" if r["deleted"] else "历史中没有同名文件" + ("（部分仓的历史查不全）" if found["history_unknown"] else ""))
        if r["near"]:
            out.append(f"拼写相近的类：{'、'.join(r['near'])}")
    return out


def render(out: Path, inv: dict, closure: dict) -> str:
    everything, findings = inv.get("tasks") or [], inv.get("findings") or []
    tasks = [t for t in everything if t.get("timing") not in (TRIGGER_UNKNOWN, TRIGGER_REF)]
    unsure = [t for t in everything if t.get("timing") in (TRIGGER_UNKNOWN, TRIGGER_REF)]
    stale = closure.get("records") != digest(inv)
    L = ["# 定时任务清单明细", "", "正式清单是 `Job.md`；这里是盘点过程的明细，供核对用。", ""]
    if stale:
        L += ["> **清单在最近一次检查后有改动，请重新运行检查。**", ""]
    L += [f"发现状态：**{closure.get('status', '未检查')}**。各任务是否已挖掘不在这里记录，见语义文档的索引。", ""]
    found = looked(out, inv)
    if found:
        L += [f"> **{MODE}，不是全部任务。** 清单以外的任务没有收入，逐行结果见第七部分。", ""]
    elif closure.get("status") not in CLOSED:
        L += ["> **清单不完整。** 缺口和未通过的检查见第六部分，不能称为已找全。", ""]
    timing = Counter(t.get("timing") for t in tasks)
    waiting = sum(f.get("disposition") == "有安排但入口未核实" for f in findings)
    L += table(["统计项", "数量"], [
        ["定时任务（主表行数）", len(tasks)], *[[f"其中：{k}", timing.get(k, 0)] for k in TIMINGS[:2]],
        ["参数作用待判断，任务数可能变化", sum(t.get("param_role") == "待判断" for t in tasks)],
        ["调度计划", sum(len(t.get("plans") or []) for t in tasks)],
        ["触发方式未知（不计入定时任务）", sum(t.get("timing") == TRIGGER_UNKNOWN for t in unsure)],
        ["被其他流程引用触发（不计入定时任务）", sum(t.get("timing") == TRIGGER_REF for t in unsure)],
        ["代码入口", len({(t.get('app'), t.get('entry')) for t in tasks})],
        ["实际处理位置", len({t.get('target') for t in tasks if t.get('route') != '未核实'})],
        *[[f"用途：{p}", sum(t.get("purpose") == p for t in tasks)] for p in PURPOSES],
        ["待定对象（没有代码可读，不在主表）", len(inv.get("pending") or [])],
        ["其中有安排但入口未核实的发现", waiting]])
    L += ["## 一、来源与范围", ""]
    L += table(["仓库编号", "应用", "名称", "位置", "快照", "查阅范围", "时钟识别结论"],
               [[s.get("id"), s.get("app"), s.get("name"), s.get("location"), s.get("snapshot"), s.get("scope"),
                 "；".join(f"{c.get('name')}（{c.get('status')}）" for c in inv.get("clocks") or [] if c.get("repo") == s.get("id"))]
                for s in inv.get("sources") or []])
    L += table(["材料编号", "类型", "位置", "导出日期", "对应代码版本", "使用方式"],
               [[m.get("id"), m.get("kind"), m.get("location"), m.get("exported_at"), m.get("version", "未知"), m.get("use")] for m in inv.get("materials") or []])
    L += ["## 二、任务主表", ""]
    header = ["任务编号", "名称线索", "应用及代码仓", "入口", "分派参数", "实际处理位置", "用途", "定时依据情况", "依据"]
    L += table(header, [task_row(t) for t in tasks])
    if unsure:
        L += ["触发方式未知或被引用触发，不计入定时任务，照常交付挖掘：", ""] + table(header, [task_row(t) for t in unsure])
    plans = [plan_row(t, p) for t in everything for p in t.get("plans") or []]
    if plans:
        L += ["调度计划：", ""]
        L += table(["任务编号", "计划标识", "类型", "时间原文", "说明", "时区", "来源与环境", "启用状态", "计划参数", "依据"], plans)
    if inv.get("pending"):
        L += ["待定对象，没有代码可读：", ""]
        L += table(["编号", "名称", "应用", "标识", "具体情况", "需要确认", "位置"],
                   [[p.get("id"), p.get("name"), p.get("app"), p.get("key"), p.get("situation"), p.get("question"),
                     "；".join(f"{x.get('source')}:{x.get('locator')}" for x in p.get("at") or [])] for p in inv["pending"]])
    if inv.get("retired"):
        L += table(["停用编号", "原因", "指向"], [[r.get("id"), r.get("reason"), r.get("to")] for r in inv["retired"]])
    L += ["## 三、发现与处置", "", "逐条命中见 `_state/hits.jsonl`。", ""]
    L += table(["发现编号", "来源位置", "发现方式", "处置", "对应", "理由及依据", "命中数"],
               [[f.get("id"), f.get("at"), f.get("how"), f.get("disposition"), f.get("refs"), f.get("reason"),
                 "；".join(([f"逐条 {len(f['hits'])}"] if f.get("hits") else []) + [f"{c.get('rule')} {c.get('source')}:{c.get('path')}" for c in f.get("covers") or []])]
                for f in findings])
    L += ["## 四、证据", ""]
    for e in inv.get("evidence") or []:
        L += [f"### {e.get('id')}", "", f"- 位置：{e.get('source')}:{e.get('path')}" + (f"#{e['symbol']}" if e.get("symbol") else "")
              + (f"，第 {e['lines']} 行" if e.get("lines") else ""), f"- 类型：{e.get('kind')}", f"- 证明：{e.get('proves')}"]
        if e.get("quote"):
            L += ["", "```text", str(e["quote"]).rstrip().replace("```", "'''"), "```"]
        L += [""]
    L += ["## 五、对账", ""]
    L += table(["对账编号", "材料", "原记录", "对应", "结论", "依据或缺口"],
               [[r.get("id"), r.get("material"), r.get("item"), r.get("refs"), r.get("verdict") or "待判断", r.get("reason")] for r in inv.get("reconcile") or []])
    if inv.get("code_only"):
        L += ["代码中有、平台清单中没有的任务：", ""]
        L += table(["任务编号", "去向", "依据"], [[c.get("task"), c.get("whereabouts"), c.get("reason")] for c in inv["code_only"]])
    L += ["## 六、覆盖与缺口", ""]
    L += table(["检查", "结果", "说明"], [[k, v["result"], v.get("note") or (f"{len(v['problems'])} 项，见 _state/closure.yaml" if v.get("problems") else "")]
                                      for k, v in (closure.get("checks") or {}).items()])
    L += table(["缺口编号", "缺什么", "是否影响任务集合", "影响范围", "需要什么"],
               [[g.get("id"), g.get("what"), "是" if g.get("affects_set") else "否", g.get("affects"), g.get("need")] for g in inv.get("gaps") or []])
    if found:
        L += lookup_table(inv, found)
    return "\n".join(L)


CLASS_NAME = re.compile(r"[a-z]\w*(\.\w+)+")  # a fully qualified class name identifies the job by itself


def platform_key(url: str) -> tuple[str, str, dict]:
    """'/APP/…/name?taskId=001' -> (last path segment, path, params); a class name stays whole."""
    u = urlsplit(url.strip())
    return u.path.rstrip("/").rsplit("/", 1)[-1], u.path, dict(parse_qsl(u.query, keep_blank_values=True))


def known_binding(t: dict, params: dict) -> bool:
    """The address parameters left after dispatch must be the ones recorded on one of the task's plans."""
    rest = {k: v for k, v in params.items() if k not in text_map(t.get("dispatch"))}
    plans = [text_map(p.get("bindings")) for p in t.get("plans") or []]
    return rest in plans or (not rest and not plans)


def renumber(inv: dict, material: str, moved: dict[int, int]) -> None:
    """Pending objects quote the rows they came from."""
    new = lambda m: f"第 {moved.get(int(m[1]), int(m[1]))} 行"
    for p in inv.get("pending") or []:
        for x in p.get("at") or []:
            if x.get("source") == material:
                x["locator"] = re.sub(r"第 (\d+) 行", new, str(x["locator"]))
        p["situation"] = re.sub(rf"(?<={re.escape(material)} )第 (\d+) 行", new, str(p.get("situation") or ""))


def import_platform(out: Path, inv: dict, a) -> None:
    rows = table_records(decode(Path(a.csv).read_bytes()))
    for col in filter(None, (a.url_col, a.name_col, a.app_col, *a.keep_col)):
        if rows and col not in rows[0]["cells"]:
            sys.exit(f"没有列“{col}”，现有列：{list(rows[0]['cells'])}")
    if a.material not in {m.get("id") for m in inv.get("materials") or []}:
        sys.exit(f"先在 materials 中登记 {a.material}")
    recs = inv.setdefault("reconcile", [])
    known = {r["source_row"]: r for r in recs if r.get("material") == a.material and r.get("source_row")}
    seen, moved, added, matched = set(), {}, 0, 0
    for x in rows:
        n, row = x["row"], x["cells"]
        url = (row.get(a.url_col) or "").strip()
        label = (row.get(a.name_col) or "").strip() if a.name_col else ""
        app = (row.get(a.app_col) or "").strip() if a.app_col else None
        row_id = "R-" + hashlib.sha1(f"{url}|{label}|{app}".encode()).hexdigest()[:10]
        if row_id in seen:
            continue
        seen.add(row_id)
        rec = known.get(row_id)
        if rec is None:
            rec = {"id": f"CMP-{a.material}-{row_id[2:]}", "material": a.material, "row": n, "source_row": row_id, "refs": [], "verdict": None, "reason": ""}
            recs.append(rec)
            added += 1
        elif rec.get("row") not in (None, n):
            moved[rec["row"]] = n
        rec.update(row=n, item=f"第 {n} 行 {label} {url}".strip())
        rec.pop("gone", None)
        if a.keep_col:
            rec["fields"] = {c: (row.get(c) or "").strip() for c in a.keep_col}
        if rec.get("verdict") or rec.get("refs"):
            continue  # judged before
        name, path, params = platform_key(url)
        called = lambda t: {str(v) for k in ("register", "entry") if (v := t.get(k))} | {str(t.get("register") or "").rsplit(".", 1)[-1]}  # a type written before the name is not part of it
        cands = [t for t in inv.get("tasks") or [] if url and name in called(t) and text_map(t.get("dispatch")).items() <= params.items()]
        exact = [t for t in cands if known_binding(t, params) and (t.get("app") == app if app is not None else f"/{t.get('app')}/" in path or CLASS_NAME.fullmatch(url))]
        ids = "，".join(t["id"] for t in cands)
        if len(exact) == 1:
            rec.update(refs=[exact[0]["id"]], verdict="已对应", reason="应用、注册名、分派参数和计划参数完全一致")
            matched += 1
        elif cands and not any(known_binding(t, params) for t in cands):
            rec["reason"] = f"入口对得上，但清单中没有这组计划参数：{ids}"
        elif len(cands) == 1:
            rec["reason"] = f"只有应用名写法不同，注册名和参数一致，核实是同一应用后写已对应：{ids}"
        elif cands:
            rec["reason"] = f"候选（须核实应用或参数）：{ids}"
    renumber(inv, a.material, moved)
    gone = [r for i, r in known.items() if i not in seen]
    for r in gone:
        r["gone"] = True
    write_yaml(out / "_state" / "inventory.yaml", inv)
    print(f"导入 {added} 行，自动对应 {matched} 行，其余 {sum(not r.get('verdict') for r in recs if r.get('material') == a.material)} 行待判断；行号按表头为第 1 行数，更新 {len(moved)} 行")
    if gone:
        print("不在这份文件中的旧记录：", *(r["item"] for r in gone), "核实后删去；改了名称或地址的，把原来的判断搬到新记录", sep="\n  ")


def add_pending(out: Path, inv: dict, searched: str) -> None:
    pending = inv.setdefault("pending", [])
    used = [int(m[1]) for k in ("tasks", "pending", "retired") for x in inv.get(k) or [] if (m := re.fullmatch(r"JOB-(\d+)", str(x.get("id"))))]
    apps = sorted({s.get("app") for s in inv.get("sources") or []})
    kinds = {m.get("id"): m.get("kind") for m in inv.get("materials") or []}
    n, added = max(used, default=0), 0
    for r in inv.get("reconcile") or []:
        if r.get("verdict") != "文档提及，代码待匹配" or r.get("refs"):
            continue
        at = f"第 {r['row']} 行" if r.get("row") else str(r.get("item"))
        label = re.sub(r"^第 \d+ 行 ", "", str(r.get("item")))
        key = label.split(" ")[-1] if "/" in label.split(" ")[-1] else label  # the address survives a rename
        same = next((p for p in pending if p.get("key") == key), None)
        if same:
            same["at"].append({"source": r.get("material"), "locator": at})
            r["refs"] = [same["id"]]
            continue
        n, added = n + 1, added + 1
        pid = f"JOB-{n:04d}"
        pending.append({"id": pid, "name": label.split(" ")[0], "app": apps[0] if len(apps) == 1 else "待核实", "key": key,
                        "situation": f"{kinds.get(r.get('material'))} {r.get('material')} {at}登记为“{label}”，代码中没有找到入口。{searched}",
                        "question": "是否已停用；没有停用的话，代码在哪个仓", "at": [{"source": r.get("material"), "locator": at}]})
        r["refs"] = [pid]
    write_yaml(out / "_state" / "inventory.yaml", inv)
    print(f"登记 {added} 个待定对象")


def add_not_found(out: Path, inv: dict) -> None:
    """One pending object per row without a task, worded from what lookup.py recorded. Written anew each time; numbers stay."""
    found = looked(out, inv)
    recs = {r["id"]: r for r in inv.get("lookup") or []}
    if not found or set(recs) != {r["id"] for r in found["rows"]}:
        sys.exit("先运行 lookup.py")
    kept = {p["key"]: p for p in inv.get("pending") or []}
    used = [int(m[1]) for k in ("tasks", "pending", "retired") for x in inv.get(k) or [] if (m := re.fullmatch(r"JOB-(\d+)", str(x.get("id"))))]
    n, made, waiting = max(used, default=0), {}, 0
    for r in found["rows"]:
        rec = recs[r["id"]]
        if rec.get("result") not in LOOKUP_RESULTS or rec["result"] in WITH_TASK:
            waiting += rec.get("result") not in LOOKUP_RESULTS
            continue
        said = "，".join(f"{k}“{' '.join(v.split())}”" for k, v in (("代码入口", r["entry"]), ("URL", r["url"]), ("部署单元", r["unit"])) if v.strip()) or "没有写代码入口和 URL"
        places = [f"{c['repo']}:{c['path']}:{c['line']}" for c in r["candidates"]]
        text = "。".join(filter(None, [f"人工清单登记：{said}", f"结果：{rec['result']}", rec.get("reason"), f"在 {len(found['snapshots'])} 个代码仓中查过：{steps_said(r)}" if r["looked_for"] else "",
                                     f"没有查的仓：{'、'.join(found['excluded'])}" if found["excluded"] else "", f"候选：{'、'.join(places[:10])}" + (f" 等 {len(places)} 处" if len(places) > 10 else "") if places else "", *clues(r, found)]))
        key = " ".join((r["url"] or r["entry"] or r["name"] or r["id"]).split())
        if key in made and made[key]["situation"] != text:  # same address, another entry
            key = " ".join(f"{key} {r['entry']} {r['name']}".split())
        at = {"source": MATERIAL, "locator": f"第 {r['row']} 行"}
        if key in made:
            made[key]["at"].append(at)
        else:
            old = kept.get(key)
            n += not old
            made[key] = {"id": old["id"] if old else f"JOB-{n:04d}", "name": rec["name"], "app": r["unit"] or "待核实", "key": key, "situation": text, "question": QUESTIONS[rec["result"]], "at": [at]}
        rec["refs"] = [made[key]["id"]]
    inv["pending"] = list(made.values())
    write_yaml(out / "_state" / "inventory.yaml", inv)
    print(f"待定对象 {len(made)} 个" + (f"；还有 {waiting} 行没有结果" if waiting else ""))


def job_md(inv: dict, closure: dict, previous: list[dict]) -> str:
    """The task list in the common list format. Counts are mentions of a task by a source, not text hits."""
    tasks, pending = inv.get("tasks") or [], inv.get("pending") or []
    sources, materials = inv.get("sources") or [], inv.get("materials") or []
    findings = {f.get("id"): f for f in inv.get("findings") or []}
    lookup = inv.get("mode") == MODE
    recs = [*(inv.get("reconcile") or []), *({**r, "material": MATERIAL, "verdict": r.get("result")} for r in (inv.get("lookup") or [] if lookup else []))]
    evidence = {e.get("id"): e for e in inv.get("evidence") or []}
    objects = {x["id"] for x in tasks + pending}
    check = {x["id"]: f"S{n:02d}" for n, x in enumerate(sources + materials, 1)}

    # which sources reported which object
    rows: dict[str, list] = {}
    result: dict[str, str] = {}  # of the search for a row of the list, where it says more than 纳入
    invalid = sum(f.get("disposition") == "排除" for f in findings.values())
    for r in recs:
        if r.get("gone"):
            continue
        got = {y for x in r.get("refs") or [] for y in ([x] if x in objects else findings.get(x, {}).get("refs") or []) if y in objects}
        invalid += not got
        for x in got:
            rows.setdefault(x, []).append((r["material"], f"第 {r['row']} 行" if r.get("row") else part(r.get("item"))))
            if lookup and r["material"] == MATERIAL and r["verdict"] != FOUND:
                result[x] = r["verdict"]
    mentions = Counter()
    objects_rows = []
    questions = [(p["id"], p["question"]) for p in pending] + [(t["id"], t["question"]) for t in tasks if t.get("question")]
    asked = {i: f"Q{n}" for n, (i, _) in enumerate(questions, 1)}

    def add(o: dict, key: str, places: list, choice: str, note: dict) -> None:
        listed = {s for s, _ in rows.get(o["id"], [])}
        places = list(dict.fromkeys(places + rows.get(o["id"], [])))
        for s in {s for s, _ in places} - listed:
            mentions[s] += 1
        for s, _ in rows.get(o["id"], []):
            mentions[s] += 1
        objects_rows.append([o["id"], "Job", o["name"], o["app"] + (f"/{o['module']}" if o.get("module") else ""), key,
                             "；".join(f"{check[s]}@{part(at)}" for s, at in places), choice,
                             "；".join(f"{k}={part(v)}" for k, v in note.items() if v)])

    for t in tasks:
        cited = [evidence[e] for e in dict.fromkeys([*(t.get("evidence") or []), *(e for p in t.get("plans") or [] for e in p.get("evidence") or [])])]
        config, places = [], [(t["repo"], f"{t['entry_path']}#{t['entry']}")]
        for e in cited:
            if (e["source"], e["path"], e.get("symbol")) != (t["repo"], t["entry_path"], t["entry"]):
                anchor = e.get("symbol") or (f"L{e['lines']}" if e.get("lines") else "")
                first = e["kind"] in ("登记", "配置", "平台导出") and not CODE_FILE.search(e["path"]) and CODE_FILE.search(t["entry_path"])
                (config if first else places).append((e["source"], e["path"] + (f"#{anchor}" if anchor else "")))
        route = t["route"] if isinstance(t["route"], list) else [t["route"]]
        shared = {s["id"]: s["type"] for s in inv.get("shared_units") or []}
        add(t, task_source_key(t), config + places, "纳入", {
            "用途": t["purpose"], "触发方式": TRIGGER_LABELS[t["timing"]], "名称来源": "" if re.search(r"[\u4e00-\u9fff]", t["name"]) else "只有技术名",
            "其他任务名": "，".join(t.get("other_codes") or []),
            "参数作用": "待判断" if t.get("param_role") == "待判断" else "", "情况": t.get("situation"), "处理位置": t["target"], "派活方式": "，".join(route),
            "其他入口": "，".join(t.get("other_entries") or []), "共用": "，".join(f"{shared[s]}/{s}" for s in t.get("shared_units") or []),
            "待决问题": asked.get(t["id"]), "查找结果": result.get(t["id"])})
    for p in pending:
        add(p, source_key(p["app"], p["key"]), [(x["source"], x["locator"]) for x in p["at"]], "待定",
            {"implStatus": "待补充", "查找结果": result.get(p["id"]), "情况": p["situation"], "待决问题": asked[p["id"]]})
    # a retired task keeps its row as 排除, so that its number can still be looked up
    retired = {str(r.get("id")): r for r in inv.get("retired") or []}
    kept = [o for o in previous if o["id"] in retired]
    for o in kept:
        r = retired[o["id"]]
        at = [f"{check[e['source']]}@{part(e['path'] + ('#' + e['anchor'] if e['anchor'] else ''))}" for e in o["evidence"] if e["source"] in check]
        note = {"原因": r.get("reason"), "指向": "，".join(r.get("to") or [])}
        objects_rows.append([o["id"], "Job", o["name"], o["scope"], o["key"], "；".join(at), "排除", "；".join(f"{k}={part(v)}" for k, v in note.items() if v)])
    objects_rows.sort(key=lambda r: r[0])

    closed = closure["status"] in CLOSED
    failing = "，".join(f"{k}{v['result']}" for k, v in closure["checks"].items() if v["result"] not in ("通过", "不适用"))
    waiting = {r["material"] for r in recs if not r.get("verdict")}
    S = []
    for s in sources:
        text = f"命中 {mentions[s['id']]} 个任务" if mentions[s["id"]] else "未发现候选"
        if not closed:
            text += f"；清单尚未闭合：{failing or '有未解决的缺口，见待澄清项'}"
        S.append([check[s["id"]], f"{s['id']}（基线 {s['snapshot']}）", "已完成" if closed else "部分完成", text])
    for m in materials:
        S.append([check[m["id"]], f"{m['id']} {m['kind']}（{m.get('exported_at') or '日期未知'} 取得）", "部分完成" if m["id"] in waiting else "已完成",
                  (f"命中 {mentions[m['id']]} 条" if mentions[m["id"]] else "未发现候选") + ("；有记录没有结论" if m["id"] in waiting else "")])
    Q = [list(q) for q in questions]
    if not lookup and not any(m.get("kind") == "平台任务清单" for m in materials):
        S.append([f"S{len(S) + 1:02d}", "调度平台任务清单", "未执行", f"没有取得调度平台的导出，不能反向核对代码中漏掉的任务，见问题 Q{len(Q) + 1}"])
        Q.append([S[-1][0], "能否取得调度平台的任务清单导出"])
    Q += [[g.get("affects") or "整个清单", f"{g['what']}" + (f"；需要：{g['need']}" if g.get("need") else "")] for g in inv.get("gaps") or []]
    raw, cand = sum(mentions.values()) + invalid + len(kept), len(objects_rows)
    head = ["Job（定时任务）", f"{MODE}（{next(m['location'] for m in materials if m['id'] == MATERIAL)}，{len(inv['lookup'])} 行），不是全部任务" if lookup else "；".join(dict.fromkeys(str(s["app"]) for s in sources)),
            f"{len(S)} 项：" + "、".join(f"{x[0]}（{x[2]}）" for x in S),
            f"原始命中 {raw} = 候选 {cand} + 去重合并 {raw - cand - invalid} + 无效剔除 {invalid}（按来源报出的任务计，不是文本命中数" + (f"；含沿用上一版的停用任务 {len(kept)} 个" if kept else "") + "）",
            f"候选 {cand} = 纳入 {len(tasks)} + 排除 {len(kept)} + 待定 {len(pending)}"]
    L = [TITLE, "", *md_table(["项", "值"], list(zip(HEAD_KEYS, head))), "", SECTIONS[0], "", *md_table(SOURCE_COLS, S), "",
         SECTIONS[1], "", *md_table(OBJECT_COLS, objects_rows), "", SECTIONS[2], "",
         *md_table(QUESTION_COLS, [[f"Q{n}", *q, "待处理"] for n, q in enumerate(Q, 1)] or [["—"] * 4])]
    return "\n".join(L) + "\n"


def publish(out: Path, inv: dict, closure: dict) -> None:
    if closure.get("records") != digest(inv):
        sys.exit("清单没有检查过，或检查后又有改动：先运行 check")
    if closure["status"] == "核验失败":
        sys.exit("清单核验失败，修复前不能发布")
    if rows := closure["checks"].get("逐行查找", {}).get("problems"):
        sys.exit("逐行查找没有完成，没有发布：\n  " + "\n  ".join(rows[:20]))
    target = out / "Job.md"
    previous = parse_job_md(target.read_text(encoding="utf-8"))[0]["objects"] if target.exists() else []
    text = job_md(inv, closure, previous)
    data, notes = parse_job_md(text)  # the reader's own parser is the last check before anything is written
    now = {o["key"]: o["id"] for o in data["objects"]}
    entries = {t["id"]: (t["repo"], t["entry_path"], t["entry"]) for t in inv.get("tasks") or []}
    notes += [f"{o['id']} 的入口会被读成 {o['entry_path']}#{o['entry']}，与记录不符，请调整证据" for o in data["objects"]
              if o["id"] in entries and (o["repo"], o["entry_path"], o["entry"]) != entries[o["id"]]]
    if previous:
        gone = set(now.values())
        for o in previous:
            if now.get(o["key"], o["id"]) != o["id"]:
                notes.append(f"{o['key']} 上一版编号是 {o['id']}，须沿用")
            elif o["id"] not in gone:
                notes.append(f"{o['id']} 上一版有、这次没有：代码中找不到了就登记为待定对象，已拆分、归并或确认停用的写入 retired")
    if notes:
        sys.exit("Job.md 自检未通过，没有写出：\n  " + "\n  ".join(notes))
    tmp = out / f"Job.md.{os.getpid()}.writing"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    unsure = sum(o["timing"] == TRIGGER_UNKNOWN for o in data["objects"] if o["choice"] == "纳入")
    print(f"已写出 {target}（{closure['status']}）：{data['head']['对象统计']}；纳入中触发方式未知 {unsure} 个")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "render", "publish", "import-platform", "add-pending", "hash"])
    ap.add_argument("--out")
    ap.add_argument("--repos", nargs="*", default=[])
    ap.add_argument("--csv")
    ap.add_argument("--material")
    ap.add_argument("--searched")
    ap.add_argument("--url-col")
    ap.add_argument("--name-col")
    ap.add_argument("--app-col")
    ap.add_argument("--keep-col", nargs="*", default=[])
    ap.add_argument("--file")
    ap.add_argument("--lines")
    a = ap.parse_args()
    if a.cmd == "hash":
        if len(a.repos) != 1 or not a.file:
            ap.error("hash 需要一个 --repos 和 --file")
        text = read_source(next(iter(parse_repo_args(a.repos).values()))[0], a.file)
        sys.exit(f"找不到 {a.file}") if text is None else print(content_hash(text, a.lines))
        return
    if not a.out:
        ap.error("需要 --out")
    out = check_out(a.out, INVENTORY, parse_repo_args(a.repos))
    inv = load(out)
    cf = out / "_state" / "closure.yaml"

    if a.cmd == "import-platform":
        if not (a.csv and a.material and a.url_col):
            ap.error("import-platform 需要 --csv、--material、--url-col")
        import_platform(out, inv, a)
    elif a.cmd == "add-pending":
        if inv.get("mode") == MODE:
            add_not_found(out, inv)
            return
        if not a.searched:
            ap.error("add-pending 需要 --searched，写明查过哪些仓、怎么查的")
        add_pending(out, inv, a.searched)
    elif a.cmd == "check":
        closure = run_checks(out, inv, parse_repo_args(a.repos) or ({s["id"]: (s["location"], None) for s in inv["sources"]} if inv.get("mode") == MODE else {}))
        write_yaml(cf, closure)
        for name, r in closure["checks"].items():
            print(f"{r['result']}\t{name}\t{r.get('note', '')}")
            for p in (r.get("problems") or [])[:10]:
                print(f"\t- {p}")
            if len(r.get("problems") or []) > 10:
                print(f"\t…共 {len(r['problems'])} 项，见 {cf}")
        print(f"状态：{closure['status']}")
        sys.exit({"尚未闭合": 2, "核验失败": 1}.get(closure["status"], 0))
    else:
        closure = yaml.safe_load(cf.read_text(encoding="utf-8")) if cf.exists() else {}
        if a.cmd == "publish":
            refuse_stray(out, INVENTORY)
            publish(out, inv, closure)
            clear_tmp(out)
        (out / "inventory.md").write_text(render(out, inv, closure).rstrip("\n") + "\n", encoding="utf-8")
        print(f"inventory.md：任务 {len(inv.get('tasks') or [])} 个")


if __name__ == "__main__":
    main()
