"""The task document format: the S2A general template, filled in as the ScheduledTask standard (V0.5 review draft) says.

The document is plain Markdown and is the only product, so its tables are the structured data: headers are fixed.
Rules are described in references/doc-template.md; keep the two in sync.
"""
from __future__ import annotations

import re
from pathlib import Path

from common import _tables, split_list

STANDARD_VERSION = "0.5"
EMPTY = "（空）"

# chapter -> (title, required); numbers never shift. 07, 09, 11 and 12 do not apply to scheduled tasks
CHAPTERS = {"01": ("业务描述", True), "02": ("基本信息", True), "03": ("核心元素", True), "04": ("业务处理逻辑", True),
            "05": ("代码架构", True), "06": ("业务规则", True), "08": ("核心实体", True), "10": ("关联关系", True),
            "13": ("消费指引", True), "14": ("证据与待核", True)}
ELSEWHERE = {"07": "调用身份写在 05 章", "09": "数据处理范围写在 04 章一", "11": "错误码写在 04 章五对应的问题中", "12": "常见疑问写在 13 章"}
# chapter -> {heading: required}
PARTS = {"03": {"3.1 调度规格 · scheduling": True, "3.2 任务参数 · parameters": True, "3.3 数据操作 · dataOperations": True},
         "04": {"一、业务处理概述": True, "二、业务处理流程图": False, "三、业务处理逻辑": True, "四、业务状态变化": False,
                "五、特殊场景与异常处理": True, "六、业务处理结果及影响": True},
         "10": {"10.1 关联资产": True, "10.2 关联配置": True, "10.3 扩展点": False}}

# table headers
VERSIONS = ["版本", "日期", "变更内容", "状态"]
BASIC = ["字段", "值", "说明"]
PLAN = ["字段", "值"]
PARAMETERS = ["code", "name", "dataType", "required", "defaultValue", "valueRange", "description"]
OPERATIONS = ["顺序", "code", "操作", "表", "动作", "操作条件", "频次", "失败影响"]
SCOPE = ["要点", "内容"]
STEPS = ["步骤", "名称", "处理内容（条件、动作、结果）", "关键规则/依据", "代码位置"]
RULE = ["属性", "内容"]
RULE_ENTITIES = ["实体（表名）", "属性（字段）"]
STATES = ["业务实体", "状态属性", "原状态", "触发特性或事件", "生效条件", "目标状态", "业务影响"]
ISSUES = ["problemKey", "问题", "会不会报错", "影响范围", "能否自己恢复"]
RERUN = ["问题", "回答"]
RESULTS = ["结果", "怎样判断", "业务上意味着什么"]
ENTRY = ["项", "值"]
CHAIN = ["序", "方法", "类", "深度", "动作"]
SIZE = ["指标", "值"]
CATALOGUE = ["规则编码", "规则名称", "分类", "应用场景", "触发条件", "触发结果", "代码位置"]
ENTITIES = ["实体（表名/编码）", "名称", "读写", "主实体", "角色与识别依据", "关键属性"]
SUPPORT = ["表", "用途"]
ASSETS = ["来源", "关系类型", "目标", "用途与触发条件", "依据定位"]
CONFIGURATIONS = ["配置键", "配置名称", "类型", "适用范围", "误配置影响", "来源与代码位置"]
GUIDE = ["用户问题", "优先读取", "回答边界"]
PROOF = ["关键事实", "所在章节", "依据定位", "核实状态", "缺口与影响"]
GAPS = ["待核项", "缺口与影响", "建议核对来源"]

COMMON_FIELDS = ("语义类型", "code", "name", "nameEn", "aliases", "tags", "applicationCode", "businessObject")
TASK_FIELDS = ("productCode", "taskType", "category", "carrier", "switchConfig")
MAIN = ("description", *COMMON_FIELDS[1:], *TASK_FIELDS)
MAIN_REQUIRED = ("code", "name", "applicationCode")
PLAN_FIELDS = {"scheduleType": True, "scheduleExpression": False, "timeZone": False, "configurationSource": True, "enabled": False, "parameterBindings": False}
# list -> (key, where it is listed, points its own section must cover)
LISTS = {"scheduling": ("scheduleKey", "3.1", ("启动时间", "处理范围", "生效情况")),
         "parameters": ("code", "3.2", ("作用", "取值", "不传时")),
         "dataOperations": ("code", "3.3", ()),
         "potentialIssues": ("problemKey", "04 章五", ("现象", "发生条件", "错误码", "数据状态", "怎么处理")),
         "relatedEntities": ("tableName", "08", ()),
         "relatedConfigurations": ("configKey", "10.2", ("控制什么", "怎样匹配", "各取值的结果", "未配置或配错"))}
MAY_BE_EMPTY = ("scheduling", "parameters", "potentialIssues", "relatedEntities", "relatedConfigurations", "dataOperations")
SCOPE_POINTS = ("数据从哪来", "处理单位", "哪些参与", "哪些被排除", "时间条件", "顺序和上限", "没有数据时")
RERUN_POINTS = ("失败影响多大", "能不能重新执行", "会不会自动重试", "重复执行会不会重复生效")
ENTRY_POINTS = ("入口方法", "入口类型", "代码仓")
SIZE_POINTS = ("扫描方法", "代码行", "if / throw / catch", "调用链最大深度", "扫描覆盖", "实现歧义 / 访问器剪枝 / 未扫到实现")

SCHEDULE_TYPES = ("CRON", "FIXED_RATE", "FIXED_DELAY", "ONE_TIME", "CALENDAR", "OTHER")
CATEGORIES = ("PERIOD", "REF")
CONFIG_TYPES = ("LOOKUP", "VALUE_LIST", "CONFIG_ITEM", "OTHER")
ACTIONS = ("READ", "INSERT", "UPDATE", "DELETE")
ACCESS = {"读": {"READS"}, "写": {"WRITES"}, "读写": {"READS", "WRITES"}}
RELATIONS = ("READS", "WRITES", "CALLS", "TRIGGERS", "DEPENDS_ON", "SUPPORTS")
PROOF_STATES = ("已核实", "待核实", "存在冲突", "不适用")
RULE_ATTRS = {"规则分类": {"VALIDATION", "CONSTRAINT", "CALCULATION", "ASSIGNMENT"},
              "规则颗粒度": {"ATTRIBUTE", "ENTITY", "ACTIVITY", "OTHER"}, "适用范围": {"STANDARD", "TENANT"}, "标签": None, "代码位置": None}
RULE_PARTS = ["适用条件", "规则内容", "关联实体", "补充口径", "规则结果", "错误信息与算例"]

UNKNOWN_WORDS = {"未知", "待核实", "待采集", "待确认", "未核实", "不详", "无", "-", "—", "N/A", "TBD", "UNKNOWN"}
UNSURE = re.compile(r"待核实|未核实")
# passing the question back to the code: the reader has no code, so this is never an answer
EVASION = re.compile(r"取决于[^。；|\n]{0,30}(?:实现|DAO|Dao|代码|公共模块|框架|引擎)|以[^。；|\n]{0,15}(?:实现|代码)为准|(?<![常可])见(?:代码|实现|源码)|待进一步(?:确认|分析|核实)|具体(?:的)?(?:查询)?(?:条件|逻辑|规则)[^。；|\n]{0,10}(?:待核实|未核实)")
TABLE = re.compile(r"(?:object:\S+|[^\sA-Z]+)")  # object:X while only the object name of a query is known
JAVA_CLASS = re.compile(r"object:\S*(?:VO|DTO|DO|PO|Dao|DAO|Mapper|Service|Impl)")
STATE_VALUE = re.compile(r"[\w.'-]+\s+\S.*|新建前无记录|删除后无记录|任意状态")
LOCATION = re.compile(r"([\w.$-]+\.[A-Za-z]+):(\d+)(?:-(\d+))?")
IDENTIFIER = re.compile(r"\b(?:[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|\w+_\w+)\b")
CODE = re.compile(r"\b(?:RULE|STEP|ISSUE|OP)_[A-Z0-9_]*[A-Z0-9]\b")
# what a rule says in business words: no expression, no name taken from the code
EXPRESSION = re.compile(r"[<>=!]=?|\b(?:is\s+(?:not\s+)?null|not\s+in|exists)\b", re.I)
CODE_NAME = re.compile(r"(?<![\w.])(?:[a-z][a-z0-9]*(?:[_.][A-Za-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]*)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)(?!\w)")
LISTED = re.compile(r"^\s*(?:\d+\s*[.、)）]|[-*+]\s|[（(]\d+[)）]|\|)", re.M)
NO_ENTITY = re.compile(r"不涉及实体，\S")
WHOLE = "整个实体"
ITEM_HEAD = re.compile(r"【(.+?)】\s*(\S.*)")
RULE_HEAD = re.compile(r"【(RULE_[A-Z0-9_]+)】\s*(\S.*)")
STEP_RULES = re.compile(r"(STEP_\d{2}) 的规则")


def rows(fields: dict, name: str) -> list[dict]:
    return fields.get(name) or []


def clean(cell: str) -> str:
    return cell[1:-1] if re.fullmatch(r"`[^`]+`", cell) else cell


def points(text: str) -> dict[str, str]:
    """Bold labels that start a paragraph, with what follows them."""
    found = list(re.finditer(r"^\*\*([^*\n]+)\*\*[ \t　]*", text, re.M))
    return {m[1]: text[m.end(): n.start() if n else len(text)].strip() for m, n in zip(found, [*found[1:], None])}


def file_name(name: str, version: str) -> str:
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", name)
    return f"S2A-TASK-{safe}-{version}.md"


class TaskDoc:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.heads: list[tuple[int, int, str]] = []  # (0-based line, level, text), fenced code ignored
        self.errors: list[str] = []  # structure problems met while reading
        self.fenced = False
        for i, line in enumerate(self.lines):
            if line.startswith("```"):
                self.fenced = not self.fenced
            elif not self.fenced and (m := re.match(r"(#{1,6})\s+(.*\S)", line)):
                self.heads.append((i, len(m[1]), m[2]))
        self.title = next((t for _, lv, t in self.heads if lv == 1), "")
        self.chapters, self.parts = {}, {}  # number -> text; (number, heading) -> text
        self.chapter_titles = [t for _, lv, t in self.heads if lv == 2]
        chapter = None
        for i, lv, t in self.heads:
            if lv <= 2:
                chapter = t[:2] if lv == 2 else None
                if lv == 2:
                    self.chapters[chapter] = self.section(i, lv)
            elif lv == 3 and chapter:
                self.parts[chapter, t] = self.section(i, lv)
        self.read()

    def section(self, start: int, level: int) -> str:
        end = next((i for i, lv, _ in self.heads if i > start and lv <= level), len(self.lines))
        return "\n".join(self.lines[start + 1:end])

    # ---------- reading ----------

    def part(self, chapter: str, start: str) -> str:
        return next((x for (c, t), x in self.parts.items() if c == chapter and t.startswith(start)), "")

    def table(self, text: str, header: list[str], where: str, needed: bool = True, optional: tuple = ()) -> list[dict]:
        """Rows of the one table with this header; every cell is filled unless its column is optional."""
        found = [c for _, c in _tables(text, header)]
        if not found and needed:
            self.errors.append(f"{where}：缺少表头为“{' | '.join(header)}”的表")
        out = []
        for n, cells in enumerate(found, 1):
            if len(cells) != len(header):
                self.errors.append(f"{where}第 {n} 行有 {len(cells)} 列，应为 {len(header)} 列；格内的竖线写成 \\|")
                cells = (cells + [""] * len(header))[:len(header)]
            row = {h: clean(c) for h, c in zip(header, cells)}
            self.errors += [f"{where}第 {n} 行缺少“{h}”" for h, c in row.items() if not c and h not in optional]
            out.append(row)
        return out

    def items(self, text: str, level: int) -> dict[str, tuple[str, str]]:
        """Sections titled 【code】name: code -> (name, text)."""
        out, body = {}, text.splitlines()
        marks = [(i, m) for i, l in enumerate(body) if (m := re.fullmatch(rf"#{{{level}}}\s+【(.+?)】\s*(\S.*)", l))]
        stops = [i for i, l in enumerate(body) if re.match(rf"#{{1,{level}}}\s", l) or (level == 4 and re.fullmatch(r"\*\*重跑与恢复\*\*", l))]
        for i, m in marks:
            if m[1] in out:
                self.errors.append(f"【{m[1]}】重复")
            out[m[1]] = (m[2].strip(), "\n".join(body[i + 1:next((s for s in stops if s > i), len(body))]))
        return out

    def read(self) -> None:
        f = self.fields = {"description": self.chapters.get("01", "").strip()}
        self.versions = self.table(self.chapters.get("版本", ""), VERSIONS, "版本记录")
        self.basic = {r["字段"]: r for r in self.table(self.chapters.get("02", ""), BASIC, "02 章", optional=("说明",))}
        for k, r in self.basic.items():
            if not r["值"].startswith(EMPTY):
                f[k] = [x.strip() for x in r["值"].split("、")] if k in ("aliases", "tags") else r["值"]

        self.sections = {n: {} for n in LISTS}  # list -> code -> (name, text)
        part = self.part("03", "3.1")
        self.sections["scheduling"] = self.items(part, 4)
        f["scheduling"] = []
        for key, (title, text) in self.sections["scheduling"].items():
            got = {r["字段"]: r["值"] for r in self.table(text, PLAN, f"计划 {key} ") if not r["值"].startswith(EMPTY)}
            f["scheduling"].append({"scheduleKey": key, "title": title, **got})
        part = self.part("03", "3.2")
        self.sections["parameters"] = self.items(part, 4)
        f["parameters"] = self.table(part, PARAMETERS, "3.2 ", bool(self.sections["parameters"]), ("required", "defaultValue", "valueRange"))
        f["dataOperations"] = self.table(self.part("03", "3.3"), OPERATIONS, "3.3 ", False)

        logic = self.part("04", "三")
        self.scope = {r["要点"]: r["内容"] for r in self.table(self.part("04", "一"), SCOPE, "04 章一 ")}
        self.steps = self.table(logic, STEPS, "04 章三 ", optional=("关键规则/依据",))
        self.rules, self.rule_step, step = {}, {}, None
        body = logic.splitlines()
        for l in body:
            if m := re.fullmatch(r"####\s+(.+)", l):
                step = m[1].strip()
            elif m := re.fullmatch(r"#####\s+【(.+?)】.*", l):
                self.rule_step[m[1]] = step
        self.rules = self.items(logic, 5)
        self.states = self.table(self.part("04", "四"), STATES, "04 章四 ", any(t.startswith("四") for c, t in self.parts if c == "04"))
        part = self.part("04", "五")
        self.sections["potentialIssues"] = self.items(part, 4)
        listed = self.table(part, ISSUES, "04 章五 ", bool(self.sections["potentialIssues"]))
        self.rerun = {r["问题"]: r["回答"] for r in self.table(part, RERUN, "04 章五“重跑与恢复”")}
        f["potentialIssues"] = listed
        self.table(self.part("04", "六"), RESULTS, "04 章六 ")

        text = self.chapters.get("05", "")
        self.entry = {r["项"]: r["值"] for r in self.table(text, ENTRY, "05 章“入口代码来源”")}
        self.chain = self.table(text, CHAIN, "05 章“调用链”")
        self.size = {r["指标"]: r["值"] for r in self.table(text, SIZE, "05 章“代码规模”", False)}
        self.catalogue = self.table(self.chapters.get("06", ""), CATALOGUE, "06 章 ", bool(self.rules))

        text = self.chapters.get("08", "")
        f["relatedEntities"] = []
        for r in self.table(text, ENTITIES, "08 章 ", False):
            m = re.fullmatch(r"`?([^\s`（]+)`?（(.+)）", r["实体（表名/编码）"])
            if not m:
                self.errors.append(f"08 章“{r['实体（表名/编码）']}”须写成“表名（实体编码）”，没有匹配上的写“表名（待匹配）”")
            f["relatedEntities"].append({**r, "tableName": m[1] if m else r["实体（表名/编码）"], "entityCode": m[2] if m and m[2] != "待匹配" else None})
        self.support = [r["表"] for r in self.table(text, SUPPORT, "08 章“支撑表”", False)]

        self.relations = self.table(self.part("10", "10.1"), ASSETS, "10.1 ", False)
        part = self.part("10", "10.2")
        self.sections["relatedConfigurations"] = self.items(part, 4)
        f["relatedConfigurations"] = [{**r, "configKey": r["配置键"]} for r in self.table(part, CONFIGURATIONS, "10.2 ", bool(self.sections["relatedConfigurations"]))]
        self.guide = self.table(self.chapters.get("13", ""), GUIDE, "13 章 ")
        self.proof = self.table(self.chapters.get("14", ""), PROOF, "14 章“证据表”")
        self.gaps = self.table(self.chapters.get("14", ""), GAPS, "14 章“待核清单”", False)

    # ---------- positions the evidence file may point at ----------

    def state_key(self, r: dict) -> str:
        return f"状态.{r['状态属性']}.{r['原状态']}→{r['目标状态']}"

    def positions(self) -> set[str]:
        out = set(MAIN) | set(LISTS) | {"04章一", "04章六", "05章", "08章", "关系"}
        for name, (key, *_) in LISTS.items():
            for r in rows(self.fields, name):
                at = f"{name}.{r.get(key)}"
                extra = PLAN_FIELDS if name == "scheduling" else ("tableName", "entityCode") if name == "relatedEntities" else ("currentValue",) if name == "relatedConfigurations" else ()
                out |= {at} | {f"{at}.{x}" for x in (*extra, *r)}
        return (out | set(self.rules) | {r["步骤"] for r in self.steps} | {self.state_key(r) for r in self.states}
                | {f"重跑.{q}" for q in RERUN_POINTS} | {f"关系.{r['关系类型']}.{r['目标']}" for r in self.relations})

    def need_evidence(self) -> list[tuple[str, set[str]]]:
        """[(what, acceptable positions)]; a field below an item, a rule of a step or the operation behind a relation also counts."""
        out = [(f, {f}) for f in ("name", "nameEn", "description", "aliases", "productCode", "businessObject", "taskType",
                                  "category", "carrier", "switchConfig") if self.fields.get(f)]
        out += [(p, {p}) for n, (key, *_) in LISTS.items() for p in (f"{n}.{r.get(key)}" for r in rows(self.fields, n))]
        out += [(p, {p}) for p in ("04章一", "04章六", "05章", *(f"重跑.{q}" for q in RERUN_POINTS), *map(self.state_key, self.states), *self.rules)]
        out += [(r["步骤"], {r["步骤"], *(c for c, s in self.rule_step.items() if s == f"{r['步骤']} 的规则")}) for r in self.steps]
        for r in self.relations:
            same = {f"dataOperations.{o['code']}" for o in rows(self.fields, "dataOperations")
                    if self.table_of(r["目标"]) == o["表"] and r["关系类型"] == ("READS" if o["动作"] == "READ" else "WRITES")}
            out.append((f"关系.{r['关系类型']}.{r['目标']}", {f"关系.{r['关系类型']}.{r['目标']}", *same}))
        return out

    def tables(self) -> list[str]:
        return [e["tableName"] for e in rows(self.fields, "relatedEntities")] + self.support

    def table_of(self, target: str) -> str | None:
        """The registered table a relation target names, with or without a column behind it."""
        return max((t for t in self.tables() if target == t or target.startswith(t + ".")), key=len, default=None)

    def located(self) -> list[tuple[str, str]]:
        """[(position, code locations)] that must be backed by an evidence fragment."""
        out = [(r["步骤"], r["代码位置"]) for r in self.steps]
        out += [(c, self.attrs(c).get("代码位置", "")) for c in self.rules]
        out += [(f"relatedConfigurations.{r['configKey']}", r["来源与代码位置"]) for r in rows(self.fields, "relatedConfigurations")]
        return out + [("05章", self.entry.get("入口方法", ""))]

    def relation_locations(self) -> list[tuple[str, str]]:
        return [(f"关系.{r['关系类型']}.{r['目标']}", r["依据定位"]) for r in self.relations]

    def check_agreement(self) -> tuple[list[str], list[str]]:
        """What one chapter says about recovery, gaps and defaults against the others."""
        errors, warnings = [], []
        for r in rows(self.fields, "potentialIssues"):
            key, cell, text = r["problemKey"], r["能否自己恢复"], self.sections["potentialIssues"].get(r["problemKey"], ("", ""))[1]
            text = "。".join(v for k, v in points(text).items() if k != "怎么处理")  # after someone repairs the data the next run may well handle it
            if re.search(r"源码|缺来源|缺资料|代码仓", r["问题"]):
                errors.append(f"{key}：资料缺口不是业务异常，写到 14 章待核清单")
            again = [x for x in re.split(r"[，。；\n]", cell + "。" + text) if re.search(r"自动重试|下次[^，。；]{0,8}(?:重新|再次|会)(?:处理|查询|执行|处理)?", x) and not re.search(r"不会|不再|不能|无法", x)]
            if cell.startswith("不能") and again:
                warnings.append(f"{key}：写了不能自己恢复，又写“{again[0].strip()}”；下次运行会处理的就是能恢复")
        prose = [("01 章", self.fields["description"]), ("04 章一", " ".join(self.scope.values())), *((r["步骤"], r["处理内容（条件、动作、结果）"]) for r in self.steps),
                 *((c, x) for c, (_, x) in self.rules.items())]
        for r in rows(self.fields, "relatedConfigurations"):
            text = self.sections["relatedConfigurations"].get(r["configKey"], ("", ""))[1]
            for n in set(re.findall(r"默认[^\d。；\n]{0,6}(\d+)|按\s*`?(\d+)`?\s*处理", text)):
                n = n[0] or n[1]
                for where, said in prose:
                    if bad := [s for s in re.split(r"[。；\n]", said) if re.search(rf"(?<![\d.]){n}(?![\d.])\s*(?:天|条|次|分钟|小时|个|日|张)", s) and not re.search(r"默认|配置", s)]:
                        warnings.append(f"{where}把 {n} 写成固定值“{bad[0].strip()[:30]}”，它是 {r['configKey']} 的默认值；写成“默认 {n}，可配置”")
        return errors, warnings

    def attrs(self, rule: str) -> dict:
        return {c[0]: c[1] if len(c) > 1 else "" for _, c in _tables(self.rules[rule][1], RULE)}

    def rule_entities(self, rule: str) -> tuple[dict[str, list[str]], list[str]]:
        """table -> fields the rule uses (none when it is about the entity as a whole), and what is wrong with the table."""
        text, out, errors = points(self.rules[rule][1]).get("关联实体", ""), {}, []
        names = {e["tableName"]: e["名称"] for e in rows(self.fields, "relatedEntities")}
        found = [c for _, c in _tables(text, RULE_ENTITIES)]
        if text and not found and not NO_ENTITY.match(text):
            errors.append(f"关联实体须用表头为“{' | '.join(RULE_ENTITIES)}”的表；确实没有时写“不涉及实体，……”并说明判断的是什么")
        for cells in found:
            m = re.fullmatch(r"([^（]+)（`?([^`（）]+)`?）", cells[0])
            if not m or len(cells) != 2:
                errors.append(f"关联实体“{cells[0]}”须写成“实体名称（表名）”，每行两列")
                continue
            if m[2] in out:
                errors.append(f"关联实体 {m[2]} 重复，一个实体写一行")
            out[m[2]] = []
            if m[2] not in self.tables():
                errors.append(f"关联实体 {m[2]} 没有在 08 章登记；快码和参数表是配置，写在补充口径中并引用配置键")
            elif names.get(m[2], m[1]) != m[1]:
                errors.append(f"关联实体 {m[2]} 的名称“{m[1]}”与 08 章“{names[m[2]]}”不一致")
            for x in [] if cells[1] == WHOLE else cells[1].split("、"):
                if a := re.fullmatch(r"[^（`]+（`([^`]+)`）", x.strip()):
                    out[m[2]].append(a[1])
                else:
                    errors.append(f"关联实体 {m[2]} 的属性“{x.strip()}”须写成“属性名称（`字段`）”，与具体属性无关时写“{WHOLE}”")
        return out, errors

    def catalogue_rows(self) -> list[list[str]]:
        """Chapter 06 as it follows from the rules in chapter 04; never written by hand."""
        steps = {r["步骤"]: r["名称"] for r in self.steps}
        flat, out = lambda s: " ".join(s.split()), []
        for c, (name, text) in self.rules.items():
            attrs, got, step = self.attrs(c), points(text), (self.rule_step.get(c) or "").split(" ")[0]
            out.append([c, name, attrs.get("规则分类", ""), f"{step} {steps.get(step, '')}".strip(), flat(got.get("规则内容", "")), flat(got.get("规则结果", "")), attrs.get("代码位置", "")])
        return out

    def names(self) -> list[tuple[str, str]]:
        """[(what, Chinese name)] for tables, fields and state values, to compare the wording of different tasks."""
        tables = {e["名称"]: e["tableName"] for e in rows(self.fields, "relatedEntities")}
        out = [(f"表 {t}", n) for n, t in tables.items()]
        for _, text in self.rules.values():
            for _, cells in _tables(points(text).get("关联实体", ""), RULE_ENTITIES):
                table = re.search(r"（`?([^`（）]+)`?）", cells[0])
                out += [(f"字段 {table[1]}.{f}", n) for n, f in re.findall(r"([^、（）`]+)（`([^`]+)`）", cells[-1]) if table]
        for r in self.states:
            for value, _, n in (r[k].partition(" ") for k in ("原状态", "目标状态")):
                if n and r["业务实体"] in tables:
                    out.append((f"状态 {tables[r['业务实体']]}.{r['状态属性']}={value}", n.strip()))
        return out

    # ---------- checks ----------

    def check(self, open_positions: set[str]) -> tuple[list[str], list[str], bool]:
        """open_positions: what the evidence file records as not verified. Returns errors, warnings, any required value missing."""
        errors, warnings = list(self.errors), []
        is_open = lambda at: any(p == at or p.startswith(at + ".") for p in open_positions)
        errors += self.check_layout()
        found, missing = self.check_fields(is_open)
        errors += found + self.check_items() + self.check_logic(is_open) + self.check_links() + self.check_wording(is_open)

        for p in rows(self.fields, "scheduling"):
            at = f"scheduling.{p['scheduleKey']}"
            for f, note in (("timeZone", "时区"), ("enabled", "启用状态")):
                if f not in p and f"{at}.{f}" not in open_positions and not (f == "timeZone" and p.get("scheduleType") in ("FIXED_RATE", "FIXED_DELAY")):
                    warnings.append(f"{at}：没有{note}，也没有在证据文件中写明缺口（位置 {at}.{f}）")
        found, told = self.check_agreement()
        errors, warnings = errors + found, warnings + told
        done = " ".join(r["处理内容（条件、动作、结果）"] + r["名称"] for r in self.steps)
        if re.search(r"释放[^，。]{0,12}锁|解锁", done) and not re.search(r"加[^，。]{0,8}锁|获取[^，。]{0,8}锁|锁定", done):
            warnings.append("步骤中有释放锁，没有加锁；补上在哪一步加锁、加不上怎么办")
        left = {(r["业务实体"], r["原状态"]) for r in self.states}
        for r in self.states:
            if re.search(r"中$", r["目标状态"]) and (r["业务实体"], r["目标状态"]) not in left:
                warnings.append(f"“{r['目标状态']}”只有进入、没有离开；补上正常结束和程序中断后怎样离开")
        known = {str(r.get(key)) for n, (key, *_) in LISTS.items() for r in rows(self.fields, n)}
        prose = [("01 章", self.fields["description"]), ("04 章一", self.part("04", "一")), ("04 章六", self.part("04", "六")),
                 *((r["步骤"], r["名称"] + r["处理内容（条件、动作、结果）"]) for r in self.steps),
                 *((c, "\n".join(v for k, v in points(x).items() if k not in ("规则内容", "关联实体"))) for c, (_, x) in self.rules.items()), *((c, x) for c, (_, x) in self.sections["potentialIssues"].items())]
        for where, text in prose:
            text = LOCATION.sub("", re.sub(r"`[^`]*`", "", text))
            if raw := [x for x in IDENTIFIER.findall(text) if x not in known and not x.startswith(("RULE_", "TASK_", "STEP_", "ISSUE_", "OP_"))]:
                warnings.append(f"{where}有代码标识 {raw[:3]}，应换成业务说法；须写原值的加反引号")
        told = [(f"{c} 的{k}", points(x).get(k, "")) for c, (_, x) in self.rules.items() for k in ("适用条件", "规则结果")]
        told += [("04 章一", " ".join(self.scope.values())), *((r["步骤"], r["处理内容（条件、动作、结果）"]) for r in self.steps)]
        warnings += [f"{where}有表达式“{m[0]}”，应换成业务说法" for where, text in told if (m := EXPRESSION.search(text))]
        return errors, warnings, missing

    def check_layout(self) -> list[str]:
        errors = ["代码块没有结束"] if self.fenced else []
        if [lv for _, lv, _ in self.heads].count(1) != 1 or not self.lines or self.lines[0] != f"# {self.title}":
            errors.append("文档须从唯一的一级标题“# 任务名称”开始，前面不写其他内容")
        want = ["版本记录"] + [f"{n} {t}" for n, (t, _) in CHAPTERS.items()]
        for t in self.chapter_titles:
            if t not in want:
                errors.append(f"章标题不在模板中：{t}" + (f"；{ELSEWHERE[t[:2]]}" if t[:2] in ELSEWHERE else ""))
        errors += [f"缺少“{t}”" for t in want if t not in self.chapter_titles]
        if (known := [t for t in self.chapter_titles if t in want]) != [t for t in want if t in known]:
            errors.append("章节重复或顺序与模板不一致")
        for c, spec in PARTS.items():
            got = [t for n, t in self.parts if n == c]
            errors += [f"{c} 章的小节不在模板中：{t}" for t in got if t not in spec]
            errors += [f"{c} 章缺少“{t}”" for t, needed in spec.items() if needed and t not in got and c in self.chapters]
            if (known := [t for t in got if t in spec]) != [t for t in spec if t in known]:
                errors.append(f"{c} 章的小节顺序与模板不一致")
        for i, lv, t in self.heads:
            if lv > 1 and not self.section(i, lv).strip():
                errors.append(f"“{t}”没有内容；不适用的按模板省略，没有查到的写明情况")
        if any(t.startswith("二") for c, t in self.parts if c == "04") and "```mermaid" not in self.part("04", "二"):
            errors.append("“二、业务处理流程图”没有 Mermaid 图；处理过程没有分支、循环和写入时省略这一节")
        for n, line in enumerate(self.lines):
            if re.fullmatch(r"\s*\|(?:\s*:?-+:?\s*\|)+\s*", line) and not (n + 1 < len(self.lines) and self.lines[n + 1].lstrip().startswith("|")):
                errors.append(f"第 {n + 1} 行是空表，没有内容就不写")
            if "〔编号" in line or re.search(r"(?<![\w-])E-\d+(?![\w-])", line):
                errors.append(f"第 {n + 1} 行有证据编号，编号只写在证据文件中")
            if line.startswith("```yaml") or line == "---":
                errors.append(f"第 {n + 1} 行：标准文档不写 YAML")
        return errors

    def check_fields(self, is_open) -> tuple[list[str], bool]:
        errors, missing, f = [], False, self.fields
        if not all(re.fullmatch(r"V\d+\.\d+", r["版本"]) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["日期"]) for r in self.versions):
            errors.append("版本记录：版本写成 V1.0，日期写成 2026-01-31")
        for k in (*COMMON_FIELDS, *TASK_FIELDS):
            if k not in self.basic:
                errors.append(f"02 章缺少“{k}”一行；没有值写“{EMPTY}”，在说明中写原因")
            elif k not in f:
                if k in MAIN_REQUIRED and is_open(k):
                    missing = True
                elif k in MAIN_REQUIRED:
                    errors.append(f"{k}：必填；查不到时在证据文件中把这个位置写成“待核实”，不要猜")
                elif not self.basic[k]["说明"]:
                    errors.append(f"{k}：值为空时，须在说明中写原因")
            elif isinstance(f[k], str) and f[k].upper() in UNKNOWN_WORDS:
                errors.append(f"{k}：不写“{f[k]}”；写“{EMPTY}”，在说明中写原因")
        errors += [f"02 章的“{k}”不是标准字段" for k in self.basic if k not in (*COMMON_FIELDS, *TASK_FIELDS)]
        if f.get("语义类型") not in (None, "TASK"):
            errors.append("语义类型须为 TASK")
        if f.get("name") and self.title != f["name"]:
            errors.append("一级标题须与 name 一致")
        if f.get("category") not in (None, *CATEGORIES):
            errors.append(f"category：只能是 {'、'.join(CATEGORIES)}")
        params = {p["code"] for p in rows(f, "parameters")}
        for p in rows(f, "scheduling"):
            at = f"scheduling.{p['scheduleKey']}"
            errors += [f"{at}.{k}：标准中没有这个字段" for k in p if k not in (*PLAN_FIELDS, "scheduleKey", "title")]
            for k, needed in PLAN_FIELDS.items():
                if needed and k not in p:
                    if is_open(f"{at}.{k}"):
                        missing = True
                    else:
                        errors.append(f"{at}.{k}：必填；查不到时在证据文件中把这个位置写成“待核实”，不要猜")
            if p.get("scheduleType") not in (None, *SCHEDULE_TYPES):
                errors.append(f"{at}.scheduleType：只能是 {'、'.join(SCHEDULE_TYPES)}")
            if p.get("scheduleType") not in (None, "OTHER") and "scheduleExpression" not in p and not is_open(f"{at}.scheduleExpression"):
                errors.append(f"{at}.scheduleExpression：类型已知，须原样写出表达式或占位符")
            if p.get("enabled") not in (None, "true", "false"):
                errors.append(f"{at}.enabled：只能是 true 或 false；不知道写“{EMPTY}”")
            for b in split_list(p.get("parameterBindings", "").replace("`", "")):
                k, colon, v = b.partition(":")
                if not colon or not v.strip():
                    errors.append(f"{at}.parameterBindings：写成“参数: 值”，多个用“；”分隔")
                elif k.strip() not in params:
                    errors.append(f"{at}.parameterBindings：{k.strip()} 没有在 3.2 中定义")
        return errors, missing

    def check_items(self) -> list[str]:
        """What a table lists has its own section with the fixed points, and the other way round."""
        errors, f = [], self.fields
        for name, (key, where, need) in LISTS.items():
            listed = [str(r[key]) for r in rows(f, name)]
            errors += [f"{where} 的 {c} 重复" for c in sorted({c for c in listed if listed.count(c) > 1})]
            if not need:
                continue
            found = self.sections[name]
            if listed != list(found):
                errors += [f"{where} 的 {c} 没有单独成节" for c in listed if c not in found]
                errors += [f"{where} 的小节 {c} 没有列在表中" for c in found if c not in listed]
                if sorted(listed) == sorted(found):
                    errors.append(f"{where} 的小节顺序与表不一致")
            title = {"parameters": "name", "potentialIssues": "问题", "relatedConfigurations": "配置名称"}.get(name)
            for r in rows(f, name):
                heading, text = found.get(str(r[key]), ("", ""))
                if title and heading and heading != r[title]:
                    errors.append(f"{where} 的 {r[key]}：小节名称“{heading}”与表中“{r[title]}”不一致")
                got = points(text)
                if heading and (lost := [p for p in need if not got.get(p)]):
                    errors.append(f"{where} 的 {r[key]} 缺少要点：{'、'.join(lost)}")
        for name, where, text in (("scheduling", "3.1", self.part("03", "3.1")), ("parameters", "3.2", self.part("03", "3.2")), ("dataOperations", "3.3", self.part("03", "3.3")),
                                  ("relatedConfigurations", "10.2", self.part("10", "10.2")), ("relatedEntities", "08 章", self.chapters.get("08", ""))):
            if text.strip() and not rows(f, name) and not text.strip().startswith("没有"):
                errors.append(f"{where} 没有内容时，写一句“没有……”并说明查过哪里或缺什么；有内容时表头须与模板一致")
        for r in rows(f, "relatedConfigurations"):
            if r["类型"] not in CONFIG_TYPES:
                errors.append(f"10.2 的 {r['configKey']}：类型只能是 {'、'.join(CONFIG_TYPES)}")
        errors += [f"04 章一的数据处理范围缺少“{p}”" for p in SCOPE_POINTS if not self.scope.get(p)]
        errors += [f"重跑与恢复缺少“{p}”" for p in RERUN_POINTS if not self.rerun.get(p)]
        errors += [f"05 章“入口代码来源”缺少“{p}”" for p in ENTRY_POINTS if not self.entry.get(p)]
        errors += [f"代码规模的“{k}”不在模板中" for k in self.size if k not in SIZE_POINTS]
        if self.chain and all(r["深度"].isdigit() for r in self.chain):
            deepest = str(max(int(r["深度"]) for r in self.chain))
            if self.size.get("调用链最大深度", deepest) != deepest:
                errors.append(f"代码规模的调用链最大深度与调用链不一致，应为 {deepest}")
        elif self.chain:
            errors.append("调用链的深度须为数字")
        if not 3 <= len(self.guide) <= 6:
            errors.append("13 章须有 3 到 6 行")
        errors += [f"14 章“{r['关键事实']}”的核实状态只能是 {'、'.join(PROOF_STATES)}" for r in self.proof if r["核实状态"] not in PROOF_STATES]
        if not self.gaps and "没有待核项" not in self.chapters.get("14", ""):
            errors.append("14 章缺少待核清单；确实没有时写“没有待核项”")
        return errors

    def check_logic(self, is_open) -> list[str]:
        errors, codes = [], [r["步骤"] for r in self.steps]
        if codes != [f"STEP_{n:02}" for n in range(1, len(codes) + 1)]:
            errors.append(f"步骤须从 STEP_01 连续编号：{codes}")
        for r in self.steps:
            named = set(re.findall(r"RULE_[A-Z0-9_]+", r["关键规则/依据"]))
            own = {c for c, s in self.rule_step.items() if s == f"{r['步骤']} 的规则"}
            if not named and not re.match(r"没有规则：\S", r["关键规则/依据"]):
                errors.append(f"{r['步骤']} 没有规则时，在“关键规则/依据”写“没有规则：理由”；循环范围、参数区间和状态前提都是规则")
            errors += [f"{r['步骤']}：规则 {c} 的正文没有写在“{r['步骤']} 的规则”下" for c in sorted(named - own) if c not in self.rules]
            errors += [f"{r['步骤']}：规则 {c} 没有写进步骤表" for c in sorted(own - named)]
        for c, s in self.rule_step.items():
            if not RULE_HEAD.match(f"【{c}】x"):
                errors.append(f"规则标题须写成“##### 【RULE_大写编码】规则名称”：{c}")
            m = STEP_RULES.fullmatch(s or "")
            if not m or m[1] not in codes:
                errors.append(f"{c}：规则须写在“#### STEP_01 的规则”下")
        for c, (name, text) in self.rules.items():
            errors += [f"{c}：{e}" for e in self.check_rule(c, text)]
        listed = [r["规则编码"] for r in self.catalogue]
        if listed != list(self.rules):
            errors.append(f"06 章的目录与 04 章的规则正文不一致：{sorted(set(listed) ^ set(self.rules)) or '顺序不同'}")
        for r in self.catalogue:
            if r["规则编码"] in self.rules:
                attrs = self.attrs(r["规则编码"])
                for k, a, b in (("名称", r["规则名称"], self.rules[r["规则编码"]][0]), ("分类", r["分类"], attrs.get("规则分类"))):
                    if a != b:
                        errors.append(f"06 章 {r['规则编码']} 的{k}与 04 章正文不一致")
                if set(LOCATION.findall(r["代码位置"])) - set(LOCATION.findall(attrs.get("代码位置", ""))):
                    errors.append(f"06 章 {r['规则编码']} 的代码位置与 04 章正文不一致")
        if listed == list(self.rules) and [[r[h] for h in CATALOGUE] for r in self.catalogue] != self.catalogue_rows():
            errors.append("06 章与 04 章的规则正文不一致；用 fill_catalogue.py 重新生成，不手写")
        if not self.rules and "没有" not in self.chapters.get("06", ""):
            errors.append("06 章没有规则时，写明“没有……”和查过哪里")
        for r in self.states:
            for k in ("原状态", "目标状态"):
                if not STATE_VALUE.fullmatch(r[k]) and not (UNSURE.search(r[k]) and is_open(self.state_key(r))):
                    errors.append(f"状态变化的{k}“{r[k]}”须写出原值和含义，如“0 待处理”")
        for at, where in self.located():
            if not LOCATION.search(where) and not is_open(at):
                errors.append(f"{at}：代码位置须写成“文件:行”")
        return errors

    def check_rule(self, code: str, text: str) -> list[str]:
        errors, attrs, got = [], self.attrs(code), points(text)
        for k, v in attrs.items():
            if k not in RULE_ATTRS:
                errors.append(f"属性表中的“{k}”不在标准中")
            elif not v:
                errors.append(f"“{k}”为空，按需的属性没有内容就不写")
            elif RULE_ATTRS[k] and v not in RULE_ATTRS[k]:
                errors.append(f"“{k}”只能是 {'、'.join(sorted(RULE_ATTRS[k]))}")
        errors += [f"属性表缺少“{k}”" for k in ("规则分类", "代码位置") if k not in attrs]
        need = RULE_PARTS if attrs.get("规则分类") == "CALCULATION" else RULE_PARTS[:-1]
        errors += [f"缺少“**{p}**”" for p in need if not got.get(p)]
        if (order := [p for p in got if p in RULE_PARTS]) != [p for p in RULE_PARTS if p in order]:
            errors.append(f"正文的顺序须为 {'、'.join(RULE_PARTS)}")
        used, found = self.rule_entities(code)
        said, fields = got.get("规则内容", ""), {x for v in used.values() for x in v}
        errors += found
        if LISTED.search(said):
            errors.append("规则内容须写成完整的句子，不用序号、列表和表格")
        raw = ["`"] if "`" in said else []
        raw += [m[0] for r in (EXPRESSION, CODE_NAME) if (m := r.search(said))]
        raw += [x for x in sorted(fields) if re.search(rf"(?<![\w]){re.escape(x)}(?![\w])", said)]
        if raw:
            errors.append(f"规则内容有代码写法“{raw[0]}”，须换成业务语言；字段写在关联实体中，代码原文写在证据文件的代码登记表中")
        if UNSURE.search(said):
            errors.append("规则内容不写“待核实”；写出已知的条件和原值，缺什么写在补充口径、登记表和 14 章")
        return errors

    def check_links(self) -> list[str]:
        """Tables, operations, relations, configurations and every code mentioned must agree with each other."""
        errors, f, tables = [], self.fields, self.tables()
        used: dict[str, set] = {}
        for o in rows(f, "dataOperations"):
            if o["动作"] not in ACTIONS:
                errors.append(f"3.3 的 {o['code']}：动作只能是 {'、'.join(ACTIONS)}")
            used.setdefault(o["表"], set()).add("READS" if o["动作"] == "READ" else "WRITES")
            if o["表"] not in tables:
                errors.append(f"3.3 的 {o['code']}：{o['表']} 没有在 08 章登记")
        for t in tables:
            if t not in used:
                errors.append(f"08 章的 {t} 在 3.3 中没有对应的数据操作")
            if not TABLE.fullmatch(t):
                errors.append(f"08 章的 {t}：表名统一用小写，不含空格；只知道查询中的对象名时写 object:对象名")
            if JAVA_CLASS.fullmatch(t):
                errors.append(f"08 章的 {t} 是程序里的类名，不是查询中的对象名；继续找它对应的表")
        for e in rows(f, "relatedEntities"):
            if e["读写"] not in ACCESS:
                errors.append(f"08 章的 {e['tableName']}：读写只能是 {'、'.join(ACCESS)}")
            elif used.get(e["tableName"], ACCESS[e["读写"]]) != ACCESS[e["读写"]]:
                errors.append(f"08 章的 {e['tableName']}：读写与 3.3 不一致")
            if e["主实体"] not in ("是", "否"):
                errors.append(f"08 章的 {e['tableName']}：主实体写“是”或“否”")
        if sum(e["主实体"] == "是" for e in rows(f, "relatedEntities")) > 1:
            errors.append("08 章的主实体最多一个，分不出主次时都写“否”")
        if tables and not points(self.chapters.get("08", "")).get("业务粒度"):
            errors.append("08 章缺少“**业务粒度**”")
        related: dict[str, set] = {}
        for r in self.relations:
            where = f"10.1 的 {r['关系类型']} {r['目标']}"
            if r["来源"] != f.get("code"):
                errors.append(f"{where}：来源须为本任务的 code")
            if r["关系类型"] not in RELATIONS:
                errors.append(f"{where}：关系类型只能是 {'、'.join(RELATIONS)}")
            elif r["关系类型"] in ("READS", "WRITES"):
                if t := self.table_of(r["目标"]):
                    related.setdefault(t, set()).add(r["关系类型"])
                else:
                    errors.append(f"{where}：目标没有在 08 章登记")
        for t in tables:
            if t in used and used[t] != related.get(t, set()):
                errors.append(f"{t}：10.1 的读写关系与 3.3 不一致")
        if not self.relations and not self.part("10", "10.1").strip().startswith("没有"):
            errors.append("10.1 没有关系时，写明“没有……”和查找范围；有关系时表头须与模板一致")
        switch = str(f.get("switchConfig") or "")
        if switch and not any(r["configKey"] in switch for r in rows(f, "relatedConfigurations")):
            errors.append("switchConfig 中的开关没有在 10.2 中登记")
        exist = set(self.rules) | {r["步骤"] for r in self.steps} | {str(r[LISTS[n][0]]) for n in LISTS for r in rows(f, n)}
        text = "\n".join(self.lines)
        errors += [f"{c} 在文中被引用，但没有定义" for c in sorted(set(CODE.findall(text)) - exist)]
        return errors

    def check_wording(self, is_open) -> list[str]:
        """An answer is an answer; what is unknown is unknown for a recorded reason, item by item."""
        errors = [f"第 {n} 行“{m[0]}”把问题推给了代码；读者看不到代码，须追到底写出内容，缺源码的列入待核清单"
                  for n, l in enumerate(self.lines, 1) if (m := EVASION.search(l))]
        f = self.fields
        blocks = [(k, r["值"] + r["说明"]) for k, r in self.basic.items()]
        blocks += [(f"{n}.{c}", x) for n, found in self.sections.items() for c, (_, x) in found.items()]
        blocks += [(f"{n}.{r[key]}", " ".join(str(v) for v in r.values())) for n, (key, *_) in LISTS.items() for r in rows(f, n)]
        blocks += [(c, x) for c, (_, x) in self.rules.items()] + [(r["步骤"], " ".join(r.values())) for r in self.steps]
        blocks += [(r["规则编码"], " ".join(r.values())) for r in self.catalogue]
        blocks += [(self.state_key(r), " ".join(r.values())) for r in self.states] + [(f"重跑.{q}", a) for q, a in self.rerun.items()]
        blocks += [("description", f["description"]), ("04章一", self.part("04", "一")), ("04章六", self.part("04", "六")), ("05章", self.chapters.get("05", ""))]
        seen = set()
        for at, text in blocks:
            if UNSURE.search(text) and not is_open(at) and at not in seen:
                seen.add(at)
                errors.append(f"{at} 写了未核实，但证据文件没有把这个位置记为待核实")
        return errors
