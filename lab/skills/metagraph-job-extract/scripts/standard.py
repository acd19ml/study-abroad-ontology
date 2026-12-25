"""The task document format: ScheduledTask of the enterprise semantic standard (V0.3 review draft).

Chapter 1 holds the structured data as one YAML block; the other chapters expand it, one section per listed item.
Rules are described in references/doc-template.md; keep the two in sync.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from common import _tables

STANDARD_VERSION = "0.3"
# field -> (type, required)
MAIN = {"code": ("text", True), "name": ("text", True), "nameEn": ("text", False), "description": ("text", True),
        "aliases": ("texts", False), "tags": ("texts", False), "productCode": ("text", False),
        "applicationCode": ("text", True), "businessObject": ("text", False), "taskType": ("text", False),
        "category": ("text", False), "carrier": ("text", False), "switchConfig": ("text", False),
        "scheduling": ("rows", True), "parameters": ("rows", True), "relatedEntities": ("rows", True),
        "relatedConfigurations": ("rows", True), "processingLogic": ("map", True),
        "dataOperations": ("rows", True), "potentialIssues": ("rows", True)}
SCHEDULING = {"scheduleKey": ("text", True), "scheduleType": ("text", True), "scheduleExpression": ("text", False),
              "scheduleDescription": ("text", True), "timeZone": ("text", False), "configurationSource": ("text", True),
              "enabled": ("bool", False), "parameterBindings": ("map", False)}
PARAMETERS = {"code": ("text", True), "name": ("text", True), "description": ("text", True), "dataType": ("text", True),
              "required": ("bool", False), "defaultValue": ("any", False), "valueRange": ("text", False)}
ENTITIES = {"tableName": ("text", True), "entityName": ("text", True), "entityCode": ("text", False), "extensionTables": ("texts", False),
            "roles": ("texts", True), "access": ("text", True), "keyAttributes": ("texts", False), "description": ("text", True)}
CONFIGURATIONS = {"configKey": ("text", True), "configName": ("text", True), "configType": ("text", True), "applicableScope": ("text", False),
                  "valueRange": ("text", True), "description": ("text", True), "misconfigurationImpact": ("text", True), "pageCode": ("text", False)}
LOGIC = {"logicKey": ("text", True), "logicName": ("text", True), "description": ("text", True), "tags": ("texts", False)}
DATA_OPERATIONS = {"code": ("text", True), "name": ("text", True), "tableName": ("text", True), "action": ("text", True),
                   "description": ("text", True), "tags": ("texts", False)}
ISSUES = {"problemKey": ("text", True), "problemName": ("text", True), "errorCode": ("text", False), "description": ("text", True), "tags": ("texts", False)}
# list field -> (its key, fields of one row, field holding the title, chapter, points every section must cover)
ROWS = {"scheduling": ("scheduleKey", SCHEDULING, None, "三", ("启动时间", "处理范围", "生效情况")),
        "parameters": ("code", PARAMETERS, "name", "四", ("作用", "取值", "不传时")),
        "relatedEntities": ("tableName", ENTITIES, "entityName", "五", ("在任务中的作用", "用到的数据", "与其他数据的关系")),
        "relatedConfigurations": ("configKey", CONFIGURATIONS, "configName", "六", ("控制什么", "怎样匹配", "各取值的结果", "未配置或配错")),
        "dataOperations": ("code", DATA_OPERATIONS, "name", "十", ("实体与操作", "操作条件", "频次", "失败影响")),
        "potentialIssues": ("problemKey", ISSUES, "problemName", "十二", ("现象", "发生条件", "错误码", "数据状态", "怎么处理"))}
ENUMS = {("scheduling", "scheduleType"): ("CRON", "FIXED_RATE", "FIXED_DELAY", "ONE_TIME", "CALENDAR", "OTHER"),
         ("relatedEntities", "roles"): ("TARGET", "CRITERIA", "RESULT", "REFERENCE"),
         ("relatedEntities", "access"): ("READ", "WRITE", "READ_WRITE"),
         ("relatedConfigurations", "configType"): ("LOOKUP", "VALUE_LIST", "CONFIG_ITEM", "OTHER"),
         ("dataOperations", "action"): ("READ", "INSERT", "UPDATE", "DELETE")}
TABLE = re.compile(r"(?:object:\S+|[^\sA-Z]+)")  # object:X while only the object name of a query is known
CATEGORIES = ("PERIOD", "REF")
TYPES = {"text": (str, "文本；数字、日期等须加引号"), "texts": (list, "文本列表"), "rows": (list, "列表"),
         "map": (dict, "键值对象"), "bool": (bool, "true 或 false")}
UNKNOWN_WORDS = {"未知", "待核实", "待采集", "待确认", "未核实", "不详", "无", "-", "—", "N/A", "TBD", "UNKNOWN"}

CHAPTERS = {"一": "结构化信息", "二": "业务概述", "三": "调度计划", "四": "任务参数", "五": "关联实体与表", "六": "关联配置",
            "七": "数据处理范围", "八": "业务处理流程图", "九": "详细业务处理逻辑", "十": "数据操作", "十一": "状态变化",
            "十二": "特殊场景及异常处理", "十三": "重跑与恢复", "十四": "执行结果及业务影响"}
NUMBERS = {c: n for n, c in enumerate(CHAPTERS, 1)}
OPTIONAL_CHAPTERS = {"八", "十一"} | {row[3] for row in ROWS.values()}  # the latter follow their lists
# fixed sections: chapter -> {number: (title, main field that calls for it, None when always there)}
FIXED = {"二": {"2.1": ("业务目的", None), "2.2": ("触发与前提", None), "2.3": ("数据载体与归属", "carrier"), "2.4": ("装配开关", "switchConfig")},
         "十三": {"13.1": ("失败影响范围", None), "13.2": ("能否重新执行", None), "13.3": ("是否自动重试", None), "13.4": ("重复执行的影响", None)}}
STATE_POINTS = ("触发方", "触发条件", "生效时点", "后续影响")
CHAPTER_HEAD = re.compile(r"([一二三四五六七八九十]+)、")
ITEM_HEAD = re.compile(r"(\d+\.\d+)\s+【(.+?)】\s*(\S.*)")
STEP_HEAD = re.compile(r"(9\.\d+)\s+\S")
STATE_HEAD = re.compile(r"(11\.\d+)\s+\S.*→\s*\S.*")
RULE_HEAD = re.compile(r"【(RULE_[A-Z0-9_]+)】\s*(\S.*)")
RULE_ATTRS = {"规则描述": None, "规则分类": {"VALIDATION", "CONSTRAINT", "CALCULATION", "ASSIGNMENT"},
              "规则颗粒度": {"ATTRIBUTE", "ENTITY", "ACTIVITY", "OTHER"}, "适用范围": {"STANDARD", "TENANT"}, "标签": None}
RULE_PARTS = ["适用条件", "规则内容", "补充口径", "规则结果", "错误信息与算例"]
RULE_REQUIRED = {"规则描述", "规则分类"}, {"适用条件", "规则内容", "规则结果"}
ATTRIBUTE_HEAD = "关联实体属性"
ATTRIBUTE_HEADER = ["实体编码", "实体名称", "属性编码", "属性名称", "属性类型", "参与说明"]
ATTRIBUTE_REQUIRED = ("实体名称", "属性名称", "参与说明")
IDENTIFIER = re.compile(r"\b(?:[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|\w+_\w+)\b")
RAW_CHAPTERS = {"一", "十二"}  # raw identifiers are expected here


def rows(fields: dict, name: str) -> list[dict]:
    value = fields.get(name)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def points(text: str) -> set[str]:
    """Bold labels that start a paragraph and are followed by text."""
    return set(re.findall(r"^\*\*([^*\n]+)\*\*[ \t　]*\S", text, re.M))


class TaskDoc:
    def __init__(self, path: str | Path):
        self.lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.heads: list[tuple[int, int, str]] = []  # (0-based line, level, text), fenced code ignored
        fenced, blocks = False, []
        for i, line in enumerate(self.lines):
            if line.startswith("```"):
                fenced = not fenced
                if fenced:
                    blocks.append([i, line.strip(), ""])
                else:
                    blocks[-1][2] = "\n".join(self.lines[blocks[-1][0] + 1:i])
            elif not fenced and (m := re.match(r"(#{1,6})\s+(.*\S)", line)):
                self.heads.append((i, len(m[1]), m[2]))
        self.problem, self.fields = "", {}
        found = [b for b in blocks if b[1] == "```yaml"]
        if len(found) != 1 or fenced:
            self.problem = "“一、结构化信息”须有且只有一个完整的 yaml 代码块"
        else:
            try:
                data = yaml.safe_load(found[0][2])
                self.fields = data if isinstance(data, dict) else {}
                self.problem = "" if self.fields else "结构化信息须为键值对象"
            except yaml.YAMLError as e:
                self.problem = f"结构化信息不是合法的 YAML：{str(e).splitlines()[0]}"
        self.yaml_line = found[0][0] if found else -1
        self.logic = self.fields.get("processingLogic") if isinstance(self.fields.get("processingLogic"), dict) else {}
        self.chapters, self.steps, self.rules, self.sections = [], {}, {}, {}  # sections: chapter -> [(title, text)]
        chapter = step = None
        self.misplaced = []
        for i, lv, t in self.heads:
            if lv == 1:
                m = CHAPTER_HEAD.match(t)
                chapter, step = m[1] if m else None, None
                if chapter in CHAPTERS:
                    self.chapters.append(chapter)
                    self.sections.setdefault(chapter, [])
            elif m := RULE_HEAD.match(t):
                if lv != 4 or step is None:
                    self.misplaced.append(m[1])
                else:
                    self.steps[step].append(m[1])
                self.rules.setdefault(m[1], []).append(self.section(i, lv))
            elif lv == 2 and chapter in self.sections:
                self.sections[chapter].append((t, self.section(i, lv)))
                if chapter == "九" and (m := STEP_HEAD.match(t)):
                    step = m[1]
                    self.steps.setdefault(step, [])

    def section(self, start: int, level: int) -> str:
        end = next((i for i, lv, _ in self.heads if i > start and lv <= level), len(self.lines))
        return "\n".join(self.lines[start + 1:end])

    # ---------- positions the evidence file may point at ----------

    def positions(self) -> set[str]:
        out = set(MAIN) | {f"processingLogic.{f}" for f in LOGIC} | {"关系"}
        for name, (key, spec, *_) in ROWS.items():
            for r in rows(self.fields, name):
                out |= {f"{name}.{r.get(key)}"} | {f"{name}.{r.get(key)}.{f}" for f in spec}
        out |= {f"第{c}章" for c in self.chapters} | {f"步骤 {s}" for s in self.steps} | set(self.rules)
        return out | {t.split()[0] for c in ("二", "十一", "十三") for t, _ in self.sections.get(c, [])}

    def need_evidence(self) -> list[tuple[str, set[str]]]:
        """[(what, acceptable positions)]; a field below a row or a rule below a step also counts."""
        out = [(f, {f}) for f in ("name", "nameEn", "description", "aliases", "productCode", "businessObject", "taskType",
                                  "category", "carrier", "switchConfig") if self.fields.get(f)]
        out += [(p, {p}) for n, row in ROWS.items() for p in (f"{n}.{r.get(row[0])}" for r in rows(self.fields, n))]
        out += [(f"第{c}章", {f"第{c}章"}) for c in self.chapters if c in ("七", "十四")]
        out += [(n, {n}) for c in ("二", "十一", "十三") for n in (t.split()[0] for t, _ in self.sections.get(c, []))]
        out += [(f"步骤 {s}", {f"步骤 {s}", *rules}) for s, rules in self.steps.items()]
        return out + [(r, {r}) for r in self.rules]

    # ---------- checks ----------

    def check(self, open_positions: set[str]) -> tuple[list[str], list[str], bool]:
        """open_positions: what the evidence file records as not verified. Returns errors, warnings, any required value missing."""
        if self.problem:
            return [self.problem], [], False
        errors, warnings = [], []
        missing = False

        def fields(where: str, data, spec: dict) -> None:
            nonlocal missing
            prefix = f"{where}." if where else ""
            if not isinstance(data, dict):
                errors.append(f"{where}：须为键值对象")
                return
            for extra in [k for k in data if k not in spec]:
                errors.append(f"{prefix}{extra}：标准中没有这个字段" + ("；详细内容写在正文对应的小节" if extra in ("content", "usage") else ""))
            for f, (kind, required) in spec.items():
                at = prefix + f
                if f not in data:
                    if required and kind == "rows":
                        errors.append(f"{at}：必须列出；确认没有或尚未查到都写 []，在证据文件说明")
                    elif required and at in open_positions:
                        missing = True
                    elif required:
                        errors.append(f"{at}：必填；查不到时在证据文件中把这个位置写成“待核实”，不要猜")
                    continue
                v = data[f]
                if kind != "any":
                    want, label = TYPES[kind]
                    if not isinstance(v, want) or (kind == "texts" and not all(isinstance(x, str) for x in v)):
                        errors.append(f"{at}：须为{label}")
                        continue
                    if v in ("", {}) or (v == [] and kind == "texts"):
                        errors.append(f"{at}：为空，没有内容就省略这个字段")
                    elif kind == "text" and v.strip().upper() in UNKNOWN_WORDS:
                        errors.append(f"{at}：不写“{v}”；省略这个字段，在证据文件中写明缺口")

        fields("", self.fields, MAIN)
        if "processingLogic" in self.fields:
            fields("processingLogic", self.fields["processingLogic"], LOGIC)
        for name, (key, spec, *_) in ROWS.items():
            seen = set()
            for i, r in enumerate(self.fields.get(name) if isinstance(self.fields.get(name), list) else [], 1):
                k = r.get(key) if isinstance(r, dict) else None
                fields(f"{name}.{k or f'第 {i} 行'}", r, spec)
                if k and k in seen:
                    errors.append(f"{name}.{k}：重复")
                seen.add(k)
        for (name, f), allowed in ENUMS.items():
            for r in rows(self.fields, name):
                v = r.get(f)
                if set(v if isinstance(v, list) else [v]) - {None, *allowed}:
                    errors.append(f"{name}.{r.get(ROWS[name][0])}.{f}：只能是 {'、'.join(allowed)}")
        if self.fields.get("category") not in (None, *CATEGORIES):
            errors.append(f"category：只能是 {'、'.join(CATEGORIES)}")
        codes = {r.get("code") for r in rows(self.fields, "parameters")}
        for p in rows(self.fields, "scheduling"):
            at, kind = f"scheduling.{p.get('scheduleKey')}", p.get("scheduleType")
            if kind not in (None, "OTHER") and "scheduleExpression" not in p and f"{at}.scheduleExpression" not in open_positions:
                errors.append(f"{at}.scheduleExpression：类型已知，须原样写出表达式或占位符")
            bindings = p.get("parameterBindings")
            for b in bindings if isinstance(bindings, dict) else {}:
                if b not in codes:
                    errors.append(f"{at}.parameterBindings：{b} 没有在 parameters 中定义")
            for f, note in (("timeZone", "时区"), ("enabled", "启用状态")):
                if f not in p and f"{at}.{f}" not in open_positions and not (f == "timeZone" and kind in ("FIXED_RATE", "FIXED_DELAY")):
                    warnings.append(f"{at}：没有{note}，也没有在证据文件中写明缺口（位置 {at}.{f}）")
        errors += self.check_links(open_positions)
        errors += self.check_body()

        known = {str(r.get(row[0])) for n, row in ROWS.items() for r in rows(self.fields, n)}
        known |= {x for r in rows(self.fields, "relatedEntities") for x in (*IDENTIFIER.findall(f"{r.get('tableName')} {r.get('extensionTables')}"), str(r.get("entityCode")), *(r.get("keyAttributes") or []))}
        raw = {n for i, lv, t in self.heads for n in range(i, i + 1 + len(self.section(i, lv).splitlines()))
               if t == ATTRIBUTE_HEAD or (lv == 1 and t.split("、")[0] in RAW_CHAPTERS)}
        texts = [("description", self.fields.get("description")), ("processingLogic.description", self.logic.get("description")),
                 *((f"第 {n} 行", l) for n, l in enumerate(self.lines, 1) if n - 1 not in raw)]
        for where, text in texts:
            found = [x for x in IDENTIFIER.findall(str(text or "")) if x not in known and not x.startswith(("RULE_", "TASK_"))]
            if found:
                warnings.append(f"{where}有代码标识 {found[:3]}，应换成业务说法，原始标识写到证据文件")
        return errors, warnings, missing

    def check_links(self, open_positions: set[str]) -> list[str]:
        """Entities, operations, configurations and the switch must agree with each other."""
        errors, used = [], {}
        entities = {e.get("tableName"): e for e in rows(self.fields, "relatedEntities")}
        for o in rows(self.fields, "dataOperations"):
            used.setdefault(o.get("tableName"), set()).add("READ" if o.get("action") == "READ" else "WRITE")
            if o.get("tableName") and o["tableName"] not in entities:
                errors.append(f"dataOperations.{o.get('code')}.tableName：{o['tableName']} 没有在 relatedEntities 中登记")
        for code, e in entities.items():
            at = f"relatedEntities.{code}"
            done = used.get(code, set())
            if not done:
                errors.append(f"{at}：没有对应的 dataOperations")
            elif e.get("access") and set(re.findall("READ|WRITE", e["access"])) != done:
                errors.append(f"{at}.access：与 dataOperations 中的读写不一致")
            if not TABLE.fullmatch(str(code)):
                errors.append(f"{at}：表名统一用小写，不含空格；只知道查询中的对象名时写 object:对象名")
            if str(code).startswith("object:") and f"{at}.tableName" not in open_positions:
                errors.append(f"{at}：还没有查到表名，须在证据文件写明缺口（位置 {at}.tableName）")
        switch = str(self.fields.get("switchConfig") or "")
        if switch and not any(str(c.get("configKey")) in switch for c in rows(self.fields, "relatedConfigurations")):
            errors.append("switchConfig 中的开关没有在 relatedConfigurations 中登记")
        return errors

    def check_body(self) -> list[str]:
        errors = []
        titles = [t for _, lv, t in self.heads if lv == 1]
        errors += [f"一级标题不在模板中：{t}" for t in titles if t not in {f"{k}、{v}" for k, v in CHAPTERS.items()}]
        errors += [f"缺少“{k}、{v}”" for k, v in CHAPTERS.items() if k not in OPTIONAL_CHAPTERS and k not in self.chapters]
        order = [NUMBERS[c] for c in self.chapters]
        if order != sorted(set(order)):
            errors.append("章节重复或顺序与模板不一致")
        first = self.heads[0][0] if self.heads else len(self.lines)
        if any(l.strip() for l in self.lines[:first]):
            errors.append("文档须从“# 一、结构化信息”开始，前面不写其他内容")
        second = next((i for i, lv, t in self.heads if lv == 1 and not t.startswith("一、")), len(self.lines))
        if self.yaml_line > second:
            errors.append("yaml 代码块须写在“一、结构化信息”中")
        for i, lv, t in self.heads:
            if lv <= 2 and not self.section(i, lv).strip():
                errors.append(f"“{t}”没有内容；不适用的章节整章省略")
            if lv == 1 and t.startswith("八、") and "```mermaid" not in self.section(i, lv):
                errors.append("“八、业务处理流程图”没有 Mermaid 图；不需要就省略这一章")
            if t.startswith("【") and not RULE_HEAD.match(t):
                errors.append(f"规则标题须写成“#### 【RULE_大写编码】规则名称”：{t}")
        errors += self.check_expansion()
        if "九" in self.chapters and not self.steps:
            errors.append("第九章没有步骤，须用“## 9.1 业务步骤名称”")
        errors += [f"{r}：规则须用四级标题写在第九章的步骤下" for r in self.misplaced]
        for n, line in enumerate(self.lines):
            if re.fullmatch(r"\s*\|(?:\s*:?-+:?\s*\|)+\s*", line) and not (n + 1 < len(self.lines) and self.lines[n + 1].lstrip().startswith("|")):
                errors.append(f"第 {n + 1} 行是空表，没有内容就不写")
            if "〔编号" in line:
                errors.append(f"第 {n + 1} 行有证据标记，证据只写在证据文件中")
        for code, texts in self.rules.items():
            if len(texts) > 1:
                errors.append(f"{code}：规则编码重复")
            errors += [f"{code}：{e}" for e in self.check_rule(texts[0])]
        return errors

    def check_expansion(self) -> list[str]:
        """Every listed item has its own section, in the same order, covering the fixed points; nothing else is in the chapter."""
        errors = []

        def covers(title: str, text: str, need) -> None:
            if lost := [p for p in need if p not in points(text)]:
                errors.append(f"“{title}”缺少要点：{'、'.join(lost)}")

        for name, (key, _, title, chapter, need) in ROWS.items():
            listed, sections = rows(self.fields, name), self.sections.get(chapter)
            if not listed or sections is None:
                if listed:
                    errors.append(f"{name} 有 {len(listed)} 项，缺少“{chapter}、{CHAPTERS[chapter]}”")
                elif sections is not None:
                    errors.append(f"{name} 为空，须省略“{chapter}、{CHAPTERS[chapter]}”")
                continue
            found = []
            for t, text in sections:
                m = ITEM_HEAD.fullmatch(t)
                if not m:
                    errors.append(f"第{chapter}章的小节标题须写成“## {NUMBERS[chapter]}.1 【编码】名称”：{t}")
                    continue
                found.append(m[2])
                item = next((r for r in listed if str(r.get(key)) == m[2]), None)
                if item and title and item.get(title) and m[3] != item[title]:
                    errors.append(f"“{t}”的名称与 {name} 中的“{item[title]}”不一致")
                covers(t, text, need)
            want = [str(r.get(key)) for r in listed]
            errors += [f"{name}.{c}：第{chapter}章没有展开，每一项须单独成节" for c in want if c not in found]
            errors += [f"第{chapter}章的 {c} 没有在 {name} 中登记" for c in found if c not in want]
            if sorted(found) == sorted(want) and found != want:
                errors.append(f"第{chapter}章的小节顺序与 {name} 不一致")

        for chapter, spec in FIXED.items():
            if chapter in self.sections:
                want = [f"{n} {t}" for n, (t, f) in spec.items() if f is None or self.fields.get(f)]
                if [t for t, _ in self.sections[chapter]] != want:
                    errors.append(f"第{chapter}章的小节须依次为 {want}")
        for t, text in self.sections.get("十一", []):
            if not STATE_HEAD.fullmatch(t):
                errors.append(f"第十一章的小节标题须写成“## 11.1 起始状态 → 目标状态”：{t}")
            covers(t, text, STATE_POINTS)
        for chapter in ("三", "四", "五", "六", "九", "十", "十一", "十二"):
            numbers = [t.split()[0] for t, _ in self.sections.get(chapter, [])]
            if numbers != [f"{NUMBERS[chapter]}.{n}" for n in range(1, len(numbers) + 1)]:
                errors.append(f"第{chapter}章的小节编号须从 {NUMBERS[chapter]}.1 连续排列：{numbers}")
            elif not numbers and chapter == "十一" and chapter in self.chapters:
                errors.append("第十一章须一次状态变化一节")
        for i, lv, t in self.heads:
            if lv == 1 and t.split("、")[0] in {"二", "三", "四", "五", "六", "九", "十", "十一", "十二", "十三"}:
                if self.section(i, 2).strip():
                    errors.append(f"“{t}”的内容须写在小节中，章标题下不直接写")
        return errors

    @staticmethod
    def check_rule(text: str) -> list[str]:
        errors = []
        attrs = {c[0]: c[1] if len(c) > 1 else "" for _, c in _tables(text, ["属性", "内容"])}
        need_attrs, need_parts = RULE_REQUIRED
        for k, v in attrs.items():
            if k not in RULE_ATTRS:
                errors.append(f"属性表中的“{k}”不在标准中")
            elif not v:
                errors.append(f"“{k}”为空，按需的属性没有内容就不写")
            elif RULE_ATTRS[k] and v not in RULE_ATTRS[k]:
                errors.append(f"“{k}”只能是 {'、'.join(sorted(RULE_ATTRS[k]))}")
        errors += [f"属性表缺少“{k}”" for k in RULE_ATTRS if k in need_attrs and k not in attrs]
        text, listed, attributes = text.partition(f"##### {ATTRIBUTE_HEAD}")
        if listed:
            used = [dict(zip(ATTRIBUTE_HEADER, c)) for _, c in _tables(attributes, ATTRIBUTE_HEADER)]
            if not used:
                errors.append(f"“{ATTRIBUTE_HEAD}”没有内容或表头与标准不一致；没有就省略这一小节")
            errors += [f"“{ATTRIBUTE_HEAD}”第 {n} 行缺少“{k}”" for n, r in enumerate(used, 1) for k in ATTRIBUTE_REQUIRED if not r.get(k)]
        _, found, content = text.partition("##### 规则内容")
        if not found:
            errors.append("缺少“##### 规则内容”")
        at = {p: m.start() for p in RULE_PARTS if (m := re.search(rf"^\*\*{p}\*\*[ \t　]*\S", content, re.M))}
        errors += [f"缺少“**{p}**”" for p in RULE_PARTS if p in need_parts and p not in at]
        if list(at.values()) != sorted(at.values()):
            errors.append(f"规则内容的顺序须为 {'、'.join(RULE_PARTS)}")
        return errors
