"""The task document format: ScheduledTask of the enterprise semantic standard (V0.1 review draft).

The front matter holds the main class; the Markdown body is processingLogic.content.
Rules are described in references/doc-template.md; keep the two in sync.
"""
from __future__ import annotations

import re
from pathlib import Path

from common import _tables, read_doc

# field -> (type, required)
MAIN = {"code": ("text", True), "name": ("text", True), "nameEn": ("text", False), "description": ("text", True),
        "aliases": ("texts", False), "tags": ("texts", False), "productCode": ("text", False),
        "applicationCode": ("text", True), "businessObject": ("text", False), "taskType": ("text", False),
        "category": ("text", False), "carrier": ("text", False), "switchConfig": ("text", False),
        "scheduling": ("rows", False), "parameters": ("rows", False), "processingLogic": ("map", True),
        "dataOperations": ("rows", False), "potentialIssues": ("rows", False)}
SCHEDULING = {"scheduleKey": ("text", True), "scheduleType": ("text", True), "scheduleExpression": ("text", False),
              "scheduleDescription": ("text", True), "timeZone": ("text", False), "configurationSource": ("text", True),
              "enabled": ("bool", False), "parameterBindings": ("map", False), "content": ("text", False)}
PARAMETERS = {"code": ("text", True), "name": ("text", True), "description": ("text", True), "dataType": ("text", True),
              "required": ("bool", False), "defaultValue": ("any", False), "valueRange": ("text", False), "usage": ("text", False)}
LOGIC = {"logicKey": ("text", True), "logicName": ("text", True), "description": ("text", True), "tags": ("texts", False)}
DATA_OPERATIONS = {"code": ("text", True), "name": ("text", True), "description": ("text", True), "content": ("text", True), "tags": ("texts", False)}
ISSUES = {"problemKey": ("text", True), "problemName": ("text", True), "description": ("text", True), "content": ("text", True), "tags": ("texts", False)}
# list field -> (its key, fields of one row)
ROWS = {"scheduling": ("scheduleKey", SCHEDULING), "parameters": ("code", PARAMETERS),
        "dataOperations": ("code", DATA_OPERATIONS), "potentialIssues": ("problemKey", ISSUES)}
CATEGORIES = ("PERIOD", "REF")
TYPES = {"text": (str, "文本；数字、日期等须加引号"), "texts": (list, "文本列表"), "rows": (list, "列表"),
         "map": (dict, "键值对象"), "bool": (bool, "true 或 false")}
SCHEDULE_TYPES = ("CRON", "FIXED_RATE", "FIXED_DELAY", "ONE_TIME", "CALENDAR", "OTHER")
UNKNOWN_WORDS = {"未知", "待核实", "待采集", "待确认", "不详", "无", "-", "—", "N/A", "TBD", "UNKNOWN"}

CHAPTERS = {"一": "业务概述", "二": "数据处理范围", "三": "业务处理流程图", "四": "详细业务处理逻辑",
            "五": "状态变化", "六": "特殊场景及异常处理", "七": "执行结果及业务影响"}
OPTIONAL_CHAPTERS = {"三", "五", "六"}
RULE_HEAD = re.compile(r"【(RULE_[A-Z0-9_]+)】\s*(\S.*)")
STEP_HEAD = re.compile(r"(4\.\d+)\s+\S")
RULE_ATTRS = {"规则描述": None, "规则分类": {"VALIDATION", "CONSTRAINT", "CALCULATION", "ASSIGNMENT"},
              "规则颗粒度": {"ATTRIBUTE", "ENTITY", "ACTIVITY", "OTHER"}, "适用范围": {"STANDARD", "TENANT"}, "标签": None}
RULE_PARTS = ["适用条件", "规则内容", "补充口径", "规则结果", "错误信息与算例"]
RULE_REQUIRED = {"规则描述", "规则分类"}, {"适用条件", "规则内容", "规则结果"}
ATTRIBUTE_HEAD = "关联实体属性"
ATTRIBUTE_HEADER = ["实体编码", "实体名称", "属性编码", "属性名称", "属性类型", "参与说明"]
ATTRIBUTE_REQUIRED = ("实体名称", "属性名称", "参与说明")
IDENTIFIER = re.compile(r"\b(?:[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|\w+_\w+)\b")


def rows(fields: dict, name: str) -> list[dict]:
    value = fields.get(name)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


class TaskDoc:
    def __init__(self, path: str | Path):
        self.fields, self.body = read_doc(path)
        self.logic = self.fields.get("processingLogic") if isinstance(self.fields.get("processingLogic"), dict) else {}
        self.lines = self.body.splitlines()
        self.heads: list[tuple[int, int, str]] = []  # (0-based line, level, text), fenced code ignored
        fenced = False
        for i, line in enumerate(self.lines):
            if line.lstrip().startswith("```"):
                fenced = not fenced
            elif not fenced and (m := re.match(r"(#{1,6})\s+(.*\S)", line)):
                self.heads.append((i, len(m[1]), m[2]))
        self.chapters = [m[1] for _, lv, t in self.heads if lv == 1 and (m := re.match(r"([一二三四五六七])、", t))]
        self.steps, self.rules = {}, {}  # step -> its rules; rule -> text
        chapter = step = None
        self.misplaced = []
        for i, lv, t in self.heads:
            if lv == 1:
                chapter, step = t[:1], None
            elif chapter == "四" and lv == 2 and (m := STEP_HEAD.match(t)):
                step = m[1]
                self.steps.setdefault(step, [])
            elif m := RULE_HEAD.match(t):
                if lv != 4 or step is None:
                    self.misplaced.append(m[1])
                else:
                    self.steps[step].append(m[1])
                self.rules.setdefault(m[1], []).append(self.section(i, lv))

    def section(self, start: int, level: int) -> str:
        end = next((i for i, lv, _ in self.heads if i > start and lv <= level), len(self.lines))
        return "\n".join(self.lines[start + 1:end])

    # ---------- positions the evidence file may point at ----------

    def positions(self) -> set[str]:
        out = set(MAIN) | {f"processingLogic.{f}" for f in LOGIC} | {"关系"}
        for name, (key, spec) in ROWS.items():
            for r in rows(self.fields, name):
                out |= {f"{name}.{r.get(key)}"} | {f"{name}.{r.get(key)}.{f}" for f in spec}
        return out | {f"第{c}章" for c in self.chapters} | {f"步骤 {s}" for s in self.steps} | set(self.rules)

    def need_evidence(self) -> list[tuple[str, set[str]]]:
        """[(what, acceptable positions)]; a field below a row or a rule below a step also counts."""
        out = [(f, {f}) for f in ("name", "nameEn", "description", "aliases", "productCode", "businessObject", "taskType",
                                      "category", "carrier", "switchConfig") if self.fields.get(f)]
        out += [(p, {p}) for n, (k, _) in ROWS.items() for p in (f"{n}.{r.get(k)}" for r in rows(self.fields, n))]
        out += [(f"第{c}章", {f"第{c}章"}) for c in self.chapters if c not in "三四"]
        out += [(f"步骤 {s}", {f"步骤 {s}", *rules}) for s, rules in self.steps.items()]
        return out + [(r, {r}) for r in self.rules]

    # ---------- checks ----------

    def check(self, open_positions: set[str]) -> tuple[list[str], list[str], bool]:
        """open_positions: what the evidence file records as not verified. Returns errors, warnings, any required value missing."""
        errors, warnings = [], []
        missing = False

        def fields(where: str, data, spec: dict) -> None:
            nonlocal missing
            prefix = f"{where}." if where else ""
            if not isinstance(data, dict):
                errors.append(f"{where}：须为键值对象")
                return
            for extra in [k for k in data if k not in spec]:
                errors.append(f"{prefix}{extra}：标准中没有这个字段" + ("；正文写在文件头之后" if extra == "content" else ""))
            for f, (kind, required) in spec.items():
                at = prefix + f
                if f not in data:
                    if required and at in open_positions:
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
        codes = {r.get("code") for r in rows(self.fields, "parameters")}
        for name, (key, spec) in ROWS.items():
            seen = set()
            for i, r in enumerate(self.fields.get(name) if isinstance(self.fields.get(name), list) else [], 1):
                k = r.get(key) if isinstance(r, dict) else None
                fields(f"{name}.{k or f'第 {i} 行'}", r, spec)
                if k and k in seen:
                    errors.append(f"{name}.{k}：重复")
                seen.add(k)
        if self.fields.get("category") not in (None, *CATEGORIES):
            errors.append(f"category：只能是 {'、'.join(CATEGORIES)}")
        for p in rows(self.fields, "scheduling"):
            at, kind = f"scheduling.{p.get('scheduleKey')}", p.get("scheduleType")
            if kind is not None and kind not in SCHEDULE_TYPES:
                errors.append(f"{at}.scheduleType：只能是 {'、'.join(SCHEDULE_TYPES)}")
            elif kind not in (None, "OTHER") and "scheduleExpression" not in p and f"{at}.scheduleExpression" not in open_positions:
                errors.append(f"{at}.scheduleExpression：类型已知，须原样写出表达式或占位符")
            bindings = p.get("parameterBindings")
            for b in bindings if isinstance(bindings, dict) else {}:
                if b not in codes:
                    errors.append(f"{at}.parameterBindings：{b} 没有在 parameters 中定义")
            for f, note in (("timeZone", "时区"), ("enabled", "启用状态")):
                if f not in p and f"{at}.{f}" not in open_positions and not (f == "timeZone" and kind in ("FIXED_RATE", "FIXED_DELAY")):
                    warnings.append(f"{at}：没有{note}，也没有在证据文件中写明缺口（位置 {at}.{f}）")

        errors += self.check_body()
        known = codes | {p.get("scheduleKey") for p in rows(self.fields, "scheduling")}
        named = {n for i, _, t in self.heads if t == ATTRIBUTE_HEAD for n in range(i, i + 1 + len(self.section(i, 5).splitlines()))}  # codes belong there
        texts = [("description", self.fields.get("description")), ("processingLogic.description", self.logic.get("description")),
                 *((f"正文第 {n} 行", l) for n, l in enumerate(self.lines, 1) if n - 1 not in named)]
        for where, text in texts:
            found = [x for x in IDENTIFIER.findall(str(text or "")) if x not in known and not x.startswith(("RULE_", "TASK_", "OP_", "ISSUE_"))]
            if found:
                warnings.append(f"{where}有代码标识 {found[:3]}，应换成业务说法，原始标识写到证据文件")
        return errors, warnings, missing

    def check_body(self) -> list[str]:
        errors = []
        titles = [t for _, lv, t in self.heads if lv == 1]
        errors += [f"正文一级标题不在模板中：{t}" for t in titles if t not in {f"{k}、{v}" for k, v in CHAPTERS.items()}]
        errors += [f"正文缺少“{k}、{v}”" for k, v in CHAPTERS.items() if k not in OPTIONAL_CHAPTERS and k not in self.chapters]
        order = ["一二三四五六七".index(c) for c in self.chapters]
        if order != sorted(set(order)):
            errors.append("正文章节重复或顺序与模板不一致")
        first = self.heads[0][0] if self.heads else len(self.lines)
        if any(l.strip() for l in self.lines[:first]):
            errors.append("正文须从“# 一、业务概述”开始，前面不写其他内容")
        for i, lv, t in self.heads:
            if lv <= 2 and not self.section(i, lv).strip():
                errors.append(f"“{t}”没有内容；不适用的章节整章省略")
            if lv == 1 and t[:1] == "三" and "```mermaid" not in self.section(i, lv):
                errors.append("“三、业务处理流程图”没有 Mermaid 图；不需要就省略这一章")
            if t.startswith("【") and not RULE_HEAD.match(t):
                errors.append(f"规则标题须写成“#### 【RULE_大写编码】规则名称”：{t}")
        if "四" in self.chapters and not self.steps:
            errors.append("第四章没有步骤，须用“## 4.1 业务步骤名称”")
        if list(self.steps) != [f"4.{n}" for n in range(1, len(self.steps) + 1)]:
            errors.append(f"第四章步骤编号须从 4.1 连续排列：{list(self.steps)}")
        errors += [f"{r}：规则须用四级标题写在第四章的步骤下" for r in self.misplaced]
        for n, line in enumerate(self.lines):
            if re.fullmatch(r"\s*\|(?:\s*:?-+:?\s*\|)+\s*", line) and not (n + 1 < len(self.lines) and self.lines[n + 1].lstrip().startswith("|")):
                errors.append(f"正文第 {n + 1} 行是空表，没有内容就不写")
            if "〔编号" in line:
                errors.append(f"正文第 {n + 1} 行有证据标记，证据只写在证据文件中")
        for code, texts in self.rules.items():
            if len(texts) > 1:
                errors.append(f"{code}：规则编码重复")
            errors += [f"{code}：{e}" for e in self.check_rule(texts[0])]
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
