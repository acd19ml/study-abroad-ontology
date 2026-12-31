"""The task document format: Job V2, six chapters and two appendices, held in a carrier (JSON) and rendered to Markdown.

The carrier is what an agent writes; keys and columns follow section 4 of the V2 standard. Evidence is cited as E-01 in the
carrier; render() turns that into 附录 A#N and writes appendix A from the evidence file.
Rules are described in references/doc-template.md; keep the two in sync.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from common import _tables, evidence_ids, parse_conclusions, parse_evidence_table, split_list, split_row
from contract import md_table

STANDARD_VERSION = "V2"
UNKNOWN, NONE = "待核实", "无"

# key -> columns; the last column of 3.1 and 3.3 cites evidence
TABLES = {
    "versionRows": ["项", "内容"],
    "basicRows": ["字段", "内容"],
    "scheduleRows": ["计划标识", "类型", "计划表达式", "说明", "配置来源", "启用状态", "绑定参数"],
    "paramRows": ["参数编码", "参数名称", "业务含义", "数据类型", "必填", "默认值", "取值范围", "用法说明"],
    "ruleRows": ["规则编码", "规则名称", "规则描述", "生效步骤", "证据"],
    "entityRows": ["表名", "中文名称", "参与方式", "用途"],
    "switchRows": ["开关键 / 配置", "默认值", "开启效果", "关闭的业务后果", "证据"],
    "stepRows": ["顺序", "步骤", "做什么", "说明"],
    "dataOpRows": ["操作编码", "名称", "实体", "参与方式", "操作条件与频次", "失败影响", "结果去向"],
    "issueRows": ["编码", "名称", "现象", "数据状态", "怎么处理"],
}
APPENDIX = ["#", "来源", "仓内位置", "原文摘录", "支持章节"]
LOGIC = ["项", "值"]
TEXTS = ("code", "name", "taskDesc", "logicKey", "logicName", "deleteNote", "ruleNote", "issueNote")
OPTIONAL = ("intro", "scheduleNote", "paramNote")
LISTS_OF_TEXT = ("entryParas", "openQuestions")
REQUIRED_KEYS = (*TEXTS, *TABLES, *LISTS_OF_TEXT)

VERSION_ITEMS = ["文档版本", "状态", "清单来源", "输入依据", "口径"]
# field of 2.1 -> its name in the metamodel, used for front matter `missing`
BASIC = {"任务编码": "code", "中文名称": "name", "英文名称": "nameEn", "别名": "aliases", "标签": "tags", "任务描述": "description",
         "所属应用": "applicationCode", "任务类型": "category", "载体": "carrier", "装配开关": "switchConfig"}
BASIC_REQUIRED = ("任务编码", "中文名称", "所属应用")
POINTERS = {"任务描述": "见 2.2", "装配开关": "见 3.3"}
CATEGORIES = {"PERIOD": "PERIOD（周期任务）", "REF": "REF（引用任务）"}
SCHEDULE_TYPES = ("CRON", "FIXED_RATE", "FIXED_DELAY", "ONE_TIME", "CALENDAR", "OTHER", UNKNOWN)
ACTIONS = ("读", "写", "删")
ALL_ENTITIES = "3.2 全部实体"
NO_DELETE = "删除：无。"
RULE_TYPES = ("VALIDATION", "CONSTRAINT", "CALCULATION", "ASSIGNMENT")
RULE_ATTRS = {"类型": RULE_TYPES, "粒度": ("ATTRIBUTE", "ENTITY", "ACTIVITY", "OTHER"), "适用范围": ("STANDARD", "TENANT"), "关联实体": None}
RERUN_POINTS = ("失败影响多大", "能不能重新执行", "会不会自动重试", "重复执行会不会重复生效")
REMARK = "说明"  # an entry of appendix B that states something instead of asking

HEADINGS = ["## 1. 版本信息", "## 2. 基本信息", "### 2.1 对账字段表", "### 2.2 任务描述", "### 2.3 调度计划表", "### 2.4 任务参数表",
            "## 3. 核心元素", "### 3.1 业务规则明细", "### 3.2 依赖实体", "### 3.3 装配开关与配置",
            "## 4. 执行逻辑", "### 4.1 执行入口与数据处理范围", "### 4.2 处理步骤顺序表",
            "## 5. 数据操作", "## 6. 异常诊断", "## 附录 A 证据", "## 附录 B 待澄清"]
FRONT = ["artifact_version", "class_code", "code", "name", "status", "strategy", "list_ref", "missing"]

# tables of the evidence file: what V2 leaves out of the task document
ENTRY = ["项", "值"]
CHAIN = ["序", "方法", "类", "深度", "动作"]
SIZE = ["指标", "值"]
RELATIONS = ["关系类型", "目标", "用途与触发条件", "依据定位"]
ASSETS = ["来源", *RELATIONS]
GUIDE = ["用户问题", "优先读取", "回答边界"]
ENTRY_POINTS = ("入口方法", "入口类型", "代码仓")
SIZE_POINTS = ("扫描方法", "代码行", "if / throw / catch", "调用链最大深度", "扫描覆盖", "实现歧义 / 访问器剪枝 / 未扫到实现")
RELATION_TYPES = ("CALLS", "TRIGGERS", "DEPENDS_ON", "SUPPORTS")  # reads and writes follow from chapter 5
ENTITY_CODE, CURRENT = "实体编码", "当前值"

# passing the question back to the code: the reader has no code, so this is never an answer
EVASION = re.compile(r"取决于[^。；|\n]{0,30}(?:实现|DAO|Dao|代码|公共模块|框架|引擎)|以[^。；|\n]{0,15}(?:实现|代码)为准|(?<![常可])见(?:代码|实现|源码)|待进一步(?:确认|分析|核实)|具体(?:的)?(?:查询)?(?:条件|逻辑|规则)[^。；|\n]{0,10}(?:待核实|未核实)")
UNSURE = re.compile(r"待核实|未核实")
VAGUE = {"未知", "待采集", "待确认", "未核实", "不详", "-", "—", "N/A", "TBD", "UNKNOWN", "（空）"}
TABLE = re.compile(r"(?:object:\S+|[^\sA-Z、]+)")  # object:X while only the object name of a query is known
JAVA_CLASS = re.compile(r"object:\S*(?:VO|DTO|DO|PO|Dao|DAO|Mapper|Service|Impl)")
LOCATION = re.compile(r"([\w.$-]+\.[A-Za-z]+):(\d+)(?:-(\d+))?")
IDENTIFIER = re.compile(r"\b(?:[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|\w+_\w+)\b")
CODE = re.compile(r"\b(?:RULE|ISSUE|OP)_[A-Z0-9_]*[A-Z0-9]\b")
# what a rule says in business words: no expression, no name taken from the code
EXPRESSION = re.compile(r"[<>=!]=?|\b(?:is\s+(?:not\s+)?null|not\s+in|exists)\b", re.I)
CODE_NAME = re.compile(r"(?<![\w.])(?:[a-z][a-z0-9]*(?:[_.][A-Za-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]*)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)(?!\w)")
LISTED = re.compile(r"^\s*(?:\d+\s*[.、)）]|[-*+]\s|[（(]\d+[)）]|\|)", re.M)
STATE_CHANGE = re.compile(r"由“([^”]+)”变为“([^”]+)”")
STATE_VALUE = re.compile(r"[\w.'-]+\s+\S.*|新建前无记录|删除后无记录|任意状态")
ENTITY_PART = re.compile(r"([^（）；、]+)（([^（）]+)）(整体|的(.+))")
CITED = re.compile(r"E-[A-Za-z0-9]+(?:、E-[A-Za-z0-9]+)*")


def file_name(code: str) -> str:
    """Characters a file name cannot hold become _."""
    return re.sub(r'[\\/:*?"<>|#\s]+', "_", code)


def is_open(at: str, positions) -> bool:
    """A position is open when it, something below it, or something it belongs to is on record as not verified."""
    return any(p == at or p.startswith(at + ".") or at.startswith(p + ".") for p in positions)


class TaskDoc:
    """A carrier, read once; tables become rows keyed by column."""

    def __init__(self, path: str | Path):
        self.path, self.errors = Path(path), []
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise SystemExit(f"{self.path} 不是有效的 JSON：{e}")
        d = self.data
        self.errors += [f"缺少 {k}" for k in REQUIRED_KEYS if k not in d]
        self.errors += [f"不认识 {k}；证据和编号由脚本填写" for k in d if k not in (*REQUIRED_KEYS, *OPTIONAL)]
        self.errors += [f"{k} 须为文字" for k in (*TEXTS, *OPTIONAL) if not isinstance(d.get(k, ""), str)]
        for k in LISTS_OF_TEXT:
            if not isinstance(d.get(k, []), list) or not all(isinstance(x, str) and x.strip() for x in d.get(k, [])):
                self.errors.append(f"{k} 须为文字的列表")
        self.t = {k: self.table(k) for k in TABLES}
        text = lambda k: d.get(k) if isinstance(d.get(k), str) else ""
        self.code, self.name, self.description = text("code"), text("name"), text("taskDesc")
        self.basic = {r["字段"]: r["内容"] for r in self.t["basicRows"]}
        self.version = next((r["内容"] for r in self.t["versionRows"] if r["项"] == "文档版本"), "")
        self.plans, self.params, self.steps = self.t["scheduleRows"], self.t["paramRows"], self.t["stepRows"]
        self.operations, self.issues = self.t["dataOpRows"], self.t["issueRows"]
        self.entities = {r["表名"]: r for r in self.t["entityRows"]}
        self.switches = {r["开关键 / 配置"]: r for r in self.t["switchRows"]}
        self.rules = {r["规则编码"]: r for r in self.t["ruleRows"]}
        self.attrs = self.read_attrs(text("ruleNote"))
        self.rerun = dict(re.findall(r"^(" + "|".join(RERUN_POINTS) + r")：(.+)$", text("issueNote"), re.M))
        self.paras = [x for x in d.get("entryParas") or [] if isinstance(x, str)]
        self.questions = [x for x in d.get("openQuestions") or [] if isinstance(x, str)]
        self.gaps = {}  # what is open -> why it matters
        for x in self.questions:
            what, _, why = x.partition("：")
            if what != REMARK:
                self.gaps[what.strip()] = why.strip()

    def table(self, key: str) -> list[dict]:
        rows, head, out = self.data.get(key) or [], TABLES[key], []
        if not isinstance(rows, list):
            self.errors.append(f"{key} 须为行的列表")
            return []
        for n, cells in enumerate(rows, 1):
            if not isinstance(cells, list) or not all(isinstance(c, str) for c in cells) or len(cells) != len(head):
                self.errors.append(f"{key} 第 {n} 行须为 {len(head)} 列文字：{'、'.join(head)}")
                continue
            row = dict(zip(head, (c.strip() for c in cells)))
            self.errors += [f"{key} 第 {n} 行缺少“{h}”；没有写“{NONE}”，不知道写“{UNKNOWN}”" for h, c in row.items() if not c and (key, h) != ("entityRows", "参与方式")]
            out.append(row)
        first = [r[head[0]] for r in out]
        self.errors += [f"{key} 的 {x} 重复" for x in sorted({x for x in first if first.count(x) > 1})]
        return out

    # ---------- attributes of rules: RULE_X：类型=..；粒度=..；关联实体=名称（表）的属性（字段）、属性（字段）；名称（表）整体 ----------

    def read_attrs(self, note: str) -> dict[str, dict]:
        out = {}
        for line in note.splitlines():
            if m := re.match(r"\s*(RULE_\w+)：(.*)", line):
                got, last = {}, None
                for x in split_list(m[2]):
                    k, eq, v = x.partition("=")
                    if eq and re.fullmatch(r"[\u4e00-\u9fff]+", k):
                        got[last := k] = v
                    elif last:
                        got[last] += "；" + x
                out[m[1]] = got
        return out

    def rule_entities(self, rule: str) -> tuple[dict[str, tuple[str, list[tuple[str, str]]]], list[str]]:
        """{table: (entity name, [(attribute, field)])}, and what is wrong with the wording."""
        out, errors, said = {}, [], self.attrs.get(rule, {}).get("关联实体", "")
        if re.match(r"无，\S", said):
            return out, errors
        for x in split_list(said):
            m = ENTITY_PART.fullmatch(x)
            fields = [re.fullmatch(r"([^（）]+)（([^（）]+)）", f) for f in m[4].split("、")] if m and m[4] else []
            if not m or not all(fields):
                errors.append(f"关联实体“{x}”须写成“名称（表名）的属性（字段）、属性（字段）”，与具体属性无关时写“名称（表名）整体”")
                continue
            if m[2] in out:
                errors.append(f"关联实体 {m[2]} 重复，一个实体写一次")
            out[m[2]] = (m[1], [(f[1], f[2]) for f in fields])
            if m[2] not in self.entities:
                errors.append(f"关联实体 {m[2]} 没有在 3.2 登记；快码和参数表是配置，写在 3.3")
            elif self.entities[m[2]]["中文名称"] != m[1]:
                errors.append(f"关联实体 {m[2]} 的名称“{m[1]}”与 3.2“{self.entities[m[2]]['中文名称']}”不一致")
        return out, errors

    # ---------- what follows from chapter 5 ----------

    def tables_of(self, op: dict) -> list[str]:
        return list(self.entities) if op["实体"] == ALL_ENTITIES else [x.strip() for x in op["实体"].split("、")]

    def access(self) -> dict[str, str]:
        """table -> 读、写、删 as the operations use it"""
        used = {}
        for o in self.operations:
            for t in self.tables_of(o):
                used.setdefault(t, set()).add(o["参与方式"])
        return {t: "、".join(a for a in ACTIONS if a in x) for t, x in used.items()}

    def missing(self) -> list[str]:
        out = [BASIC[k] for k, v in self.basic.items() if k in BASIC and v.startswith(UNKNOWN)]
        if self.plans and all(v == UNKNOWN for r in self.plans for v in r.values()):
            out.append("scheduling")
        return out + [n for n, x in (("businessRules", self.rules), ("dataOperations", self.operations), ("potentialIssues", self.issues)) if not x]

    def names(self) -> list[tuple[str, str]]:
        """[(what, Chinese name)] for tables and fields, to compare the wording of different tasks."""
        out = [(f"表 {t}", r["中文名称"]) for t, r in self.entities.items()]
        for rule in self.rules:
            out += [(f"字段 {t}.{f}", n) for t, (_, fields) in self.rule_entities(rule)[0].items() for n, f in fields]
        return out

    # ---------- positions the evidence file may point at ----------

    def positions(self) -> set[str]:
        out = {"2.2", "2.3", "2.4", "3.1", "3.2", "3.3", "4.1", "4.2", "5", "6"} | {f"2.1.{k}" for k in BASIC} | {f"6.{q}" for q in RERUN_POINTS}
        for chapter, key in (("2.3", "scheduleRows"), ("2.4", "paramRows"), ("3.1", "ruleRows"), ("3.2", "entityRows"), ("3.3", "switchRows"), ("4.2", "stepRows"), ("5", "dataOpRows"), ("6", "issueRows")):
            head = TABLES[key]
            for r in self.t[key]:
                at = f"{chapter}.{r[head[0]]}"
                out |= {at} | {f"{at}.{h}" for h in head[1:]}
                out |= {f"{at}.{x}" for x in ((ENTITY_CODE,) if key == "entityRows" else (CURRENT,) if key == "switchRows" else ())}
        return out

    def need_evidence(self) -> list[tuple[str, set[str]]]:
        """[(what, acceptable positions)]; a cell below an item, a rule of a step or an operation on a table also counts."""
        one = lambda p: (p, {p})
        out = [one(f"2.1.{k}") for k, v in self.basic.items() if k in ("中文名称", "英文名称", "别名", "标签", "任务类型", "载体") and v not in (NONE, UNKNOWN)]
        out += [one(p) for p in ("2.2", "4.1", *(f"6.{q}" for q in RERUN_POINTS), *(f"2.3.{r['计划标识']}" for r in self.plans), *(f"2.4.{r['参数编码']}" for r in self.params),
                                 *(f"3.1.{c}" for c in self.rules), *(f"3.3.{c}" for c in self.switches), *(f"5.{o['操作编码']}" for o in self.operations), *(f"6.{r['编码']}" for r in self.issues))]
        out += [(f"3.2.{t}", {f"3.2.{t}", *(f"5.{o['操作编码']}" for o in self.operations if t in self.tables_of(o))}) for t in self.entities]
        return out + [(f"4.2.{r['顺序']}", {f"4.2.{r['顺序']}", *(f"3.1.{c}" for c, x in self.rules.items() if r["顺序"] in x["生效步骤"].split("、"))}) for r in self.steps]

    def blocks(self) -> list[tuple[str, str]]:
        """[(position, text)] of everything a reader sees except appendix B."""
        out = [("2.2", self.description), ("4.1", "\n".join(self.paras))] + [(f"2.1.{k}", v) for k, v in self.basic.items()] + [(f"6.{q}", v) for q, v in self.rerun.items()]
        for chapter, key in (("2.3", "scheduleRows"), ("2.4", "paramRows"), ("3.1", "ruleRows"), ("3.2", "entityRows"), ("3.3", "switchRows"), ("4.2", "stepRows"), ("5", "dataOpRows"), ("6", "issueRows")):
            head = TABLES[key]
            for r in self.t[key]:
                out += [(f"{chapter}.{r[head[0]]}" + (f".{h}" if h != head[0] else ""), v) for h, v in r.items()]
        note = lambda k: self.data.get(k) if isinstance(self.data.get(k), str) else ""
        return out + [("2.3", note("scheduleNote")), ("2.4", note("paramNote")), ("5", note("deleteNote"))]

    # ---------- checks ----------

    def check(self, open_positions: set[str]) -> tuple[list[str], list[str], bool]:
        """open_positions: what the evidence file records as not verified. Returns errors, warnings, any required value missing."""
        if self.errors:
            return list(self.errors), [], False
        opened = lambda at: is_open(at, open_positions)
        errors, missing = self.check_basic(opened)
        errors += self.check_plans(opened) + self.check_rules() + self.check_operations() + self.check_issues()
        for at, text in self.blocks():
            if m := EVASION.search(text):
                errors.append(f"{at} 的“{m[0]}”把问题推给了代码；读者看不到代码，须追到底写出内容，缺源码的列入附录 B")
            elif UNSURE.search(text) and not opened(at):
                errors.append(f"{at} 写了待核实，但证据文件没有把这个位置记为待核实")
            if text in VAGUE:
                errors.append(f"{at} 不写“{text}”；没有写“{NONE}”，不知道写“{UNKNOWN}”")
            if evidence_ids(text) and not re.fullmatch(r"3\.[13]\..+\.证据", at):
                errors.append(f"{at} 有证据编号；只有 3.1 和 3.3 的“证据”列写证据编号")
        exist = {*self.rules, *(o["操作编码"] for o in self.operations), *(r["编码"] for r in self.issues)}
        errors += [f"{c} 在文中被引用，但没有定义" for c in sorted(set(CODE.findall(json.dumps(self.data, ensure_ascii=False))) - exist)]
        return list(dict.fromkeys(errors)), self.check_wording(), missing

    def check_basic(self, opened) -> tuple[list[str], bool]:
        errors, missing, b = [], False, self.basic
        if [r["项"] for r in self.t["versionRows"]] != VERSION_ITEMS:
            errors.append(f"versionRows 须依次为 {'、'.join(VERSION_ITEMS)}")
        if not re.fullmatch(r"v[1-9]\d*", self.version):
            errors.append("文档版本写成 v1、v2")
        if list(b) != list(BASIC):
            errors.append(f"basicRows 须依次为 {'、'.join(BASIC)}")
        for k in BASIC_REQUIRED:
            if b.get(k, "").startswith((UNKNOWN, NONE)):
                missing = True
                if not opened(f"2.1.{k}"):
                    errors.append(f"2.1 的{k}必填；查不到时在证据文件中把 2.1.{k} 写成“待核实”，不要猜")
        errors += [f"2.1 的{k}固定写“{v}”，内容写在对应小节" for k, v in POINTERS.items() if b.get(k) != v]
        for k, key in (("任务编码", "code"), ("中文名称", "name")):
            if b.get(k) != self.data[key]:
                errors.append(f"{key} 与 2.1 的{k}不一致")
        if b.get("任务类型") not in (*CATEGORIES.values(), UNKNOWN):
            errors.append(f"2.1 的任务类型只能是 {'、'.join(CATEGORIES.values())} 或{UNKNOWN}")
        errors += [f"{k} 不能为空" for k in ("taskDesc", "logicKey", "logicName") if not self.data[k].strip()]
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", self.data["logicKey"]):
            errors.append("logicKey 写成大写编码，如 LOGIC_SEND_INVOICE")
        if not self.paras:
            errors.append("entryParas 至少一段：怎样启动，处理哪些数据")
        return errors, missing

    def check_plans(self, opened) -> list[str]:
        errors, params = [], {r["参数编码"] for r in self.params}
        if not self.plans and not (self.basic.get("任务类型") == CATEGORIES["REF"] and self.data.get("scheduleNote", "").startswith(NONE)):
            errors.append(f"2.3 没有计划证据时写一行，每格“{UNKNOWN}”；被引用触发、没有自己周期的，scheduleNote 写“{NONE}。……”")
        for p in self.plans:
            at = f"2.3.{p['计划标识']}"
            if p["类型"] not in SCHEDULE_TYPES:
                errors.append(f"{at} 的类型只能是 {'、'.join(SCHEDULE_TYPES)}")
            if p["启用状态"] not in ("true", "false", UNKNOWN):
                errors.append(f"{at} 的启用状态只能是 true、false 或{UNKNOWN}")
            if p["类型"] not in ("OTHER", UNKNOWN) and p["计划表达式"] in (NONE, UNKNOWN) and not opened(f"{at}.计划表达式"):
                errors.append(f"{at}：类型已知，须原样写出表达式或占位符")
            for x in [] if p["绑定参数"] in (NONE, UNKNOWN) else split_list(p["绑定参数"].replace("`", "")):
                k, colon, v = x.partition(":")
                if not colon or not v.strip():
                    errors.append(f"{at} 的绑定参数写成“参数: 值”，多个用“；”分隔")
                elif k.strip() not in params:
                    errors.append(f"{at} 的绑定参数 {k.strip()} 没有在 2.4 中定义")
        if not self.params and not self.data.get("paramNote", NONE).startswith(NONE):
            errors.append(f"2.4 没有参数时，paramNote 写“{NONE}。……”")
        errors += [f"2.4 的 {r['参数编码']}：必填只能是 true 或 false" for r in self.params if r["必填"] not in ("true", "false", UNKNOWN)]
        return errors

    def check_rules(self) -> list[str]:
        errors, steps = [], [r["顺序"] for r in self.steps]
        if not steps or steps != [str(n) for n in range(1, len(steps) + 1)]:
            errors.append("4.2 的顺序须从 1 连续递增")
        if not self.rules and not self.data["ruleNote"].startswith(NONE):
            errors.append(f"3.1 没有规则时，ruleNote 写“{NONE}。……”；循环范围、参数区间和状态前提都是规则")
        for line in self.data["ruleNote"].splitlines() if self.rules else []:
            if line.strip() and not re.match(r"\s*RULE_\w+：", line):
                errors.append(f"ruleNote 每行写一条规则的属性，以“规则编码：”开头：{line[:30]}")
        errors += [f"ruleNote 中的 {c} 不在 3.1 中" for c in self.attrs if c not in self.rules]
        for c, r in self.rules.items():
            if not re.fullmatch(r"RULE_[A-Z0-9_]+", c):
                errors.append(f"规则编码写成 RULE_大写编码：{c}")
            if lost := [x for x in r["生效步骤"].split("、") if x not in steps]:
                errors.append(f"{c} 的生效步骤 {'、'.join(lost)} 不在 4.2 中；多个用“、”分隔")
            if not CITED.fullmatch(r["证据"]):
                errors.append(f"{c} 的证据写证据编号，如 E-01，多个用“、”分隔")
            attrs, (used, found) = self.attrs.get(c, {}), self.rule_entities(c)
            errors += [f"{c}：{x}" for x in found]
            errors += [f"{c} 在 ruleNote 中缺少“{k}”" for k in ("类型", "粒度", "关联实体") if not attrs.get(k)]
            for k, v in attrs.items():
                if k not in RULE_ATTRS:
                    errors.append(f"{c} 的属性“{k}”不在标准中")
                elif RULE_ATTRS[k] and v not in RULE_ATTRS[k]:
                    errors.append(f"{c} 的{k}只能是 {'、'.join(RULE_ATTRS[k])}")
            said, fields = r["规则描述"], [f for _, x in used.values() for _, f in x]
            if LISTED.search(said) or "\n" in said:
                errors.append(f"{c}：规则描述须写成完整的句子，不用序号、列表和换行")
            raw = ["`"] if "`" in said else []
            raw += [m[0] for x in (EXPRESSION, CODE_NAME) if (m := x.search(said))] + [f for f in fields if re.search(rf"(?<!\w){re.escape(f)}(?!\w)", said)]
            if raw:
                errors.append(f"{c}：规则描述有代码写法“{raw[0]}”，须换成业务语言；字段写在关联实体中，代码原文写在代码登记表中")
            if UNSURE.search(said):
                errors.append(f"{c}：规则描述不写“待核实”；写出已知的条件和原值，缺什么写在登记表和附录 B")
            if attrs.get("类型") == "CALCULATION" and "例如" not in said:
                errors.append(f"{c}：计算类规则须附算例，以“例如”开头")
        if any("适用范围" not in self.attrs.get(c, {}) for c in self.rules) and not any("适用范围" in x for x in self.questions):
            errors.append("有规则没写适用范围；没有依据的，在 openQuestions 用一条“说明：……适用范围……”合并列出")
        for k, r in self.switches.items():
            if not CITED.fullmatch(r["证据"]):
                errors.append(f"3.3 的 {k}：证据写证据编号，如 E-01，多个用“、”分隔")
        return errors

    def check_operations(self) -> list[str]:
        errors, used = [], self.access()
        for o in self.operations:
            if not re.fullmatch(r"OP_[A-Z0-9_]+", o["操作编码"]):
                errors.append(f"操作编码写成 OP_大写编码：{o['操作编码']}")
            if o["参与方式"] not in ACTIONS:
                errors.append(f"5 的 {o['操作编码']}：参与方式只能是 {'、'.join(ACTIONS)} 中的一个，读和写分开列")
        errors += [f"5 用到的 {t} 没有在 3.2 登记" for t in used if t not in self.entities]
        for t, r in self.entities.items():
            if t not in used:
                errors.append(f"3.2 的 {t} 在 5 中没有对应的数据操作")
            elif r["参与方式"] and r["参与方式"] != used[t]:
                errors.append(f"3.2 的 {t}：参与方式应为“{used[t]}”；这一格可以留空，由脚本填写")
            if JAVA_CLASS.fullmatch(t):
                errors.append(f"3.2 的 {t} 是程序里的类名，不是查询中的对象名；继续找它对应的表")
            elif not TABLE.fullmatch(t):
                errors.append(f"3.2 的 {t}：表名统一用小写，不含空格；只知道查询中的对象名时写 object:对象名")
        said, deletes = self.data["deleteNote"], any(o["参与方式"] == "删" for o in self.operations)
        if deletes and not (said.startswith("删除：") and "不可恢复" in said):
            errors.append("5 有删除操作，deleteNote 写“删除：……不可恢复”")
        if not deletes and said != NO_DELETE:
            errors.append(f"5 没有删除操作，deleteNote 写“{NO_DELETE}”")
        return errors

    def check_issues(self) -> list[str]:
        errors = [f"issueNote 缺少“{q}：……”，每问一行" for q in RERUN_POINTS if not self.rerun.get(q)]
        for r in self.issues:
            c = r["编码"]
            if not re.fullmatch(r"ISSUE_[A-Z0-9_]+", c):
                errors.append(f"异常编码写成 ISSUE_大写编码：{c}")
            if re.search(r"源码|缺来源|缺资料|代码仓", r["名称"]):
                errors.append(f"{c}：资料缺口不是业务异常，写到附录 B")
            if "报错" not in r["现象"]:
                errors.append(f"{c}：现象要写明会不会报错")
            if "自己恢复" not in r["怎么处理"]:
                errors.append(f"{c}：怎么处理要写明能不能自己恢复")
        return errors

    def check_wording(self) -> list[str]:
        """What a script can only suspect."""
        warnings = []
        for p in self.plans:
            if p["类型"] == "CRON" and "时区" not in p["说明"]:
                warnings.append(f"2.3.{p['计划标识']}：说明中没有写时区；查不到的写“时区待核实”")
        linked = {x for r in self.rules.values() for x in r["生效步骤"].split("、")}
        warnings += [f"4.2 的步骤 {r['顺序']} 没有规则生效；循环范围、参数区间和状态前提都是规则，确实没有的写明理由" for r in self.steps if r["顺序"] not in linked]
        for r in self.issues:
            again = [x for x in re.split(r"[，。；\n]", r["怎么处理"]) if re.search(r"自动重试|下次[^，。；]{0,8}(?:重新|再次|会)(?:处理|查询|执行)?", x) and not re.search(r"不会|不再|不能|无法", x)]
            if re.search(r"不能自己恢复", r["怎么处理"]) and again and not re.search(r"补|改|修|清理|人工", r["怎么处理"]):
                warnings.append(f"{r['编码']}：写了不能自己恢复，又写“{again[0].strip()}”；下次运行会处理的就是能恢复")
        doing = " ".join(r["步骤"] + r["做什么"] + r["说明"] for r in self.steps)
        if re.search(r"释放[^，。]{0,12}锁|解锁", doing) and not re.search(r"加[^，。]{0,8}锁|获取[^，。]{0,8}锁|锁定", doing):
            warnings.append("步骤中有释放锁，没有加锁；补上在哪一步加锁、加不上怎么办")
        changes = list(dict.fromkeys(STATE_CHANGE.findall(doing + " ".join(o["结果去向"] for o in self.operations))))
        for a, b in changes:
            warnings += [f"状态“{x}”须写出原值和含义，如“0 待处理”" for x in (a, b) if not STATE_VALUE.fullmatch(x)]
            if b.endswith("中") and b not in {x for x, _ in changes}:
                warnings.append(f"“{b}”只有进入、没有离开；补上正常结束和程序中断后怎样离开")
        rules = [(f"3.1.{c}", r["规则描述"]) for c, r in self.rules.items()]
        steps = [(f"4.2.{r['顺序']}", " ".join((r["步骤"], r["做什么"], r["说明"]))) for r in self.steps]
        prose = [("2.2", self.description), ("4.1", "\n".join(self.paras)), *steps]
        for k, r in self.switches.items():
            for n in set(re.findall(r"(?<![\d.])(\d+)(?![\d.])", r["默认值"])):
                for at, said in prose + rules:
                    if bad := [s for s in re.split(r"[。；\n]", said) if re.search(rf"(?<![\d.]){n}(?![\d.])\s*(?:天|条|次|分钟|小时|个|日|张)", s) and not re.search(r"默认|配置", s)]:
                        warnings.append(f"{at} 把 {n} 写成固定值“{bad[0].strip()[:30]}”，它是 {k} 的默认值；写成“默认 {n}，可配置”")
        known = {r["参数编码"] for r in self.params} | set(self.switches) | {r["计划标识"] for r in self.plans}
        for at, said in [*prose, *((f"6.{r['编码']}", " ".join((r["现象"], r["数据状态"], r["怎么处理"]))) for r in self.issues)]:
            plain = LOCATION.sub("", re.sub(r"`[^`]*`", "", said))
            if raw := [x for x in IDENTIFIER.findall(plain) if x not in known and not x.startswith(("RULE_", "ISSUE_", "OP_"))]:
                warnings.append(f"{at} 有代码标识 {raw[:3]}，应换成业务说法；须写原值的加反引号")
            if at[0] in "24" and (m := EXPRESSION.search(plain)):
                warnings.append(f"{at} 有表达式“{m[0]}”，应换成业务说法")
        return list(dict.fromkeys(warnings))


class Background:
    """What the evidence file keeps for the task because V2 has no chapter for it."""

    def __init__(self, first: str, third: str):
        """first, third: sections 1 and 3 of the evidence file"""
        self.errors = []
        self.entry = {r["项"]: r["值"] for r in self.rows(third, ENTRY)}
        self.chain, self.relations = self.rows(third, CHAIN), self.rows(third, RELATIONS)
        self.size = {r["指标"]: r["值"] for r in self.rows(third, SIZE)}
        self.guide = self.rows(first, GUIDE)
        e = self.errors
        e += [f"第 3 节“入口代码来源”缺少“{p}”" for p in ENTRY_POINTS if not self.entry.get(p)]
        if not self.chain or not all(r["深度"].isdigit() for r in self.chain):
            e.append(f"第 3 节缺少调用链（表头为“{' | '.join(CHAIN)}”），深度须为数字")
        elif self.size.get("调用链最大深度", d := str(max(int(r["深度"]) for r in self.chain))) != d:
            e.append(f"代码规模的调用链最大深度与调用链不一致，应为 {d}")
        e += [f"代码规模的“{k}”不在模板中" for k in self.size if k not in SIZE_POINTS]
        e += [f"任务关系 {r['关系类型']} {r['目标']}：关系类型只能是 {'、'.join(RELATION_TYPES)}；读写由数据操作得出，不写在这里" for r in self.relations if r["关系类型"] not in RELATION_TYPES]
        if not self.relations and "没有任务关系" not in third:
            e.append("第 3 节没有任务关系时，写“没有任务关系”和查过哪里")
        if not 3 <= len(self.guide) <= 6:
            e.append("第 1 节的消费指引须有 3 到 6 行")

    def rows(self, text: str, header: list[str]) -> list[dict]:
        out = []
        for _, cells in _tables(text, header):
            if len(cells) != len(header) or not all(cells):
                self.errors.append(f"表“{' | '.join(header)}”的一行须填满 {len(header)} 列：{cells[0]}")
            out.append(dict(zip(header, (cells + [""] * len(header))[:len(header)])))
        return out

    def positions(self) -> set[str]:
        return {"架构", "关系"} | {f"关系.{r['关系类型']}.{r['目标']}" for r in self.relations}


# ---------- rendering ----------

def cited_evidence(task: TaskDoc, fm: dict, body: str) -> list[tuple[dict, list[str]]]:
    """[(evidence entry, chapters it supports)] in the order of the evidence file; what no chapter rests on stays out."""
    known, at = task.positions(), {}
    for c in parse_conclusions(body):
        for i in evidence_ids(c["evidence"]) if c["form"] == "fact" and c["state"] in ("已核实", "存在冲突", "待核实") else ():
            at.setdefault(i, set()).update(m[0] for p in split_list(c["at"]) if p in known and (m := re.match(r"\d(?:\.\d)?(?=\.|$)", p)))
    for chapter, rows in (("3.1", task.rules.values()), ("3.3", task.switches.values())):
        for r in rows:
            for i in evidence_ids(r["证据"]):
                at.setdefault(i, set()).add(chapter)
    # 5.OP_X and 6.ISSUE_X name chapters that have no sections
    return [(e, sorted(at[str(e.get("id"))])) for e in fm.get("evidence") or [] if at.get(str(e.get("id")))]


def place(e: dict) -> str:
    a, _, b = str(e.get("lines") or "").partition("-")
    lines = f"#L{a}-{b}" if b and b != a else f"#L{a}" if a else ""
    return f"{e.get('source')}\\" + str(e.get("path")).replace("/", "\\") + lines


def notes(text: str) -> list[str]:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return [f"- {x}" for x in lines] if len(lines) > 1 or re.match(r"RULE_\w+：", text) else lines


def render(task: TaskDoc, fm: dict, body: str, list_ref: list[str]) -> str:
    """The Markdown document. The same carrier and evidence file always give the same bytes."""
    d, cited, quotes = task.data, cited_evidence(task, fm, body), parse_evidence_table(body)
    number = {str(e["id"]): n for n, (e, _) in enumerate(cited, 1)}
    link = lambda cell: "、".join(f"附录 A#{number[i]}" for i in evidence_ids(cell) if i in number)
    used, cells = task.access(), lambda key: [list(r.values()) for r in task.t[key]]

    def table(key: str, rows: list, note: str = "") -> list[str]:
        return [*(md_table(TABLES[key], rows) if rows else []), *(["", *notes(note)] if rows and note else notes(note) if note else [] if rows else [f"{NONE}。"])]
    front = {"artifact_version": "v2", "class_code": "Job", "code": task.code, "name": task.name, "status": "mined", "strategy": "job.v2",
             "list_ref": list_ref[0] if len(list_ref) == 1 else list_ref, "missing": task.missing()}
    parts = {
        "## 1. 版本信息": table("versionRows", cells("versionRows")),
        "### 2.1 对账字段表": table("basicRows", cells("basicRows")),
        "### 2.2 任务描述": [task.description.strip()],
        "### 2.3 调度计划表": table("scheduleRows", cells("scheduleRows"), d.get("scheduleNote", "")),
        "### 2.4 任务参数表": table("paramRows", cells("paramRows"), d.get("paramNote", "")),
        "### 3.1 业务规则明细": table("ruleRows", [[*list(r.values())[:-1], link(r["证据"])] for r in task.rules.values()], d["ruleNote"]),
        "### 3.2 依赖实体": table("entityRows", [[t, r["中文名称"], used.get(t, ""), r["用途"]] for t, r in task.entities.items()]),
        "### 3.3 装配开关与配置": table("switchRows", [[*list(r.values())[:-1], link(r["证据"])] for r in task.switches.values()]),
        "## 4. 执行逻辑": md_table(LOGIC, [["逻辑编码", d["logicKey"]], ["逻辑名称", d["logicName"]]]),
        "### 4.1 执行入口与数据处理范围": "\n\n".join(x.strip() for x in task.paras).split("\n"),
        "### 4.2 处理步骤顺序表": table("stepRows", cells("stepRows")),
        "## 5. 数据操作": table("dataOpRows", cells("dataOpRows"), d["deleteNote"]),
        "## 6. 异常诊断": table("issueRows", cells("issueRows"), d["issueNote"]),
        "## 附录 A 证据": md_table(APPENDIX, [[n, e.get("kind"), place(e), quotes.get(str(e["id"]), {}).get("quote", ""), " / ".join(at)] for n, (e, at) in enumerate(cited, 1)]) if cited else [f"{NONE}。"],
        "## 附录 B 待澄清": [f"- {' '.join(x.split())}" for x in task.questions] or [f"{NONE}。"],
    }
    out = ["---", *yaml.safe_dump(front, allow_unicode=True, sort_keys=False, default_flow_style=None, width=10**6).splitlines(), "---", f"# {task.code}（{task.name}）", ""]
    if d.get("intro"):
        out += [f"> {' '.join(d['intro'].split())}", ""]
    for h in HEADINGS:
        out += [h, ""] + ([*parts[h], ""] if h in parts else [])
    return "\n".join(out).rstrip("\n") + "\n"


def lint(raw: bytes, name: str) -> list[str]:
    """A finished document against V2, without its carrier."""
    errors = []
    if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        errors.append("须为 UTF-8，不带 BOM，换行用 LF")
    text = raw.decode("utf-8-sig", "replace").replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    try:
        front, body = (yaml.safe_load(m[1]), m[2]) if m else ({}, text)
    except yaml.YAMLError:
        front, body = {}, m[2]
    front = front if isinstance(front, dict) else {}
    if list(front) != FRONT:
        errors.append(f"文件头须依次为 {'、'.join(FRONT)}")
    if name != file_name(str(front.get("code"))) + ".md":
        errors.append(f"文件名须为 {file_name(str(front.get('code')))}.md")
    lines = body.splitlines()
    if not lines or lines[0] != f"# {front.get('code')}（{front.get('name')}）":
        errors.append("正文第一行须为“# 编码（名称）”")
    if (got := [l for l in lines if re.match(r"#{2,3} ", l)]) != HEADINGS:
        errors.append(f"章节须依次为 8 章、9 小节，差异：{sorted(set(got) ^ set(HEADINGS)) or '顺序不同'}")
        return errors
    spots = [lines.index(h) for h in HEADINGS] + [len(lines)]
    part = {h: "\n".join(lines[a + 1:b]) for h, a, b in zip(HEADINGS, spots, spots[1:])}

    def rows(heading: str, header: list[str], needed: bool = False) -> list[list[str]]:
        found = [c for _, c in _tables(part[heading], header)]
        lone = [l for l in part[heading].splitlines() if l.startswith("|")]
        if lone and split_row(lone[0]) != header or needed and not found:
            errors.append(f"“{heading.lstrip('# ')}”的表头须为 {' | '.join(header)}，且不能为空")
        errors.extend(f"“{heading.lstrip('# ')}”有一行是 {len(c)} 列，应为 {len(header)} 列" for c in found if len(c) != len(header))
        return [c for c in found if len(c) == len(header)]
    t = {k: rows(h, TABLES[k], k in ("versionRows", "basicRows", "stepRows")) for k, h in
         (("versionRows", HEADINGS[0]), ("basicRows", HEADINGS[2]), ("scheduleRows", HEADINGS[4]), ("paramRows", HEADINGS[5]), ("ruleRows", HEADINGS[7]), ("entityRows", HEADINGS[8]),
          ("switchRows", HEADINGS[9]), ("stepRows", HEADINGS[12]), ("dataOpRows", HEADINGS[13]), ("issueRows", HEADINGS[14]))}
    rows(HEADINGS[10], LOGIC, True)
    proof = rows(HEADINGS[15], APPENDIX)
    if [r[0] for r in t["versionRows"]] != VERSION_ITEMS:
        errors.append(f"版本信息须依次为 {'、'.join(VERSION_ITEMS)}")
    if [r[0] for r in t["basicRows"]] != list(BASIC):
        errors.append(f"对账字段须依次为 {'、'.join(BASIC)}")
    steps = [r[0] for r in t["stepRows"]]
    if steps != [str(n) for n in range(1, len(steps) + 1)]:
        errors.append("4.2 的顺序须从 1 连续递增")
    errors += [f"{r[0]} 的生效步骤 {x} 不在 4.2 中" for r in t["ruleRows"] for x in r[3].split("、") if x not in steps]
    named, used = {r[0] for r in t["entityRows"]}, {x.strip() for r in t["dataOpRows"] for x in r[2].split("、")}
    used = used - {ALL_ENTITIES} | (named if ALL_ENTITIES in used else set())
    errors += [f"{x} 在 3.2 和 5 中只出现一处" for x in sorted(named ^ used)]
    if [r[0] for r in proof] != [str(n) for n in range(1, len(proof) + 1)]:
        errors.append("附录 A 的编号须从 1 连续递增")
    for r in proof:
        if not re.fullmatch(r"(?:\d(?:\.\d)?|附录 [AB])(?: / (?:\d(?:\.\d)?|附录 [AB]))*", r[4]):
            errors.append(f"附录 A#{r[0]} 的支持章节写成“3.1 / 5”")
    for r in t["ruleRows"] + t["switchRows"]:
        if not re.fullmatch(r"附录 A#\d+(?:、附录 A#\d+)*", r[4]) or any(int(n) > len(proof) for n in re.findall(r"#(\d+)", r[4])):
            errors.append(f"{r[0]} 的证据须为附录 A 中有的编号，如“附录 A#1”")
    if not part[HEADINGS[16]].strip():
        errors.append(f"附录 B 没有内容时写“{NONE}。”")
    return errors
