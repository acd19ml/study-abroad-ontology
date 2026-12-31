#!/usr/bin/env python3
"""Turn a 1.x task document (jobs/S2A-TASK-*.md) and its evidence file into a V2 draft: a carrier and an evidence file.

Usage:
  python convert_v1.py <旧文档.md> --code <任务编码> --out <草稿目录> [--evidence <旧证据文件.md>]
The evidence file defaults to ../evidence/<同名>. Existing drafts are not overwritten.

Only moves what is written: chapters are found by title, because 1.x numbered them in two ways, and version numbers are
ignored. What V2 asks for and the old pair does not say becomes 〈待补：…〉, which validate_doc.py refuses, and what has no
place in V2 is kept in the evidence file under “转换留存”. Reads no code and changes no conclusion.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from common import CHECK_HEADER, FACT_HEADER, GAP_HEADER, LEDGER_HEADER, RECORD_HEADINGS, evidence_ids, read_doc, section, split_list, table_rows, write_doc
from contract import md_table, split_row
from standard import CATEGORIES, CHAIN, ENTRY, GUIDE, LOCATION, NONE, RELATION_TYPES, RELATIONS, RERUN_POINTS, SIZE, UNKNOWN, file_name

PLATFORM = "平台导出"  # no longer evidence, see V2
EMPTY = {"", "（空）", "—", "-", "无"}
ACTIONS = {"READ": "读", "INSERT": "写", "UPDATE": "写", "DELETE": "删"}
PLAN = {"scheduleType": "类型", "scheduleExpression": "计划表达式", "timeZone": "说明", "configurationSource": "配置来源", "enabled": "启用状态", "parameterBindings": "绑定参数"}
FIELDS = {"code": "2.1.任务编码", "name": "2.1.中文名称", "nameEn": "2.1.英文名称", "aliases": "2.1.别名", "tags": "2.1.标签", "description": "2.2",
          "applicationCode": "2.1.所属应用", "category": "2.1.任务类型", "carrier": "2.1.载体", "switchConfig": "3.3"}
GONE = ("businessObject", "productCode", "taskType", "in_use")  # V2 has no such field
# a chapter by its title -> where its content went; parts of 业务处理逻辑 are told apart by 一 to 六
CHAPTERS = {"业务描述": "2.2", "基本信息": "2.1", "代码架构": "架构", "调度规格": "2.3", "任务参数": "2.4", "数据操作": "5", "业务规则": "3.1", "核心实体": "3.2", "关联配置": "3.3", "证据与待核": "附录 B"}
PARTS = {"一": "4.1", "二": "4.1", "三": "4.2", "四": "4.2", "五": "6", "六": "4.1"}
RERUN_IDS = dict(zip(("RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"), RERUN_POINTS))
CHECK_ID = re.compile(r"(?:[A-I]\d|ENG-)")


def todo(what: str) -> str:
    return f"〈待补：{what}〉"


def plain(x: str) -> str:
    return x.replace("`", "").strip()


def full(x: str) -> str:
    """A sentence, so that pieces can be joined."""
    x = " ".join(x.split())
    return x if not x or x[-1] in "。！？；：〉" else x + "。"


def tables(text: str) -> list[tuple[list[str], list[dict]]]:
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|[\s:|-]+\|?", lines[i + 1].strip()):
            head, rows, i = split_row(lines[i]), [], i + 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(dict(zip(head, (split_row(lines[i]) + [""] * len(head))[:len(head)])))
                i += 1
            out.append((head, rows))
        else:
            i += 1
    return out


def rows(text: str, *columns: str) -> list[dict]:
    return next((r for head, r in tables(text) if set(columns) <= set(head)), [])


def said(text: str) -> dict[str, str]:
    """**要点**　内容 -> {要点: 内容}, tables included as written"""
    return {m[1].strip(): m[2].strip() for m in re.finditer(r"^\*\*([^*\n]+)\*\*(.*?)(?=^\*\*[^*\n]+\*\*|^#{1,6} |\Z)", text, re.M | re.S)}


def prose(text: str) -> str:
    return "\n".join(l for l in re.sub(r"```.*?```", "", text, flags=re.S).splitlines() if l.strip() and not l.startswith(("|", "#", "**", "- "))).strip()


class Old:
    """A 1.x document by titles, never by chapter numbers."""

    def __init__(self, text: str):
        self.title = (re.search(r"^# (.+)", text, re.M) or [0, ""])[1].strip()
        self.heads = [(len(m[1]), m[2].strip(), m.start(), m.end()) for m in re.finditer(r"^(#{1,6}) (.+)$", re.sub(r"```.*?```", lambda x: re.sub(r"[^\n]", " ", x[0]), text, flags=re.S), re.M)]
        self.text, self.used = text, set()

    @staticmethod
    def bare(title: str) -> str:
        return re.split(r"\s*·\s*", re.sub(r"^(?:\d+(?:\.\d+)*|[一二三四五六七八九十]+、)\s*", "", title))[0].strip()

    def get(self, title: str, level: int | None = None) -> str:
        for n, (depth, name, _, end) in enumerate(self.heads):
            if self.bare(name) == title and level in (None, depth):
                self.used.add(n)
                stop = next((s for d, _, s, _ in self.heads[n + 1:] if d <= depth), len(self.text))
                return self.text[end:stop]
        return ""

    def items(self, text: str) -> list[tuple[str, str, str]]:
        """【编码】名称 sections -> [(code, name, body)]"""
        return [(m[1].strip(), m[2].strip(), m[3]) for m in re.finditer(r"^#{4,5} 【([^】\n]+)】([^\n]*)\n(.*?)(?=^#{1,5} |\Z)", text, re.M | re.S)]

    def chapter(self, number: str) -> str:
        """The title behind a chapter number in this very document."""
        return next((self.bare(t) for _, t, _, _ in self.heads if re.match(rf"{re.escape(number)}(?![\d.])", t)), "")


class Converter:
    def __init__(self, doc: Path, record: Path, code: str, scope: str):
        self.old, self.code, self.scope = Old(doc.read_text(encoding="utf-8")), code, scope
        self.fm, self.body = read_doc(record)
        if not self.fm:
            sys.exit(f"{record} 没有文件头")
        self.facts = [r for _, r in table_rows(self.body, FACT_HEADER)]
        self.kept, self.fresh, self.gaps, self.unasked, self.unscoped = [], [], [], [], False
        self.asked = [r["待核项"].replace("：", "，") for r in rows(self.old.get("证据与待核"), "待核项")]
        self.evidence = {str(e.get("id")): e for e in self.fm.get("evidence") or []}
        self.dropped = {i for i, e in self.evidence.items() if e.get("kind") == PLATFORM}
        self.basic = {k: r for r in (r for _, t in tables(self.old.get("基本信息")) for r in t) if (k := r.get("字段"))}
        self.logic = self.old.get("业务处理逻辑", 2)
        self.steps = rows(self.old.get("业务处理逻辑", 3) or self.logic, "步骤", "名称")
        self.number = {r["步骤"]: str(n) for n, r in enumerate(self.steps, 1)}
        self.rules = self.old.items(self.logic)
        self.rules = [(c, n, b) for c, n, b in self.rules if c.startswith("RULE_")]
        self.configs = {plain(r["配置键"]): r for r in rows(self.old.get("关联配置"), "配置键")}
        self.plans, self.blank, self.limits = [], set(), []
        self.notes: dict[str, list[str]] = {n: [] for n in self.number.values()}

    def keep(self, what: str, text: str) -> None:
        if text.strip():
            self.kept.append(f"{what}：{' '.join(text.split())}")

    # ---------- words that point elsewhere ----------

    def words(self, text: str) -> str:
        """Chapter numbers, steps and the old code, wherever they are written in a sentence."""
        def chapter(m):
            title = self.old.chapter(m[1])
            return PARTS.get(m[2] or "", "4.1") if title == "业务处理逻辑" else CHAPTERS.get(title, m[0])

        def small(m):
            return "见" + m[1] + CHAPTERS.get(self.old.chapter(m[2]), m[2])
        text = re.sub(r"(?<!\d)(\d\d)\s*章\s*([一二三四五六])?", chapter, text)
        text = re.sub(r"见(\s*)(\d+\.\d)(?![\d.])", small, text)
        text = re.sub(r"STEP_\d+", lambda m: f"步骤 {self.number[m[0]]}" if m[0] in self.number else m[0], text)
        return text.replace(str(self.fm.get("code") or "\0"), self.code)

    def at(self, position: str, fact: str = "") -> str | None:
        """An old position in the new wording; None when V2 has no place for it, unchanged when it is not understood."""
        p = position.strip().replace("`", "")
        if p in FIELDS:
            return (f"3.3.{self.switch}" if self.switch else "3.3") if p == "switchConfig" else FIELDS[p]
        if p in GONE:
            return None
        if p.startswith(("OP_", "ISSUE_")):  # written without the field it belongs to
            return self.moved.get(p) or ("5." if p.startswith("OP_") else "6.") + p
        if p in self.number:
            return f"4.2.{self.number[p]}"
        if p.startswith("RULE_"):
            return f"3.1.{p}"
        if m := re.fullmatch(r"状态(?:\.(.+))?", p):
            return self.states.get((m[1] or "").replace(" ", ""), "4.2")
        if m := re.fullmatch(r"重跑(?:\.(.+))?", p):
            q = m[1] or next((q for i, q in RERUN_IDS.items() if fact.startswith(i)), "")
            return f"6.{q}" if q else "；".join(f"6.{q}" for q in RERUN_POINTS)
        if m := re.fullmatch(r"(?:关系|10\.1)(?:\.([A-Z_]+)\.(.+))?", p):
            return f"关系.{m[1]}.{m[2]}" if m[1] in RELATION_TYPES else f"3.2.{self.table_of(m[2])}" if m[1] and self.table_of(m[2]) else "关系"
        if m := re.fullmatch(r"(\d\d)\s*章\s*([一二三四五六])?.*", p):
            return PARTS.get(m[2] or "", "4.1") if (t := self.old.chapter(m[1])) == "业务处理逻辑" else CHAPTERS.get(t, p)
        key, _, rest = p.partition(".")
        if key == "scheduling":
            plan = next((k for k in self.blank | {r[0] for r in self.plans} if rest == k or rest.startswith(k + ".")), None)
            tail = PLAN.get(rest[len(plan) + 1:] if plan else rest, "")
            if plan is None and not self.nothing_planned:
                return "2.3"
            return ".".join(x for x in ("2.3", UNKNOWN if plan in self.blank or plan is None else plan, tail) if x)
        if key == "parameters":
            return f"2.4.{rest.split('.')[0]}" if rest else "2.4"
        if key == "dataOperations":
            op = rest.split(".")[0]
            return self.moved.get(op) or (f"5.{op}" if op else "5")
        if key == "potentialIssues":
            return f"6.{rest.split('.')[0]}" if rest else "6"
        if key == "relatedEntities":
            table = self.table_of(rest)
            return (f"3.2.{table}" + (".实体编码" if rest.endswith(".entityCode") else "") if table else p) if rest else "3.2"
        if key == "relatedConfigurations":
            hit = next((k for k in sorted(self.configs, key=len, reverse=True) if rest == k or rest.startswith(k + ".")), None)
            return (f"3.3.{hit}" + (f".当前值；3.3.{hit}.关闭的业务后果" if rest.endswith(".currentValue") else "") if hit else p) if rest else "3.3"
        return p

    def table_of(self, name: str) -> str | None:
        name, known = name.lower(), sorted(self.tables, key=len, reverse=True)
        of = lambda t: name == t.lower() or name.startswith(t.lower() + ".")
        return next((t for t in known if of(t)), None) or next((t for t in known if of(t.split(".")[-1])), None)  # some left out the schema

    def moved_cell(self, cell: str, fact: str = "") -> str:
        """Positions of a cell in the new wording, without repeating; '' when none of them has a place."""
        known = {r["编号"]: r["位置"] for r in self.facts} | {r["编号"]: r["位置"] for h in (CHECK_HEADER, GAP_HEADER) for _, r in table_rows(self.body, h) if "位置" in r}
        parts = [(y, x) for x in split_list(cell) for y in (split_list(known[x]) if x in known and self.at(x) == x else [x])]  # some gaps name a fact instead of a position
        return "；".join(dict.fromkeys(y for x, named in parts if x != "—" and (y := self.at(x, fact or named)) is not None))

    def covering(self, where: str) -> list[str]:
        """Evidence whose fragment holds one of the code locations."""
        out = []
        for name, a, b in LOCATION.findall(where):
            for i, e in self.evidence.items():
                x, _, y = str(e.get("lines") or "").partition("-")
                if x.isdigit() and Path(str(e.get("path"))).name == name and int(x) <= int(b or a) and int(a) <= int(y or x) and i not in self.dropped:
                    out.append(i)
        return list(dict.fromkeys(out))

    def proof(self, old_position: str, where: str) -> list[str]:
        """What the old evidence file cites for an item, else what lies at its code location."""
        ids = [i for f in self.facts if any(p == old_position or p.startswith(old_position + ".") for p in split_list(f["位置"])) for i in evidence_ids(f["证据"])]
        return [i for i in dict.fromkeys(ids) if i in self.evidence and i not in self.dropped] or self.covering(where)

    @staticmethod
    def uncited(where: str) -> str:
        return todo("证据编号" + (f"，代码在 {'、'.join(m[0] for m in LOCATION.finditer(where))}" if LOCATION.search(where) else ""))

    def assume(self, position: str, text: str, ids: list[str], where: str = "") -> None:
        """A fact the old file did not need."""
        self.fresh.append([f"CV-{len(self.fresh) + 1}", position, text.replace("；", "，"), "归", "已核实", "；".join(ids) or self.uncited(where)])

    def open(self, position: str, reason: str, item: str) -> None:
        self.fresh.append([f"CV-{len(self.fresh) + 1}", position, item, "归", UNKNOWN, "缺" + reason])
        self.gaps.append([f"Q-CV-{len(self.fresh)}", position, reason, item])

    # ---------- the carrier ----------

    def build(self) -> dict:
        value = lambda k: "" if (v := self.basic.get(k, {}).get("值", "")) in EMPTY else v
        d = {"code": self.code, "name": value("name") or self.old.title}
        d["versionRows"] = [["文档版本", "v1"], ["状态", "已挖取（mined）"], ["清单来源", f"{self.scope}/job-inventory/Job.md 第 {self.fm.get('unit_id')} 行"],
                            ["输入依据", "、".join((self.fm.get("run") or {}).get("sources") or {}) + " 代码仓"], ["口径", "Job 原始件 V2"]]
        self.switch = next((k for k in self.configs if k in value("switchConfig")), None)
        self.entities()
        self.schedule()
        self.operations()
        d["basicRows"] = self.fields(d["name"], value)
        d["taskDesc"] = self.words(prose(self.old.get("业务描述")))
        d["scheduleRows"] = self.plans
        if not self.plans:
            d["scheduleNote"] = f"{NONE}。{self.words(prose(self.old.get('调度规格')))}"
        d["paramRows"], note = self.params()
        if note:
            d["paramNote"] = note
        d["ruleRows"], d["ruleNote"] = self.rule_rows()
        d["entityRows"] = [[t, n, "", self.words(u)] for t, (n, u) in self.tables.items()]
        d["switchRows"] = self.switches(value("switchConfig") + self.basic.get("switchConfig", {}).get("说明", ""))
        d["logicKey"] = "LOGIC_" + re.sub(r"^TASK_|\W", "", str(self.fm.get("code") or self.code)).upper()
        d["logicName"] = d["name"]
        d["stepRows"] = self.step_rows()
        d["entryParas"] = self.entry()
        d["dataOpRows"] = self.ops
        gone = [f"{r[1]}（{r[2]}）" for r in self.ops if r[3] == "删"]
        d["deleteNote"] = f"删除：{'、'.join(gone)}，物理删除，不可恢复。" if gone else "删除：无。"
        d["issueRows"], d["issueNote"] = self.issues()
        d["openQuestions"] = self.questions()
        order = ("code", "name", "versionRows", "basicRows", "taskDesc", "scheduleRows", "scheduleNote", "paramRows", "paramNote", "ruleRows", "ruleNote", "entityRows", "switchRows",
                 "logicKey", "logicName", "entryParas", "stepRows", "dataOpRows", "deleteNote", "issueRows", "issueNote", "openQuestions")
        return {k: d[k] for k in order if k in d}

    def entities(self) -> None:
        text, self.tables = self.old.get("核心实体"), {}
        found = rows(text, "名称", "主实体")
        grain = said(text).get("业务粒度", "")
        for r in sorted(found, key=lambda r: r["主实体"] != "是"):
            table = plain(re.sub(r"（[^）]*）$", "", next(iter(r.values()))))
            self.tables[table if table.startswith("object:") else table.lower()] = (r["名称"], full(r.get("角色与识别依据", "")) + (full(grain) if r["主实体"] == "是" else ""))
            fields = [f for f in re.split(r"[、,，\s]+", plain(r.get("关键属性", ""))) if f and f not in EMPTY]
            told = "".join(b for _, _, b in self.rules)
            if lost := [f for f in fields if not re.search(rf"(?<!\w){re.escape(f)}(?!\w)", told)]:
                self.keep(f"{table} 的关键属性，没有规则写到", "、".join(lost))
        for r in rows(text, "表", "用途"):
            table, first = plain(r["表"]).lower(), re.split(r"[，。；]", re.sub(r"（[^）]*）", "", r["用途"]))[0]
            self.tables.setdefault(table, (first if re.search(r"[表图]$", first) else todo("中文名称"), full(r["用途"])))
        self.relating = [t for t in tables(text) if "主实体" not in t[0] and t[0][:2] != ["表", "用途"] and "其他处理方" not in t[0]]
        self.others = rows(text, "表", "其他处理方")

    def schedule(self) -> None:
        text, bound = self.old.get("调度规格"), []
        for key, name, body in self.old.items(text):
            f, words = {r["字段"]: r["值"] for r in rows(body, "字段", "值")}, said(body)
            get = lambda k: "" if (v := f.get(k, "")) in EMPTY or v.startswith("（空）") else v
            ids = {i for x in self.facts if f"scheduling.{key}" in x["位置"] for i in evidence_ids(x["证据"])}
            if ids & self.dropped or not (get("scheduleType") or get("scheduleExpression")):
                self.blank.add(key)  # nothing in the repositories says when it runs
                self.limits.append(full(words.get("限制条件", "")))
                self.keep(f"计划 {key}，没有写进 2.3，因为仓内没有计划证据", "；".join([f"{k}={v}" for k, v in f.items() if get(k)] + [f"{k}：{v}" for k, v in words.items()]))
                continue
            zone = get("timeZone")
            tell = "".join(full(words[k]) for k in ("启动时间", "处理范围", "生效情况", "限制条件") if words.get(k)).replace("未核实", UNKNOWN)
            tell += "" if "时区" in tell else f"时区 {zone}。" if zone else f"时区{UNKNOWN}。"
            if UNKNOWN in tell and not self.recorded(f"scheduling.{key}.timeZone"):
                self.open(f"2.3.{key}.说明", "平台登记", self.unknown_time())
            bound.append([key, get("scheduleType") or UNKNOWN, get("scheduleExpression") or UNKNOWN, self.words(tell), get("configurationSource") or UNKNOWN, get("enabled") or UNKNOWN, get("parameterBindings") or NONE])
        category = self.basic.get("category", {}).get("值")
        self.nothing_planned = not bound and category != "REF"
        if self.nothing_planned:
            if not self.blank:
                self.keep("没有写进 2.3 的计划说明", prose(text))
            self.plans = [[UNKNOWN] * 7]
            self.open("；".join(["2.3.待核实"] + [f"2.3.待核实.{x}" for x in PLAN.values()]), "平台登记", self.unknown_time())
        else:
            self.plans = bound

    def recorded(self, *positions: str) -> bool:
        """Whether a fact of the old evidence file already says that one of the positions is open."""
        return any(f["核实状态"] == UNKNOWN and set(positions) & set(split_list(f["位置"])) for f in self.facts)

    def item(self, text: str) -> str:
        """The entry of the reader's list a gap belongs to; some lists put several gaps into one entry."""
        text = text.replace("：", "，")
        return text if text in self.asked else next((x for x in self.asked if text in x.split("、")), text)

    def unknown_time(self) -> str:
        """The question that already asks when the task runs, else a new one."""
        return next((self.item(g["待核项"]) for _, g in table_rows(self.body, GAP_HEADER) if "scheduling" in g["位置"]), "实际的启动时间、时区和启停")

    def fields(self, name: str, value) -> list[list[str]]:
        def one(key, field):
            if v := value(key):
                return self.words(v)
            missing.append(field)
            return UNKNOWN
        missing: list[str] = []
        application = value("applicationCode") or UNKNOWN
        english, alias, tags = one("nameEn", "英文名称"), one("aliases", "别名"), one("tags", "标签")
        if missing:
            self.open("；".join(f"2.1.{x}" for x in missing), "登记资料", "、".join(missing) + "的登记内容")
        carrier = value("carrier") and full(value("carrier")) + full("" if (x := self.basic.get("carrier", {}).get("说明", "")) in EMPTY else x)
        if not any("carrier" in split_list(f["位置"]) for f in self.facts):
            self.assume("2.1.载体", full(value("carrier")) or "任务数据表和归属标志", [])
        for k in ("businessObject", "productCode", "taskType"):
            self.keep(f"原字段 {k}", value(k))
        return [["任务编码", self.code], ["中文名称", name], ["英文名称", english], ["别名", alias], ["标签", tags], ["任务描述", "见 2.2"], ["所属应用", application],
                ["任务类型", CATEGORIES.get(value("category"), UNKNOWN)], ["载体", self.words(carrier) or todo("任务数据表和归属标志")], ["装配开关", "见 3.3"]]

    def params(self) -> tuple[list, str]:
        text = self.old.get("任务参数")
        found, words = rows(text, "code", "dataType"), {k: said(b) for k, _, b in self.old.items(text)}
        out = []
        for r in found:
            w = words.get(r["code"], {})
            usage = "".join(f"{'不传时：' if k == '不传时' else ''}{full(w[k])}" for k in ("作用", "取值", "不传时", "优先级") if w.get(k))
            v = lambda k: NONE if r.get(k, "") in EMPTY else r[k]
            out.append([r["code"], r["name"], self.words(v("description")), v("dataType"), {"是": "true", "否": "false"}.get(r.get("required"), UNKNOWN), v("defaultValue"), v("valueRange"), self.words(usage) or NONE])
        return out, "" if out else f"{NONE}。" + self.words(re.sub(r"^没有参数。?", "", prose(text)))

    def rule_rows(self) -> tuple[list, str]:
        out, lines = [], []
        for code, name, body in self.rules:
            w, a = said(body), {r["属性"]: r["内容"] for r in rows(body, "属性", "内容")}
            steps = [self.number[r["步骤"]] for r in self.steps if code in re.findall(r"RULE_\w+", r.get("关键规则/依据", ""))]
            desc = "".join(full(w[k]) for k in ("适用条件", "规则内容", "补充口径", "规则结果") if w.get(k))
            example = next((v for k, v in w.items() if "算例" in k), "")
            if example:
                desc += full(example if a.get("规则分类") != "CALCULATION" or "例如" in example else "例如，" + example)
            out.append([code, name, self.words(desc), "、".join(steps) or todo("生效步骤"), "、".join(self.proof(code, a.get("代码位置", ""))) or self.uncited(a.get("代码位置", ""))])
            related = []
            for r in rows(body, "实体（表名）"):
                table = re.search(r"（([^（）]+)）\s*$", r["实体（表名）"])
                t = self.table_of(plain(table[1])) if table else None
                attrs = plain(r["属性（字段）"])
                label = f"{self.tables[t][0]}（{t}）" if t else r["实体（表名）"]
                related.append(label + ("整体" if attrs in ("整个实体", *EMPTY) else f"的{attrs}"))
            none = re.sub(r"^不涉及实体[，,]?", "", prose(w.get("关联实体", "")))
            related = "；".join(related) or f"无，{none or todo('判断的是什么')}"
            scope = f"适用范围={a['适用范围']}；" if a.get("适用范围") not in (None, *EMPTY) else ""
            self.unscoped = self.unscoped or not scope
            lines.append(f"{code}：类型={a.get('规则分类') or todo('类型')}；粒度={a.get('规则颗粒度') or todo('粒度')}；{scope}关联实体={related}")
        if out:
            return out, "\n".join(lines)
        return [], f"{NONE}。{self.words(prose(self.old.get('业务规则')))}"

    def switches(self, main: str) -> list[list[str]]:
        words, out = {plain(k): said(b) for k, _, b in self.old.items(self.old.get("关联配置"))}, []
        for k, r in sorted(self.configs.items(), key=lambda x: x[0] != self.switch):
            w = words.get(k, {})
            text = (main if k == self.switch else "") + "。" + w.get("未配置或配错", "") + "。" + w.get("各取值的结果", "")
            default = re.search(r"默认(?:值)?(?:原值)?[为按是 ]*(`[^`]+`|[^，。；、]{1,12})", text) or re.search(r"未配置(?:时)?按\s*(?:默认(?:值)?\s*)?(`[^`]+`)", text)
            now = w.get("当前值与维护位置", "").replace("未核实", UNKNOWN)
            if UNKNOWN in now + w.get("未配置或配错", "") and not self.recorded(f"relatedConfigurations.{k}.currentValue"):
                self.open(f"3.3.{k}.当前值；3.3.{k}.关闭的业务后果", "环境取值", next((x for x in self.asked if k in x), f"{k} 的当前值"))
            effect = "".join(full(w[x]) for x in ("控制什么", "怎样匹配", "各取值的结果") if w.get(x))
            wrong = full(w.get("未配置或配错", "")) + full(r.get("误配置影响", ""))
            out.append([k, default[1].strip() if default else todo("默认值；没有默认值就写明"), self.words(effect) or todo("开启效果"), self.words((wrong or todo("未配置或配错会怎样")) + full(now)),
                        "、".join(self.proof(f"relatedConfigurations.{k}", r.get("来源与代码位置", ""))) or self.uncited(r.get("来源与代码位置", ""))])
        return out

    def operations(self) -> None:
        self.ops, self.moved, self.states = [], {}, {}
        result = {c: said(b).get("规则结果", "") for c, _, b in self.rules}
        by_rule: dict[str, list[str]] = {}
        for r in rows(self.old.get("业务状态变化"), "原状态", "目标状态"):
            a, b = (re.sub(rf"^(?:{UNKNOWN}|未核实)：", "", r[k]) for k in ("原状态", "目标状态"))
            text = f"{r['业务实体']}的状态由“{a}”变为“{b}”：{r['业务影响']}"
            rules = re.findall(r"RULE_\w+", r["生效条件"])
            steps = [self.number[s] for s in re.findall(r"STEP_\d+", r["触发特性或事件"]) if s in self.number] or [n for x in rules for n in self.steps_of(x)]
            for n in dict.fromkeys(steps):
                self.notes[n].append(text)
            if not steps:
                self.keep("状态变化，没有找到对应的步骤", text)
            self.states[f"{r['状态属性']}.{r['原状态']}→{r['目标状态']}".replace(" ", "")] = "；".join(f"4.2.{n}" for n in dict.fromkeys(steps)) or "4.2"
            for x in rules:
                by_rule.setdefault(x, []).append(text)
        listed = rows(self.old.get("数据操作"), "code", "动作")
        writes = [c for r in listed if r["动作"] != "READ" for c in re.findall(r"RULE_\w+", r["操作条件"])]
        for r in listed:
            rules = re.findall(r"RULE_\w+", r["操作条件"])
            when = "；".join(x for x in ("" if r["操作条件"] in EMPTY else r["操作条件"], r["频次"]) if x)
            found = [t for x in re.split(r"[、,，；;]\s*", plain(r["表"])) if x not in EMPTY for t in [self.table_of(x) or x.lower()]]
            if not found or r["动作"] not in ACTIONS:  # no table: an action of a step
                text = f"{r['操作']}：{when}；失败时{r['失败影响']}"
                steps = [n for x in rules for n in self.steps_of(x)]
                if not steps:
                    steps = [self.number[s["步骤"]] for s in self.steps if r["操作"] in s["名称"] + s.get("处理内容（条件、动作、结果）", "") or s["名称"] in r["操作"]]
                if steps:
                    self.notes[steps[0]].append(text)
                    self.moved[r["code"]] = f"4.2.{steps[0]}"
                else:
                    self.keep("没有读写表的动作，写到对应步骤的说明里", f"{r['code']} {text}")
                    self.moved[r["code"]] = "4.2"
                continue
            action = ACTIONS[r["动作"]]
            to = "" if action == "读" else "；".join(x for c in rules for x in by_rule.get(c, []) if writes.count(c) == 1)  # with several writes nobody can tell which one it is
            to = to or "".join(full(result[c]) for c in rules if result.get(c))
            self.ops.append([r["code"], r["操作"], "、".join(dict.fromkeys(found)), action, self.words(when), r["失败影响"] or todo("失败影响"), self.words(to) or todo("结果去向")])

    def steps_of(self, rule: str) -> list[str]:
        return [self.number[s["步骤"]] for s in self.steps if rule in re.findall(r"RULE_\w+", s.get("关键规则/依据", ""))]

    def step_rows(self) -> list[list[str]]:
        out = []
        for r in self.steps:
            n, why = self.number[r["步骤"]], r.get("关键规则/依据", "")
            notes = ([] if re.search(r"RULE_", why) or why in EMPTY else [why]) + self.notes[n]
            out.append([n, r["名称"], self.words(r.get("处理内容（条件、动作、结果）", "")) or todo("做什么"), self.words("".join(full(x) for x in notes)) or NONE])
        return out

    def entry(self) -> list[str]:
        about, logic = self.old.get("业务处理概述"), self.old.get("业务处理逻辑", 3)
        out = [prose(about), "".join(self.limits), "".join(f"{r['要点']}：{full(r['内容'])}" for r in rows(about, "要点", "内容")),
               "".join(full(l[2:]) for l in logic.splitlines() if l.startswith("- ")),
               "".join(f"{plain(r['表'])} 还由{r['其他处理方']}处理：{full(r['改什么'])}" for r in self.others),
               "".join(f"结果为“{r['结果']}”时：{full(r['怎样判断'])}{full(r['业务上意味着什么'])}" for r in rows(self.old.get("业务处理结果及影响"), "结果", "怎样判断"))]
        return [self.words(" ".join(x.split())) for x in out if x.strip()] or [todo("怎样启动，处理哪些数据")]

    def issues(self) -> tuple[list, str]:
        text, out = self.old.get("特殊场景与异常处理"), []
        words = {k: said(b) for k, _, b in self.old.items(text)}
        loud = {"会": "会报错", "不会": "不报错"}
        for r in rows(text, "problemKey"):
            w, heal = words.get(r["problemKey"], {}), r["能否自己恢复"]
            alarm = loud.get(r["会不会报错"], f"会不会报错：{r['会不会报错']}")
            seen = full(w.get("现象", "")) + (f"发生条件：{full(w['发生条件'])}" if w.get("发生条件") else "") + full(alarm) + (f"错误码：{full(w['错误码'])}" if w.get("错误码") else "")
            heals = re.sub(r"^(不能|能)(?=$|[，,。；])", r"\1自己恢复", heal)
            heals = heals if "自己恢复" in heals else f"能不能自己恢复：{heal}"
            out.append([r["problemKey"], r["问题"], self.words(seen), self.words(full(w.get("数据状态", "")) + f"影响范围：{full(r['影响范围'])}"), self.words(full(heals) + full(w.get("怎么处理", "")))])
        rerun = {r["问题"]: r["回答"] for r in rows(text, "问题", "回答")}
        return out, "\n".join(f"{q}：{self.words(rerun.get(q) or todo('回答'))}" for q in RERUN_POINTS)

    def questions(self) -> list[str]:
        out = []
        for r in rows(self.old.get("证据与待核"), "待核项"):
            out.append((r["待核项"].replace("：", "，"), f"{full(r['缺口与影响'])}核对来源：{r['建议核对来源']}"))
        told = [f"{a}：{self.words(b)}" for a, b in out]
        new = dict.fromkeys(g[3] for g in self.gaps if g[3] not in self.asked)
        return told + [f"{x}：代码仓中没有依据；向登记方核对" for x in new] + (["说明：没有写适用范围的规则，是因为没有依据"] if self.unscoped else [])

    # ---------- the evidence file ----------

    def record(self) -> tuple[dict, str]:
        """Call after build(): positions follow the carrier."""
        fm = {k: v for k, v in self.fm.items() if k != "validation"} | {"code": self.code}
        fm["run"] = {k: v for k, v in (fm.get("run") or {}).items() if k not in ("model", "skill_version", "standard_version")}
        fm["evidence"] = [e for i, e in self.evidence.items() if i not in self.dropped]
        one, two, three, four = (section(self.body, h) for h in RECORD_HEADINGS)
        architecture, relations = self.architecture()
        checks = set(re.findall(r"^\|\s*([A-I]\d+[\w-]*|ENG-[\w-]+)\s*\|", three, re.M))
        facts = []
        for f in self.facts:
            if f["编号"] in checks and CHECK_ID.match(f["编号"]):
                continue  # the same check stands in section 3
            at = f["位置"] if f["位置"] in ("—", "") else self.moved_cell(f["位置"], f["编号"])
            if not at:
                self.keep(f"事实 {f['编号']}（原位置 {f['位置']}，V2 没有）", f["内容"])
                continue
            f = f | {"位置": at, "内容": self.words(f["内容"]), "取法": "归" if f["取法"] in EMPTY else f["取法"]}
            ids = evidence_ids(f["证据"])
            if set(ids) & self.dropped:
                left = [i for i in ids if i not in self.dropped]
                self.keep(f"事实 {f['编号']}，依据是平台导出", f["内容"])
                f |= {"证据": "；".join(left)} if left else {"内容": "原依据是平台导出，不再使用", "核实状态": UNKNOWN, "证据": "缺平台登记"}
                if not left and at not in ("—", ""):
                    self.gaps.append([f"Q-{f['编号']}", at, "平台登记", self.unknown_time()])
            facts.append([f[h] for h in FACT_HEADER])
        gaps = []
        for _, g in table_rows(two, GAP_HEADER):
            at, item = self.moved_cell(g["位置"]), self.item(g["待核项"])
            if not at:
                self.keep(f"缺口 {g['编号']}（原位置 {g['位置']}，V2 没有）", item)
                self.unasked += [item] if item == g["待核项"].replace("：", "，") else []
                continue
            gaps.append([g["编号"], at, g["原因"], item])
        out = ["", RECORD_HEADINGS[0], "", *md_table(FACT_HEADER, facts + self.fresh), "", *md_table(GUIDE, [[self.words(self.guide(r[h])) if h == "优先读取" else r[h] for h in GUIDE] for r in rows(self.old.get("消费指引"), *GUIDE)]), "",
               RECORD_HEADINGS[1], "", *md_table(GAP_HEADER, gaps + self.gaps), "", RECORD_HEADINGS[2], "", self.checks(three).strip(), "", architecture, relations]
        if self.kept:
            out += ["### 转换留存", "", "旧文档中写了、V2 没有对应位置或没有找到位置的内容。看过后，能写进任务文档的写进去；计划时间不作依据。", "", *(f"- {x}" for x in self.kept), ""]
        four = "\n".join(l for l in four.splitlines() if not (l.startswith("|") and split_row(l)[0] in self.dropped))
        return fm, "\n".join([*out, RECORD_HEADINGS[3], "", four.strip(), ""])

    def guide(self, cell: str) -> str:
        for title, to in CHAPTERS.items():
            cell = re.sub(rf"\b\d+(?:\.\d)?\s+{title}", to, cell)
        return re.sub(r"(?<![\d.])(\d+\.\d)(?![\d.])", lambda m: CHAPTERS.get(self.old.chapter(m[1]), m[1]), cell)

    def checks(self, text: str) -> str:
        """Section 3 with new positions; the ledger loses nothing but its old wording."""
        out, head = [], []
        for line in text.splitlines():
            if not line.startswith("|"):
                head = []
                out.append(self.words(line))
                continue
            cells = split_row(line)
            head = head or cells
            if head == LEDGER_HEADER and cells != head and not set(line) <= set("|-: "):
                parts = []
                for x in split_list(cells[5]):
                    parts.append(x if re.match(r"(?:继续读|缺来源|别的应用|终点|无关|不是规则)：", x) else self.moved_cell(x))
                cells[5] = "；".join(dict.fromkeys(p for p in parts if p))
                line = "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"
            elif head[0] in ("编号", "警告"):
                line = self.words(re.sub(r"(?:dataOperations|potentialIssues|parameters|relatedConfigurations|relatedEntities|scheduling)\.[\w.-]*\w", lambda m: self.at(m[0]) or m[0], line))
                if "取法" in head and cells != head and (n := head.index("取法")) < len(cells) and cells[n] in EMPTY:
                    line = "| " + " | ".join(c.replace("|", "\\|") for c in split_row(line)[:n] + ["归"] + split_row(line)[n + 1:]) + " |"
            if head[0] == "人工说明":
                continue
            out.append(line)
        return re.sub(r"^#+ 人工说明对照表\s*", "", "\n".join(out), flags=re.M)

    def architecture(self) -> tuple[str, str]:
        text = self.old.get("代码架构")
        entry = next((r["值"] for r in rows(text, *ENTRY) if r["项"] == "入口方法"), "")
        owner = re.search(r"([\w.$]+)#(\w+)", str(self.fm.get("entry") or ""))
        if entry and not LOCATION.search(entry) and owner:
            entry_ids = [i for i, e in self.evidence.items() if owner[1].split(".")[-1] in str(e.get("symbol"))]
        else:
            entry_ids = self.covering(entry)
        if not any("架构" in self.moved_cell(f["位置"]) for f in self.facts):
            self.assume("架构", "入口、分层和调用链", entry_ids[:1], entry)
        parts = ["### 代码架构", "", self.words(re.sub(r"^#+ .*$", "", text, flags=re.M)).strip() or todo("入口、分层和调用链"), ""]
        if chart := re.search(r"```mermaid.*?```", self.old.get("业务处理流程图"), re.S):
            parts += ["### 流程图", "", chart[0], ""]
        for head, body in self.relating:
            parts += ["### 表之间的关系", "", *md_table(head, [list(r.values()) for r in body]), ""]
        found = [r for r in rows(self.old.get("关联资产"), "关系类型", "目标") if r["关系类型"] in RELATION_TYPES]
        covered = {p for f in self.facts for p in split_list(self.moved_cell(f["位置"]))}
        for r in found:
            if f"关系.{r['关系类型']}.{r['目标']}" not in covered:
                self.assume(f"关系.{r['关系类型']}.{r['目标']}", self.words(r["用途与触发条件"]), self.covering(r["依据定位"]), r["依据定位"])
        told = md_table(RELATIONS, [[self.words(r[h]) for h in RELATIONS] for r in found]) if found else ["没有任务关系，旧文档的“关联资产”中只有读写。"]
        return "\n".join(parts), "\n".join(["### 任务关系", "", *told, ""])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("doc")
    ap.add_argument("--evidence")
    ap.add_argument("--code", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    doc, out, name = Path(a.doc).resolve(), Path(a.out).resolve(), file_name(a.code)
    record = Path(a.evidence) if a.evidence else doc.parent.parent / "evidence" / doc.name
    for p in (doc, record):
        if not p.is_file():
            sys.exit(f"缺少文件 {p}")
    carrier, evidence = out / "carriers" / f"{name}.json", out / "evidence" / f"{name}.md"
    if old := [str(p) for p in (carrier, evidence) if p.exists()]:
        sys.exit("草稿已经存在，不覆盖：" + "、".join(old))
    scope = next((p.parent.name for p in out.parents if p.name == "job-extract"), "") or todo("范围")
    c = Converter(doc, record, a.code, scope)
    if lost := [t for t in ("业务描述", "基本信息", "代码架构", "核心实体", "证据与待核") if not c.old.get(t)] or [x for x in ["业务处理逻辑"] if not c.steps]:
        sys.exit(f"旧文档缺少章节或格式不同：{'、'.join(lost)}；这一份不能用脚本转换，按 incremental.md 处理")
    if not table_rows(c.body, LEDGER_HEADER):
        sys.exit("旧证据文件没有代码登记表，不能用脚本转换，按 incremental.md 处理")
    data = c.build()
    fm, body = c.record()
    data["openQuestions"] = [q for q in data["openQuestions"] if q.split("：")[0] not in set(c.unasked) - {g[3] for g in c.gaps}]
    for p in (carrier, evidence):
        p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    carrier.write_text(text, encoding="utf-8")
    write_doc(evidence, fm, body)
    print(carrier, evidence, sep="\n")
    holes = [f"{k} {x}" for k, v in data.items() for x in re.findall(r"〈待补：[^〉]*〉", json.dumps(v, ensure_ascii=False))] + [f"证据文件 {x}" for x in re.findall(r"〈待补：[^〉]*〉", body)]
    print(f"\n待补 {len(holes)} 处：", *(f"{h}（{holes.count(h)} 处）" for h in dict.fromkeys(holes)), sep="\n  ")
    print(f"\n没有找到位置 {len(c.kept)} 项，见证据文件第 3 节“转换留存”")
    print("\n接着：code_points.py 查登记，补齐待补，改写规则描述，render_job_v2.py 生成，validate_doc.py 校验")


if __name__ == "__main__":
    main()
