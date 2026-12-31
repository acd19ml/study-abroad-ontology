"""End-to-end checks for metagraph-job-inventory and metagraph-job-extract on an invented two-repo system.

Run: python -m unittest discover -s lab/skills/tests
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SKILLS = Path(__file__).resolve().parent.parent
INV, SEM = SKILLS / "metagraph-job-inventory" / "scripts", SKILLS / "metagraph-job-extract" / "scripts"

sys.path[:0] = [str(INV), str(SEM)]
import contract  # noqa: E402

FILES = {
    "app/pom.xml": "<project xmlns='http://maven.apache.org/POM/4.0.0'><dependencies><!-- <dependency><artifactId>ghost</artifactId></dependency> -->"
                   "<dependency><groupId>demo.corp</groupId><artifactId>corp-timer</artifactId></dependency>"
                   "<dependency><groupId>org.quartz-scheduler</groupId><artifactId>quartz</artifactId></dependency></dependencies></project>",
    "app/deploy/jobs.yaml": "kind: DemoSchedule\njobs:\n- name: sync-shelf\n  period: 60\n  arg: shelfJob\n- name: sync-book\n  period: 60\n  arg: bookJob\n",
    "app/src/SyncEntry.java": "class SyncEntry {\n  @CorpTimed(\"sync\")\n  void run(String arg) { beans.get(arg).sync(); }\n}\n",
    "app/src/ShelfSync.java": "// 同步书架\nclass ShelfSync {\n  void sync() {\n    if (shelf.closed) return;\n    cache.put(\"shelf_cache\", shelf);\n  }\n}\n",
    "app/lib/tool.jar": b"PK\x00\x01",
    "app/img/logo.png": b"\x89PNG\x00",
    "common/src/Register.java": "class Register {\n  String def = \"0 0/30 * * * ?\"; // 默认时间\n}\n".encode("gbk"),
}
RULES = """rules:
  - {id: P1, name: 公司注解, files: ["*.java"], pattern: '@CorpTimed\\b'}
"""


def run(script: Path, *args, code=0):
    r = subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True)
    if code is not None and r.returncode != code:
        raise AssertionError(f"{script.name} {args[:2]} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout + r.stderr


class Flow(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for name, text in FILES.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.commit("app", "init")
        (self.root / "rules.yaml").write_text(RULES, encoding="utf-8")
        self.inv, self.sem = (self.root / "out/library" / kind for kind in (contract.INVENTORY, contract.EXTRACT))
        self.repos = [f"app={self.root / 'app'}", f"common={self.root / 'common'}"]

    def commit(self, repo, msg):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        d = str(self.root / repo)
        for args in (["init", "-q"], ["add", "-A", "-f"], ["-c", "commit.gpgsign=false", "commit", "-qm", msg]):
            subprocess.run(["git", "-C", d, *args], check=True, env=env, capture_output=True)

    def scan(self):
        return run(INV / "scan.py", "--out", self.inv, "--repos", *self.repos, "--rules", self.root / "rules.yaml")

    def hits(self):
        return [json.loads(x) for x in (self.inv / "_state/hits.jsonl").read_text(encoding="utf-8").splitlines()]

    def save(self, data):
        (self.inv / "_state/inventory.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def check(self, code):
        return run(INV / "inventory.py", "check", "--out", self.inv, "--repos", *self.repos, code=code)

    def hash(self, repo, path, lines=None):
        return run(INV / "inventory.py", "hash", "--repos", f"{repo}={self.root / repo}", "--file", path,
                   *(["--lines", lines] if lines else [])).strip()

    def inventory(self):
        """A complete record set for the invented system."""
        self.scan()
        snaps = yaml.safe_load((self.inv / "_state/scan.yaml").read_text(encoding="utf-8"))["snapshots"]
        dep_file = self.inv / "_state/deps.yaml"
        deps = yaml.safe_load(dep_file.read_text(encoding="utf-8"))
        for d in deps:
            if d["归类"] == "待归类":
                d.update({"归类": "已知时钟", "依据": "注解由此提供"})
        dep_file.write_text(yaml.safe_dump(deps, allow_unicode=True), encoding="utf-8")

        def task(i, arg):
            return {"id": i, "name": arg, "app": "library", "repo": "app", "entry": "SyncEntry#run", "register": "sync",
                    "entry_path": "src/SyncEntry.java", "dispatch": {"arg": arg}, "param_role": "已核实", "target": arg, "route": "分发", "purpose": "技术支撑",
                    "timing": "时间触发关系已核实",
                    "plans": [{"key": f"sync-{arg}", "type": "固定频率", "expression": "period: 60", "description": "每隔 60，单位未核实",
                               "source": "仓内声明", "evidence": ["E-2"]}], "evidence": ["E-1", "E-2"]}
        return {
            "sources": [{"id": r, "app": "library", "name": r, "location": r, "snapshot": snaps[r], "scope": "全部"} for r in ("app", "common")],
            "clocks": [{"repo": "app", "name": "公司平台", "status": "在用"}, {"repo": "common", "name": "默认时间登记", "status": "在用"}],
            "tasks": [task("JOB-0001", "shelfJob"), task("JOB-0002", "bookJob")],
            "evidence": [{"id": "E-1", "source": "app", "path": "src/SyncEntry.java", "symbol": "SyncEntry#run", "lines": "2-3",
                          "hash": self.hash("app", "src/SyncEntry.java", "2-3"), "kind": "代码", "proves": "入口与分发"},
                         {"id": "E-2", "source": "app", "path": "deploy/jobs.yaml", "symbol": "jobs", "hash": self.hash("app", "deploy/jobs.yaml"), "kind": "登记", "proves": "间隔与参数"}],
            "findings": [{"id": "F-001", "at": "app", "how": "声明", "disposition": "关联任务", "refs": ["JOB-0001", "JOB-0002"], "reason": "读过代码",
                          "covers": [{"rule": "*", "source": "app", "path": "src/*"}, {"rule": "R02", "source": "app", "path": "deploy/jobs.yaml"},
                                     {"rule": "R03", "source": "app", "path": "deploy/jobs.yaml"}]},
                         {"id": "F-002", "at": "app/lib", "how": "受阻", "disposition": "排除", "refs": [], "reason": "只是命令行工具",
                          "covers": [{"rule": "BLOCKED", "source": "app", "path": "lib/tool.jar"}]},
                         {"id": "F-004", "at": "app/pom.xml", "how": "依赖", "disposition": "排除", "refs": [], "reason": "只声明依赖，没有装配",
                          "covers": [{"rule": "J04", "source": "app", "path": "pom.xml"}]},
                         {"id": "F-003", "at": "common", "how": "反查", "disposition": "公共依据", "refs": [], "reason": "默认时间",
                          "covers": [{"rule": "R01", "source": "common", "path": "src/Register.java"}]}],
            "checks": {k: {"result": "通过", "note": "已查"} for k in ("机制检查", "关系展开", "独立漏项检查")},
        }

    def publish(self):
        run(INV / "inventory.py", "publish", "--out", self.inv)
        return self.inv / "Job.md"

    def listed(self, path=None):
        """The published list as the extraction side reads it, with its fingerprint."""
        text = (path or self.publish()).read_text(encoding="utf-8")
        return contract.parse_job_md(text)[0], contract.digest(text)

    def task_doc(self):
        """The carrier of the task in the format of references/doc-template.md, as text so that tests can edit it."""
        d = {"code": "sync_shelfJob", "name": "书架缓存自动更新",
             "versionRows": [["文档版本", "v1"], ["状态", "已挖取（mined）"], ["清单来源", "library/job-inventory/Job.md 第 JOB-0001 行"], ["输入依据", "app 代码仓"], ["口径", "Job 原始件 V2"]],
             "basicRows": [["任务编码", "sync_shelfJob"], ["中文名称", "书架缓存自动更新"], ["英文名称", "无"], ["别名", "无"], ["标签", "无"], ["任务描述", "见 2.2"], ["所属应用", "library"],
                           ["任务类型", "PERIOD（周期任务）"], ["载体", "无"], ["装配开关", "见 3.3"]],
             "taskDesc": "每隔 60 更新一次未关闭书架的缓存，让读者看到最新的书架信息。",
             "scheduleRows": [["sync-shelf", "FIXED_RATE", "`period: 60`", "每隔 60 启动，单位待核实", "应用配置 deploy/jobs.yaml", "true", "syncArg: shelfJob"]],
             "paramRows": [["syncArg", "同步对象", "决定同步哪类数据", "String", "true", "无", "书架或图书", "没有默认值"]],
             "ruleRows": [["RULE_SHELF_OPEN", "关闭的书架不处理", "书架没有关闭才更新缓存，已关闭的跳过。", "1", "E-1"]],
             "ruleNote": "RULE_SHELF_OPEN：类型=CONSTRAINT；粒度=ENTITY；关联实体=书架缓存（lib.shelf_cache）的关闭标记（closed）",
             "entityRows": [["lib.shelf_cache", "书架缓存", "", "被更新的对象；一条记录是一个书架"]],
             "switchRows": [["SHELF_MODE", "没有默认值", "按模式更新", "缓存不更新，不报错", "E-1"]],
             "logicKey": "LOGIC_SYNC_SHELF", "logicName": "书架缓存自动更新",
             "entryParas": ["由公司平台启动。", "逐个处理全部书架，没有数据时正常结束。"],
             "stepRows": [["1", "更新书架", "逐个检查，未关闭的更新缓存", "缓存由“N 旧”变为“Y 新”"]],
             "dataOpRows": [["OP_WRITE_CACHE", "更新缓存", "lib.shelf_cache", "写", "RULE_SHELF_OPEN；每个书架一次", "本个书架的缓存不变", "读者看到最新信息"]],
             "deleteNote": "删除：无。",
             "issueRows": [["ISSUE_STALE", "缓存没有更新", "不报错", "缓存不变", "不能自己恢复；人工清理"], ["ISSUE_LOST", "缓存丢失", "会报错", "缓存为空", "能自己恢复"]],
             "issueNote": "\n".join(f"{q}：没有找到相关处理" for q in ("失败影响多大", "能不能重新执行", "会不会自动重试", "重复执行会不会重复生效")),
             "openQuestions": ["间隔的单位：不能回答多久一次；问平台方", "说明：规则的适用范围没有依据"]}
        return "{" + ",\n ".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in d.items()) + "}"

    def record(self, fp, snap):
        tier1 = [f"{c}{i}" for c, n in (("A", 8), ("B", 6), ("C", 4), ("F", 4)) for i in range(1, n + 1)] + ["G1"]
        table = lambda *head: "| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n"
        line = lambda *cells: "| " + " | ".join(cells) + " |\n"
        none = lambda codes, at: "".join(line(i, at, "未发现", "归", "未发现", "查过全部追踪方法") for i in codes)
        proof = lambda i, path, symbol, lines: {"id": i, "source": "app", "path": path, "symbol": symbol, "lines": lines, "kind": "代码", "hash": self.hash("app", path, lines)}
        fm = {"unit_id": "JOB-0001", "unit_type": "job", "code": "sync_shelfJob", "entry": "SyncEntry#run", "purpose": "技术支撑",
              "timing": "时间触发关系已核实", "in_use": "未确认", "status": "完成", "shared_units": [], "route": ["分发"], "route_vs_list": "一致",
              "run": {"run_id": "r1", "inventory_fingerprint": fp, "sources": {"app": snap}},
              "evidence": [proof("E-1", "src/ShelfSync.java", "ShelfSync#sync", "4-4"), proof("E-2", "src/ShelfSync.java", "ShelfSync#sync", "5-5"),
                           proof("E-3", "src/SyncEntry.java", "SyncEntry#run", "2-3")]}
        facts = [("FLD-name", "2.1.中文名称；2.2；4.1", "更新书架缓存", "归", "已核实", "E-2"),
                 ("FLD-category", "2.1.任务类型；架构", "周期更新", "归", "已核实", "E-3"),
                 ("OP-1", "3.2.lib.shelf_cache；5.OP_WRITE_CACHE；6.ISSUE_STALE；6.ISSUE_LOST", "更新缓存", "归", "已核实", "E-2"),
                 ("CF-0", "3.3.SHELF_MODE", "决定是否开放", "归", "已核实", "E-1"),
                 ("SCH-1", "2.3.sync-shelf", "间隔 60", "抄", "已核实", "E-1"), ("SCH-2", "2.3.sync-shelf.说明", "单位", "归", "待核实", "缺平台说明"),
                 ("PRM-1", "2.4.syncArg", "同步哪类数据", "归", "已核实", "E-1"), ("RL-1", "3.1.RULE_SHELF_OPEN", "关闭的跳过", "归", "已核实", "E-1")]
        again = (("RE-SCOPE", "失败影响多大"), ("RE-ALLOWED", "能不能重新执行"), ("RE-AUTO", "会不会自动重试"), ("RE-EFFECT", "重复执行会不会重复生效"))
        body = ("## 1 事实与依据\n" + table("编号", "位置", "内容", "取法", "核实状态", "证据") + "".join(line(*f) for f in facts)
                + none(("SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "IS-ENTRY", "IS-SILENT", "IS-STALL", "IS-MIDWAY"), "—")
                + "".join(none((c,), f"6.{q}") for c, q in again)
                + "\n" + table("用户问题", "优先读取", "回答边界") + "".join(line(q, "3.1", "只说明处理逻辑") for q in ("做什么", "为什么没更新", "能不能重跑"))
                + "## 2 未核实与冲突\n" + table("编号", "位置", "原因", "待核项") + line("Q-1", "2.3.sync-shelf.说明", "平台登记", "间隔的单位")
                + "## 3 技术检查\n" + table("编号", "项", "内容", "取法", "核实状态", "证据")
                + none(tier1 + ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED"], "x")
                + "\n" + table("项", "值") + line("入口方法", "SyncEntry.run（SyncEntry.java:3）") + line("入口类型", "公司平台回调") + line("代码仓", "app")
                + "\n" + table("序", "方法", "类", "深度", "动作") + line("1", "run", "SyncEntry", "0", "分发") + line("2", "sync", "ShelfSync", "1", "更新书架")
                + "\n" + table("指标", "值") + line("扫描方法", "2") + line("调用链最大深度", "1") + "\n没有任务关系，查过全部追踪方法。\n"
                + "\n" + table("证据", "类型", "代码原文", "业务含义", "含义来源", "去向") + line("E-1:4", "条件", "`if (shelf.closed)`", "跳过关闭的书架", "原文自明", "3.1.RULE_SHELF_OPEN")
                + line("E-2:5", "调用", '`cache.put("shelf_cache", shelf)`', "更新缓存", "原文自明", "5.OP_WRITE_CACHE；终点：直接写缓存") + line("E-3:3", "调用", "`beans.get(arg).sync()`", "按参数更新书架", "原文自明", "继续读：E-1")
                + "## 4 证据明细\n" + table("证据编号", "支持什么", "位置", "关键原文")
                + line("E-1", "排除条件", "a", "`a \\| b`") + line("E-2", "动作", "b", "y") + line("E-3", "入口", "c", "z"))
        return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body

    def old_doc(self):
        """The same task as skill 1.7 wrote it."""
        def table(head, *lines):
            return "\n".join("| " + " | ".join(r) + " |" for r in (head, ["---"] * len(head), *lines)) + "\n\n"

        def item(head, *names, **said):
            return f"#### {head}\n\n" + "".join(f"**{n}**　{said.get(n, f'说明{n}。')}\n\n" for n in names)
        issue = ("现象", "发生条件", "错误码", "数据状态", "怎么处理")
        empty = lambda name: [name, "（空）", "没有登记资料"]
        return ("# 书架缓存自动更新\n\n## 版本记录\n\n" + table(["版本", "日期", "变更内容", "状态"], ["V1.0", "2026-01-31", "初版", "评审稿"])
                + "## 01 业务描述\n\n每隔 60 更新一次未关闭书架的缓存，让读者看到最新的书架信息。\n\n## 02 基本信息\n\n"
                + table(["字段", "值", "说明"], ["语义类型", "TASK", ""], ["code", "TASK_LIB_SYNC_SHELF", ""], ["name", "书架缓存自动更新", ""], empty("nameEn"), empty("aliases"),
                        empty("tags"), ["applicationCode", "library", ""], empty("businessObject"), empty("productCode"), empty("taskType"), ["category", "PERIOD", ""],
                        empty("carrier"), empty("switchConfig"))
                + "## 03 代码架构\n\n" + table(["项", "值"], ["入口方法", "SyncEntry.run（SyncEntry.java:3）"], ["入口类型", "公司平台回调"], ["代码仓", "app"])
                + table(["序", "方法", "类", "深度", "动作"], ["1", "run", "SyncEntry", "0", "分发"], ["2", "sync", "ShelfSync", "1", "更新书架（STEP_01）"])
                + table(["指标", "值"], ["扫描方法", "2"], ["调用链最大深度", "1"])
                + "## 04 核心元素\n\n### 4.1 调度规格 · scheduling\n\n#### 【sync-shelf】定时更新\n\n"
                + table(["字段", "值"], ["scheduleType", "FIXED_RATE"], ["scheduleExpression", "`period: 60`"], ["configurationSource", "应用配置 deploy/jobs.yaml"],
                        ["enabled", "true"], ["parameterBindings", "syncArg: shelfJob"])
                + "**启动时间**　每隔 60 启动，单位未核实。\n\n**处理范围**　全部书架。\n\n**生效情况**　配置中为启用。\n\n### 4.2 任务参数 · parameters\n\n"
                + table(["code", "name", "dataType", "required", "defaultValue", "valueRange", "description"], ["syncArg", "同步对象", "String", "是", "", "", "决定同步哪类数据"])
                + item("【syncArg】同步对象", "作用", "取值", "不传时") + "### 4.3 数据操作 · dataOperations\n\n"
                + table(["顺序", "code", "操作", "表", "动作", "操作条件", "频次", "失败影响"],
                        ["1", "OP_WRITE_CACHE", "更新缓存", "lib.shelf_cache", "UPDATE", "RULE_LIB_SHELF_OPEN", "每个书架一次", "本个书架的缓存不变"])
                + "## 05 业务处理逻辑\n\n### 一、业务处理概述\n\n由公司平台启动。\n\n"
                + table(["要点", "内容"], *([k, f"说明{k}"] for k in ("数据从哪来", "处理单位", "哪些参与", "哪些被排除", "时间条件", "顺序和上限", "没有数据时")))
                + "### 三、业务处理逻辑\n\n"
                + table(["步骤", "名称", "处理内容（条件、动作、结果）", "关键规则/依据", "代码位置"], ["STEP_01", "更新书架", "逐个检查，未关闭的更新缓存", "RULE_LIB_SHELF_OPEN", "ShelfSync.java:4"])
                + "**规则正文**\n\n#### STEP_01 的规则\n\n##### 【RULE_LIB_SHELF_OPEN】关闭的书架不处理\n\n"
                + table(["属性", "内容"], ["规则分类", "CONSTRAINT"], ["代码位置", "ShelfSync.java:4"])
                + "**适用条件**　每个书架。\n\n**规则内容**　书架没有关闭。\n\n**关联实体**\n\n"
                + table(["实体（表名）", "属性（字段）"], ["书架缓存（lib.shelf_cache）", "关闭标记（`closed`）"]) + "**补充口径**　没有空值。\n\n**规则结果**　未关闭的更新缓存；已关闭的跳过。\n\n### 四、业务状态变化\n\n"
                + table(["业务实体", "状态属性", "原状态", "触发特性或事件", "生效条件", "目标状态", "业务影响"],
                        ["书架缓存", "fresh", "N 旧", "STEP_01 更新书架", "RULE_LIB_SHELF_OPEN", "Y 新", "读者看到最新信息"])
                + "### 五、特殊场景与异常处理\n\n"
                + table(["problemKey", "问题", "会不会报错", "影响范围", "能否自己恢复"], ["ISSUE_STALE", "缓存没有更新", "不会", "一个书架", "不能"], ["ISSUE_LOST", "缓存丢失", "会", "全部书架", "能"])
                + item("【ISSUE_STALE】缓存没有更新", *issue) + item("【ISSUE_LOST】缓存丢失", *issue) + "**重跑与恢复**\n\n"
                + table(["问题", "回答"], *([q, "没有找到相关处理"] for q in ("失败影响多大", "能不能重新执行", "会不会自动重试", "重复执行会不会重复生效")))
                + "### 六、业务处理结果及影响\n\n" + table(["结果", "怎样判断", "业务上意味着什么"], ["完成", "缓存已更新", "读者看到最新信息"])
                + "## 06 业务规则\n\n" + table(["规则编码", "规则名称", "分类", "应用场景", "触发条件", "触发结果", "代码位置"],
                                             ["RULE_LIB_SHELF_OPEN", "关闭的书架不处理", "CONSTRAINT", "STEP_01 更新书架", "书架没有关闭。", "未关闭的更新缓存；已关闭的跳过。", "ShelfSync.java:4"])
                + "## 08 核心实体\n\n" + table(["实体（表名/编码）", "名称", "读写", "主实体", "角色与识别依据", "关键属性"], ["lib.shelf_cache（待匹配）", "书架缓存", "写", "是", "被更新的对象", "fresh"])
                + "**业务粒度**　一条记录是一个书架。\n\n## 10 关联关系\n\n### 10.1 关联资产\n\n"
                + table(["来源", "关系类型", "目标", "用途与触发条件", "依据定位"], ["TASK_LIB_SYNC_SHELF", "WRITES", "lib.shelf_cache", "STEP_01 未关闭时更新", "ShelfSync.java:5"])
                + "### 10.2 关联配置\n\n" + table(["配置键", "配置名称", "类型", "适用范围", "误配置影响", "来源与代码位置"], ["SHELF_MODE", "书架模式", "LOOKUP", "全局", "缓存不更新", "快码，ShelfSync.java:4"])
                + item("【SHELF_MODE】书架模式", "控制什么", "怎样匹配", "各取值的结果", "未配置或配错")
                + "## 13 消费指引\n\n" + table(["用户问题", "优先读取", "回答边界"], *([q, "05 章", "只说明处理逻辑"] for q in ("做什么", "为什么没更新", "能不能重跑")))
                + "## 14 证据与待核\n\n" + table(["关键事实", "所在章节", "依据定位", "核实状态", "缺口与影响"], ["关闭的跳过", "05 章三", "ShelfSync.java:4", "已核实", "无"])
                + table(["待核项", "缺口与影响", "建议核对来源"], ["间隔的单位", "不能回答多久一次", "平台方"]))

    def old_record(self, record):
        """The evidence file of record() with the positions and front matter of 1.x."""
        for a, b in (("2.1.中文名称；2.2；4.1", "name；description；05章一；05章六；状态.fresh.N 旧→Y 新"), ("2.1.任务类型；架构", "category；03章"), ("3.2.lib.", "relatedEntities.lib."), ("；5.OP_", "；dataOperations.OP_"),
                     ("| 5.OP_", "| dataOperations.OP_"), ("6.ISSUE", "potentialIssues.ISSUE"), ("3.3.SHELF", "relatedConfigurations.SHELF"), ("2.3.sync-shelf.说明", "scheduling.sync-shelf.scheduleExpression"),
                     ("2.3.sync-shelf", "scheduling.sync-shelf"), ("2.4.syncArg", "parameters.syncArg"), ("3.1.RULE", "RULE"), ("RULE_SHELF", "RULE_LIB_SHELF"), ("| 6.", "| 重跑."),
                     ("code: sync_shelfJob", "code: TASK_LIB_SYNC_SHELF")):
            self.assertIn(a, record)
            record = record.replace(a, b)
        first, rest = record.split("\n| 用户问题 |")
        third, ledger = rest.split("\n| 项 | 值 |")[0], "\n| 证据 | 类型 |" + rest.split("\n| 证据 | 类型 |")[1]
        return first + "\n## 2 未核实与冲突" + third.split("## 2 未核实与冲突")[1] + ledger

    def test_old_documents_are_carried_over(self):
        """1.x to V2: everything written is moved by title, what is missing blocks validation, and versions are not trusted."""
        check, record = self.prepared()
        name, state = "S2A-TASK-书架缓存自动更新-V1.0.md", self.sem / "_state"
        work = state / "work/JOB-0001"
        old = self.old_record(record).replace("run_id: r1", "run_id: r1\n  skill_version: '0.6'\n  standard_version: '1.7'")  # mixed up

        def convert(doc, record, code=0):
            for folder, text in (("jobs", doc), ("evidence", record)):
                (self.sem / folder).mkdir(parents=True, exist_ok=True)
                (self.sem / folder / name).write_text(text, encoding="utf-8")
            shutil.rmtree(work, ignore_errors=True)
            said = run(SEM / "convert_v1.py", self.sem / "jobs" / name, "--code", "sync_shelfJob", "--out", work, code=code)
            return said, *((work / p).read_text(encoding="utf-8") if not code else "" for p in ("carriers/sync_shelfJob.json", "evidence/sync_shelfJob.md"))
        said, carrier, evidence = convert(self.old_doc(), old)
        data = json.loads(carrier)
        self.assertEqual(data["versionRows"][2][1], f"{self.sem.parent.name}/job-inventory/Job.md 第 JOB-0001 行")
        self.assertEqual(data["ruleRows"], [["RULE_LIB_SHELF_OPEN", "关闭的书架不处理", "每个书架。书架没有关闭。没有空值。未关闭的更新缓存；已关闭的跳过。", "1", "E-1"]])
        self.assertIn("关联实体=书架缓存（lib.shelf_cache）的关闭标记（closed）", data["ruleNote"])
        self.assertIn("由“N 旧”变为“Y 新”", data["stepRows"][0][3])
        self.assertIn("时区待核实", data["scheduleRows"][0][3])
        self.assertEqual(data["scheduleRows"][0][1:3], ["FIXED_RATE", "`period: 60`"])
        self.assertIn("| OP-1 | 3.2.lib.shelf_cache；5.OP_WRITE_CACHE；6.ISSUE_STALE；6.ISSUE_LOST |", evidence)
        self.assertIn("| 原文自明 | 5.OP_WRITE_CACHE；终点：直接写缓存 |", evidence)
        self.assertNotRegex(evidence, "skill_version|standard_version|potentialIssues|STEP_0|05章")
        self.assertIn("草稿已经存在", run(SEM / "convert_v1.py", self.sem / "jobs" / name, "--code", "sync_shelfJob", "--out", work, code=1))
        run(SEM / "code_points.py", work / "evidence/sync_shelfJob.md", "--repos", *self.repos)

        # the other layout of 1.x: the same titles under other numbers give the same draft
        swapped = self.old_doc().replace("## 04 核心元素", "## 03 核心元素").replace("## 05 业务处理逻辑", "## 04 业务处理逻辑").replace("05 章", "04 章")
        swapped = re.sub(r"### 4\.([123])", r"### 3.\1", swapped)
        a, b = swapped.index("## 03 代码架构"), swapped.index("## 03 核心元素")
        c = swapped.index("## 06 业务规则")
        swapped = swapped[:a] + swapped[b:c] + swapped[a:b].replace("## 03", "## 05") + swapped[c:]
        _, other, proof = convert(swapped, old.replace("03章", "05章~").replace("05章一", "04章一").replace("05章六", "04章六").replace("05章~", "05章"))
        self.assertEqual((other, proof), (carrier, evidence))

        # a plan known from the platform only is taken out, and so is the platform export
        fm = old.replace("- id: E-3\n", "- id: E-4\n  source: app\n  path: export.csv\n  lines: 1-1\n  kind: 平台导出\n- id: E-3\n").replace("| 间隔 60 | 抄 | 已核实 | E-1 |", "| 间隔 60 | 抄 | 已核实 | E-4 |")
        _, other, proof = convert(self.old_doc(), fm)
        self.assertEqual(json.loads(other)["scheduleRows"], [["待核实"] * 7])
        self.assertNotIn("kind: 平台导出", proof)
        self.assertIn("计划 sync-shelf，没有写进 2.3", proof)
        self.assertNotIn("间隔的单位：代码仓中没有依据", other)  # the question about the time is there already

        # what the old document does not say stays visible and is refused
        said, _, _ = convert(self.old_doc().replace("**规则结果**　未关闭的更新缓存；已关闭的跳过。", "").replace("| STEP_01 更新书架 | RULE_LIB_SHELF_OPEN | Y 新", "| STEP_01 更新书架 | — | Y 新"), old)
        self.assertIn("dataOpRows 〈待补：结果去向〉", said)
        self.assertIn("没替换的模板占位", run(SEM / "validate_doc.py", work / "carriers/sync_shelfJob.json", "--repos", *self.repos, code=1))
        self.assertIn("没有代码登记表", convert(self.old_doc(), re.sub(r"(?m)^\| (证据 \| 类型|E-\d:\d).*\n", "", old), code=1)[0])
        self.assertIn("旧文档缺少章节", convert(self.old_doc().replace("## 08 核心实体", "## 08 其他"), old, code=1)[0])

        # to the end: fill in, render, validate, publish; the script writes the versions
        _, carrier, evidence = convert(self.old_doc(), old)
        path = work / "carriers/sync_shelfJob.json"
        for f, pairs in ((path, self.FILLED), (work / "evidence/sync_shelfJob.md", self.PROVED)):
            text = f.read_text(encoding="utf-8")
            for x, y in pairs:
                self.assertIn(x, text)
                text = text.replace(x, y)
            f.write_text(text, encoding="utf-8")
        run(SEM / "render_job_v2.py", path)
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md")
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, "--repos", *self.repos)
        from common import SKILL_VERSION, read_doc
        from standard import STANDARD_VERSION
        done = read_doc(self.sem / "evidence/sync_shelfJob.md")[0]["run"]
        self.assertEqual((done["skill_version"], done["standard_version"]), (SKILL_VERSION, STANDARD_VERSION))
        self.assertIn(f"skill 版本：{SKILL_VERSION}\n", (SEM.parent / "README.md").read_text(encoding="utf-8"))

    FILLED = (("粒度=〈待补：粒度〉", "粒度=ENTITY"), ("〈待补：任务数据表和归属标志〉", "`lib.shelf_cache`，整张表归本任务。"), ("〈待补：默认值；没有默认值就写明〉", "没有默认值"))
    PROVED = (("| 2.1.载体 | 任务数据表和归属标志 | 归 | 已核实 | 〈待补：证据编号〉 |", "| 2.1.载体 | 归属 | 归 | 已核实 | E-1 |"),)

    def write_unit(self, doc, record, name="sync_shelfJob", uid="JOB-0001"):
        """A draft: the carrier, the evidence file and, when the carrier can be read, the rendered document."""
        from render_job_v2 import document
        work = self.sem / "_state/work" / uid
        path = work / "carriers" / f"{name}.json"
        for p, text in ((path, doc), (work / "evidence" / f"{name}.md", record)):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        (work / "Job").mkdir(exist_ok=True)
        try:
            made, text = document(path)
            (work / "Job" / made).write_bytes(text.encode("utf-8"))
        except SystemExit:
            pass
        return path

    def test_contract_copies_are_identical(self):
        self.assertEqual((INV / "contract.py").read_bytes(), (SEM / "contract.py").read_bytes())
        self.assertEqual((INV.parent / "references/handoff.md").read_bytes(), (SEM.parent / "references/handoff.md").read_bytes())

    def test_scan(self):
        self.scan()
        found = {(h["rule"], h["path"]) for h in self.hits()}
        for want in [("P1", "src/SyncEntry.java"), ("R02", "deploy/jobs.yaml"), ("R01", "src/Register.java"), ("BLOCKED", "lib/tool.jar")]:
            self.assertIn(want, found)
        self.assertIn("默认时间", next(h["text"] for h in self.hits() if h["rule"] == "R01"))  # GBK decoded
        deps = {d["坐标"]: d["归类"] for d in yaml.safe_load((self.inv / "_state/deps.yaml").read_text(encoding="utf-8"))}
        self.assertEqual(deps, {"demo.corp:corp-timer": "待归类", "org.quartz-scheduler:quartz": "已知时钟"})

    def test_ids_survive_line_shift(self):
        self.scan()
        before = {h["id"] for h in self.hits()}
        p = self.root / "common/src/Register.java"
        p.write_bytes(b"\n\n" + p.read_bytes())
        self.scan()
        self.assertEqual(before, {h["id"] for h in self.hits()})

    def test_closure_states(self):
        inv = self.inventory()
        self.save(inv)
        self.assertIn("范围内已闭合", self.check(0))

        self.save({**inv, "findings": inv["findings"][:-1]})  # one hit without a disposition
        self.assertIn("src/Register.java", self.check(2))
        self.save({**inv, "checks": {}})  # agent checks never claimed as passed
        self.assertIn("未执行\t关系展开", self.check(2))
        self.save({**inv, "gaps": [{"id": "G-1", "what": "缺过程源码", "affects_set": True}]})
        self.check(2)

        dup = json.loads(json.dumps(inv))
        dup["tasks"][1]["dispatch"] = {"arg": "shelfJob"}
        self.save(dup)
        self.assertIn("重复", self.check(1))
        self.assertIn("核验失败", run(INV / "inventory.py", "publish", "--out", self.inv, code=1))
        num = json.loads(json.dumps(inv))
        num["tasks"][0]["dispatch"] = {"arg": 1}
        self.save(num)
        self.assertIn("加引号", self.check(1))

        self.save(inv)
        self.check(0)
        (self.root / "app/src/New.java").write_text("class New {}")
        self.commit("app", "more")
        self.assertIn("代码仓当前是", self.check(1))

    def test_platform_reconcile_both_ways(self):
        inv = self.inventory()
        inv["materials"] = [{"id": "MAT-1", "kind": "平台任务清单", "location": "x", "exported_at": "2026-01-01"}]
        self.save(inv)
        csv = self.root / "p.csv"
        csv.write_text("名称\tURL\n书架\thttp://h/library/cb/sync?arg=shelfJob\n别的应用\thttp://h/other/cb/sync?arg=bookJob\n旧任务\thttp://h/library/cb/old\n补跑\thttp://h/library/cb/sync?arg=bookJob&days=3\n", encoding="utf-8")
        args = ("import-platform", "--out", self.inv, "--csv", csv, "--material", "MAT-1", "--url-col", "URL", "--name-col", "名称")
        self.assertIn("自动对应 1 行", run(INV / "inventory.py", *args))
        self.assertIn("导入 0 行", run(INV / "inventory.py", *args))
        out = self.check(2)
        self.assertIn("JOB-0002 不在平台清单中", out)
        self.assertIn("旧任务", out)
        recs = yaml.safe_load((self.inv / "_state/inventory.yaml").read_text(encoding="utf-8"))["reconcile"]
        self.assertIn("没有这组计划参数：JOB-0002", next(r["reason"] for r in recs if "补跑" in r["item"]))

    def test_several_plans_belong_to_one_task(self):
        inv = self.inventory()
        plan = inv["tasks"][1]["plans"][0]
        inv["tasks"][1]["plans"] = [{**plan, "key": k, "bindings": {"org": k}} for k in ("north", "south")]
        inv["tasks"][1]["plans"].append({"key": "p3", "type": "未知", "description": "平台有登记，时间未知", "source": "平台导出",
                                         "environment": "未注明", "bindings": {"org": "east"}, "evidence": ["E-2"]})
        inv["materials"] = [{"id": "MAT-1", "kind": "平台任务清单", "location": "x", "exported_at": "2026-01-01"}]
        inv["code_only"] = [{"task": "JOB-0001", "whereabouts": "暂不能判断"}]
        self.save(inv)
        csv = self.root / "p.csv"
        csv.write_text("n,u,on\n" + "".join(f"{o},http://h/library/cb/sync?arg=bookJob&org={o},Y\n" for o in ("north", "south", "east")), encoding="utf-8")
        self.assertIn("自动对应 3 行", run(INV / "inventory.py", "import-platform", "--out", self.inv, "--csv", csv, "--material", "MAT-1",
                                       "--url-col", "u", "--name-col", "n", "--keep-col", "on"))
        self.check(0)
        run(INV / "inventory.py", "render", "--out", self.inv)
        text = (self.inv / "inventory.md").read_text(encoding="utf-8")
        self.assertIn("| 定时任务（主表行数） | 2 |", text)
        self.assertIn("| 调度计划 | 4 |", text)
        self.assertEqual(yaml.safe_load((self.inv / "_state/inventory.yaml").read_text(encoding="utf-8"))["reconcile"][0]["fields"], {"on": "Y"})

    def test_plan_rules(self):
        base = self.inventory()

        def broken(**change):
            inv = json.loads(json.dumps(base))
            inv["tasks"][0]["plans"][0].update(change)
            self.save(inv)
            return self.check(1)
        self.assertIn("没有任何已知时间", broken(type="未知"))
        self.assertIn("只能是 true 或 false", broken(enabled="未知"))
        self.assertIn("须写明环境", broken(source="平台导出"))
        self.assertIn("既决定做什么又只作计划参数", broken(bindings={"arg": "x"}))

    def test_database_snapshot_is_a_source(self):
        inv = self.inventory()
        db = self.root / "db"
        (db / "source/lib").mkdir(parents=True)
        (db / "source/lib/close_all.sql").write_text("CREATE PROCEDURE lib.close_all()\nBEGIN END\n", encoding="utf-8")
        (db / "jobs.csv").write_text("job_id,job_name,schema,interval,start_date,end_date,enabled,what\n7,,lib,interval '1 day',,,true,call lib.close_all()\n", encoding="utf-8")
        self.repos.append(f"DB-1={db}")
        self.scan()
        snap = yaml.safe_load((self.inv / "_state/scan.yaml").read_text(encoding="utf-8"))["snapshots"]["DB-1"]
        inv["sources"].append({"id": "DB-1", "app": "library", "name": "数据库快照", "location": "db", "snapshot": snap, "scope": "测试环境"})
        inv["clocks"].append({"repo": "DB-1", "name": "数据库作业", "status": "在用"})
        self.save(inv)
        self.assertIn("J16", self.check(2))  # an unhandled in-database job keeps the inventory open
        inv["evidence"] += [{"id": "E-3", "source": "DB-1", "path": "source/lib/close_all.sql", "symbol": "lib.close_all", "kind": "过程源码",
                             "hash": self.hash("db", "source/lib/close_all.sql"), "proves": "入口"},
                            {"id": "E-4", "source": "DB-1", "path": "jobs.csv", "lines": "2-2", "hash": self.hash("db", "jobs.csv", "2-2"), "kind": "登记", "proves": "间隔"}]
        inv["tasks"].append({"id": "JOB-0003", "name": "close_all", "app": "library", "repo": "DB-1", "entry": "lib.close_all", "entry_path": "source/lib/close_all.sql",
                             "dispatch": {}, "target": "lib.close_all", "route": "存储过程", "purpose": "业务", "timing": "时间触发关系已核实", "evidence": ["E-3", "E-4"],
                             "plans": [{"key": "7", "type": "固定频率", "expression": "interval '1 day'", "description": "每天", "source": "数据库登记",
                                        "environment": "测试", "enabled": True, "evidence": ["E-4"]}]})
        inv["findings"].append({"id": "F-009", "at": "DB-1", "how": "登记", "disposition": "关联任务", "refs": ["JOB-0003"], "reason": "库内作业",
                                "covers": [{"rule": "J16", "source": "DB-1", "path": "jobs.csv"}]})
        self.save(inv)
        self.check(0)
        run(SEM / "progress.py", "init", "--state", self.sem / "_state", "--model", "Demo", "--list", self.publish(), "--repos", *self.repos)
        self.assertIn("JOB-0003", run(SEM / "progress.py", "next", "--state", self.sem / "_state"))

    def test_unknown_trigger_is_not_counted(self):
        inv = self.inventory()
        inv["tasks"][1].update(timing="触发方式未知", plans=[])
        self.save(inv)
        self.assertIn("须在 situation 写明具体情况", self.check(1))
        inv["tasks"][1].update(situation="收到平台消息后执行；仓内没有时间声明，已查 deploy", question="由谁、按什么时间发出消息")
        self.save(inv)
        self.check(0)
        self.assertIn("纳入中触发方式未知 1 个", run(INV / "inventory.py", "publish", "--out", self.inv))
        listed, _ = self.listed(self.inv / "Job.md")
        note = listed["objects"][1]["note"]
        self.assertEqual((note["触发方式"], note["情况"]), ("未知", "收到平台消息后执行，仓内没有时间声明，已查 deploy"))
        self.assertEqual(listed["questions"][0]["需要确认的事实"], "由谁、按什么时间发出消息")
        self.assertIn("| 定时任务（主表行数） | 1 |", (self.inv / "inventory.md").read_text(encoding="utf-8"))
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md")
        self.assertIn("JOB-0002", run(SEM / "progress.py", "next", "--state", state))  # still mined

    def test_mining_only_needs_job_md(self):
        inv = self.inventory()
        self.save(inv)
        self.check(0)
        moved = self.root / "elsewhere.md"
        shutil.copy(self.publish(), moved)
        shutil.rmtree(self.inv)  # the two sides share nothing but the file
        state = self.sem / "_state"
        repo_args = ("--repos", *self.repos)
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", moved, *repo_args)
        self.assertEqual(run(SEM / "progress.py", "next", "--state", state).count("待处理"), 2)

        listed, fp = self.listed(moved)
        path = self.write_unit(self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]))
        rep = json.loads(run(SEM / "validate_doc.py", path, *repo_args))
        self.assertEqual((rep["errors"], rep["warnings"]), ([], []))
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, *repo_args)
        run(SEM / "progress.py", "feedback", "--out", self.sem, "--kind", "漏检", "--at", "app:src/X.java", "--text", "还有一个入口")
        run(SEM / "build_index.py", "--out", self.sem)
        index = (self.sem / "index.md").read_text(encoding="utf-8")
        self.assertIn("| JOB-0001 | sync_shelfJob | [书架缓存自动更新](../../Demo/Job/sync_shelfJob.md) | library | 1 |", index)
        formal = self.root / "out/Demo/Job/sync_shelfJob.md"
        self.assertEqual(run(SEM / "render_job_v2.py", "--lint", formal).strip(), "符合 V2")
        self.assertIn("sync_shelfJob,WRITES,lib.shelf_cache,更新缓存：RULE_SHELF_OPEN；每个书架一次,ShelfSync.java:5-5", (self.sem / "relations.csv").read_text(encoding="utf-8"))
        self.assertIn("漏检 1 项", index)
        self.assertIn("1 张表的实体编码待匹配", index)
        self.assertIn("lib.shelf_cache,书架缓存,待匹配,sync_shelfJob,JOB-0001,写,被更新的对象", (self.sem / "entities.csv").read_text(encoding="utf-8"))
        self.assertIn("调度平台任务清单（未执行）", index)  # never claims to be the full set without it

        self.assertFalse((state / "work/JOB-0001").exists())  # the draft moved, nothing is left behind

        # codes are what other systems refer to: a lost one is reported, a duplicate is refused
        renamed = [t.replace("RULE_SHELF_OPEN", "RULE_OTHER") for t in (self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]))]
        self.write_unit(*renamed)
        done = ("done", "JOB-0001", "--state", state, *repo_args)
        self.assertIn("RULE_SHELF_OPEN", run(SEM / "progress.py", *done))
        self.write_unit(*renamed)
        pf = state / "progress.yaml"
        saved = pf.read_text(encoding="utf-8")
        data = yaml.safe_load(saved)
        data["units"]["JOB-0002"]["codes"] = {"任务": ["sync_shelfJob"]}
        pf.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        self.assertIn("已被 JOB-0002 使用", run(SEM / "progress.py", *done, code=1))
        shutil.rmtree(state / "work/JOB-0001")
        pf.write_text(saved, encoding="utf-8")

        # a new version replaces the old files, which move to history
        self.write_unit(self.task_doc().replace('"v1"', '"v2"'), self.record(fp, listed["sources"][0]["snapshot"]))
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, *repo_args)
        self.assertEqual([p.name for p in (self.sem / "carriers").iterdir()], ["sync_shelfJob.json"])
        self.assertTrue(all((state / "history/sync_shelfJob/v1" / x).exists() for x in ("carriers/sync_shelfJob.json", "evidence/sync_shelfJob.md", "Job/sync_shelfJob.md")))
        self.assertIn("| 文档版本 | v2 |", formal.read_text(encoding="utf-8"))

        # a document some other scope put there is never overwritten
        data = yaml.safe_load(pf.read_text(encoding="utf-8"))
        data["units"]["JOB-0001"].pop("published")
        pf.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        before = formal.read_bytes()
        self.write_unit(self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]))
        self.assertIn("不是本单元发布的", run(SEM / "progress.py", *done, code=1))
        self.assertEqual(formal.read_bytes(), before)
        path = self.sem / "evidence/sync_shelfJob.md"

        # one line of evidence changes: only the conclusion that cites it must be redone
        p = self.root / "app/src/ShelfSync.java"
        p.write_text(p.read_text(encoding="utf-8").replace("shelf);", "shelf, 5);"), encoding="utf-8")
        self.commit("app", "change")
        new = subprocess.run(["git", "-C", str(self.root / "app"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        repo = f"app={self.root / 'app'}@{new}"
        self.assertIn("JOB-0001", run(SEM / "impact.py", "affected", "--out", self.sem, "--repo", repo))
        reuse = yaml.safe_load(run(SEM / "impact.py", "reuse", "--doc", self.sem / "evidence" / path.name, "--repo", repo))
        self.assertIn("RL-1", reuse["reusable"])
        self.assertIn("FLD-name", reuse["redo"])

    def test_ready_units_come_one_stage_at_a_time(self):
        self.save(self.inventory())
        self.check(0)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.publish())
        run(SEM / "progress.py", "add-shared", "table-x", "table-y", "--type", "table", "--state", state)
        run(SEM / "progress.py", "add-shared", "base-z", "--type", "base", "--state", state)
        ready = lambda: [l.split("\t")[0] for l in run(SEM / "progress.py", "next", "--ready", "--state", state).splitlines()]
        self.assertEqual(ready(), ["base-z"])
        self.assertIn("_state/work/base-z", run(SEM / "progress.py", "start", "base-z", "--state", state))
        self.assertEqual(ready(), [])  # the next stage waits for the one that is running
        pf = state / "progress.yaml"

        def finish(*units):
            data = yaml.safe_load(pf.read_text(encoding="utf-8"))
            for u in units:
                data["units"][u]["status"] = "完成"
            pf.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        finish("base-z")
        self.assertEqual(ready(), ["table-x", "table-y"])
        finish("table-x", "table-y")
        self.assertEqual(set(ready()), {"JOB-0001", "JOB-0002"})
        self.assertIn("应有一份草稿，实际 0 份", run(SEM / "progress.py", "done", "JOB-0001", "--state", state, code=1))

    def test_output_stays_in_its_place(self):
        self.save(self.inventory())
        self.check(0)
        scan = lambda out, *repos, code=1: run(INV / "scan.py", "--out", out, "--repos", *(repos or self.repos), code=code)
        self.assertIn("<范围>/job-inventory", scan(self.root / "out/library"))
        self.assertIn("在代码仓 app 内", scan(self.root / "app/out/job-inventory"))
        before = (self.inv / "_state/hits.jsonl").read_bytes()
        self.assertIn("已用于来源 app、common，这次没有 app", scan(self.inv, self.repos[1]))  # another group of sources
        self.assertEqual(before, (self.inv / "_state/hits.jsonl").read_bytes())
        scan(self.root / "out/other/job-inventory", self.repos[1], code=0)

        # a leftover script stops publishing; throwaway files belong in _state/tmp, which is emptied
        (self.inv / "find_jobs.py").write_text("x", encoding="utf-8")
        (self.inv.parent / "notes.txt").write_text("x", encoding="utf-8")
        said = run(INV / "inventory.py", "publish", "--out", self.inv, code=1)
        self.assertIn("find_jobs.py", said)
        self.assertIn("../notes.txt", said)
        self.assertFalse((self.inv / "Job.md").exists())
        (self.inv.parent / "notes.txt").unlink()
        (self.inv / "_state/tmp").mkdir()
        (self.inv / "find_jobs.py").replace(self.inv / "_state/tmp/find_jobs.py")
        listed = self.publish()
        self.assertFalse((self.inv / "_state/tmp").exists())

        state = self.sem / "_state"
        self.assertIn("<范围>/job-extract", run(SEM / "progress.py", "init", "--state", self.root / "out/job-extract/x/_state", "--model", "Demo", "--list", listed, code=1))
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", listed)
        self.assertIn("不能与范围同名", run(SEM / "progress.py", "init", "--state", self.root / "out/fresh/job-extract/_state", "--list", listed, code=2))
        other = self.root / "other.md"
        other.write_text(listed.read_text(encoding="utf-8").replace("common（基线", "elsewhere（基线"), encoding="utf-8")
        self.assertIn("这次没有 common", run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", other, code=1))
        (self.sem / "jobs").mkdir()
        (self.sem / "jobs/S2A-TASK-书架-V1.0.md.tmp").write_text("x", encoding="utf-8")
        self.assertIn("V1.0.md.tmp", run(SEM / "build_index.py", "--out", self.sem, code=1))

    def test_different_wording_is_listed(self):
        self.save(self.inventory())
        self.check(0)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.publish())
        listed, fp = self.listed()
        docs = {"JOB-0001": (self.task_doc(), "甲"), "JOB-0002": (self.task_doc().replace("关闭标记（closed）", "停用标记（closed）"), "乙")}
        for uid, (doc, name) in docs.items():
            for folder, text in ((f"carriers/{name}.json", doc), (f"evidence/{name}.md", self.record(fp, listed["sources"][0]["snapshot"]).replace("unit_id: JOB-0001", f"unit_id: {uid}"))):
                (self.sem / folder).parent.mkdir(exist_ok=True)
                (self.sem / folder).write_text(text, encoding="utf-8")
        said = run(SEM / "build_index.py", "--out", self.sem)
        self.assertIn("说法不一致：字段 lib.shelf_cache.closed　停用标记（JOB-0002）；关闭标记（JOB-0001）", said)
        self.assertNotIn("表 lib.shelf_cache", said)

    def test_tasks_of_one_name_may_become_one_document(self):
        """Two libraries run a task of the same name: listed as a candidate, merged by decision, split again when one goes."""
        inv = self.inventory()
        for t, place in zip(inv["tasks"], ("main", "branch")):
            t.update(dispatch={}, unit=place, code="remind")
        inv["evidence"].append({"id": "E-3", "source": "app", "path": "src/ShelfSync.java", "symbol": "ShelfSync#sync", "lines": "3-6", "hash": self.hash("app", "src/ShelfSync.java", "3-6"), "kind": "代码", "proves": "另一套实现"})
        inv["tasks"][1].update(entry="ShelfSync#sync", entry_path="src/ShelfSync.java", evidence=["E-3", "E-2"])
        self.save(inv)
        self.check(0)
        state, listed = self.sem / "_state", self.publish()
        tool = lambda *args, code=0: run(SEM / "progress.py", *args, "--state", state, code=code)
        self.assertIn("要不要合并：JOB-0001、JOB-0002", tool("init", "--model", "Demo", "--list", listed))
        self.assertIn("remind 或 remind_main", tool("start", "JOB-0001"))
        tool("merge", "JOB-0002", "--into", "JOB-0001")
        self.assertNotIn("JOB-0002", tool("next"))
        self.assertIn("已并入 JOB-0001", tool("start", "JOB-0002", code=1))
        self.assertNotIn("要不要合并", tool("init", "--list", listed))

        data, fp = self.listed(listed)
        doc = self.task_doc().replace("sync_shelfJob", "remind")
        alone = self.record(fp, data["sources"][0]["snapshot"]).replace("code: sync_shelfJob", "code: remind")
        done = ("done", "JOB-0001", "--repos", *self.repos)
        self.write_unit(doc, alone, "remind")
        self.assertIn("merged 与登记的合并不一致，应为 JOB-0002", tool(*done, code=1))
        both = alone.replace("unit_type: job\n", "unit_type: job\nmerged: {JOB-0002: 'ShelfSync#sync'}\n")
        self.write_unit(doc, both, "remind")
        said = tool(*done, code=1)
        self.assertIn("每套实现写一条处理路径", said)
        self.assertIn("说明：同名", said)
        both = self.by_path(both, "总馆", "分馆")
        doc = doc.replace('"说明：规则', '"说明：同名任务有两套实现，差异见 3.1",\n "说明：规则')
        self.write_unit(doc, both, "remind")
        tool(*done)
        self.assertIn("list_ref: [JOB-0001, JOB-0002]", (self.root / "out/Demo/Job/remind.md").read_text(encoding="utf-8"))
        run(SEM / "build_index.py", "--out", self.sem)
        self.assertIn("| JOB-0001、JOB-0002 | remind |", (self.sem / "index.md").read_text(encoding="utf-8"))
        tool("reset", "JOB-0002")  # they turn out to do different things
        self.assertEqual({l.split("\t")[0] for l in tool("next").splitlines()}, {"JOB-0001", "JOB-0002"})

    def test_task_codes(self):
        from progress import codes_for
        self.assertEqual(codes_for("lib:sync:arg=001"), ["sync_001", "sync"])
        self.assertEqual(codes_for("lib:com.demo.OverdueJob#run"), ["OverdueJob_run"])
        self.assertEqual(codes_for("lib:sync:arg=001:main"), ["sync_001", "sync_001_main", "sync"])

    def by_path(self, record, *paths):
        """Every question that must be answered, answered once for each path."""
        record = record.replace("route_vs_list: 一致", f"route_vs_list: 一致\npaths: [{', '.join(paths)}]")
        for code in ("SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "IS-ENTRY", "IS-SILENT", "IS-STALL", "IS-MIDWAY", "RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"):
            line = next(l for l in record.splitlines() if l.startswith(f"| {code} |"))
            record = record.replace(line, "\n".join(line.replace(f"| {code} |", f"| {code}-{n} |").replace("| 未发现 | 归 |", f"| {p}：没有 | 归 |") for n, p in enumerate(paths, 1)))
        return record

    def test_new_list_resets_only_changed_tasks(self):
        inv = self.inventory()
        self.save(inv)
        self.check(0)
        first = self.root / "one.md"
        shutil.copy(self.publish(), first)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", first)
        run(SEM / "progress.py", "add-shared", "table-x", "--type", "table", "--state", state)
        pf = state / "progress.yaml"
        data = yaml.safe_load(pf.read_text(encoding="utf-8"))
        for u in data["units"].values():
            u["status"] = "完成"
        pf.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        inv["tasks"][0]["target"] = "otherTarget"
        inv["tasks"].pop()
        inv["findings"][0]["refs"] = ["JOB-0001"]
        self.save(inv)
        self.check(0)
        self.assertIn("JOB-0002 上一版有、这次没有", run(INV / "inventory.py", "publish", "--out", self.inv, code=1))
        inv["retired"] = [{"id": "JOB-0002", "reason": "代码已删除"}]
        self.save(inv)
        self.check(0)
        listed, _ = self.listed()
        self.assertEqual([(o["id"], o["choice"]) for o in listed["objects"]], [("JOB-0001", "纳入"), ("JOB-0002", "排除")])
        self.assertEqual(listed["objects"][1]["note"], {"原因": "代码已删除"})
        self.listed()  # publishing again keeps the row
        self.assertEqual(run(SEM / "progress.py", "next", "--state", state), "")  # publishing alone changes nothing here
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.publish())
        units = yaml.safe_load(pf.read_text(encoding="utf-8"))["units"]
        self.assertEqual({k: v["status"] for k, v in units.items()}, {"JOB-0001": "待处理", "JOB-0002": "已移出", "table-x": "完成"})

    def test_job_md_format(self):
        self.save(self.inventory())
        self.check(0)
        text = self.publish().read_text(encoding="utf-8")
        self.assertIn("| 发现对账 | 原始命中 4 = 候选 2 + 去重合并 0 + 无效剔除 2（", text)
        self.assertIn("| 对象统计 | 候选 2 = 纳入 2 + 排除 0 + 待定 0 |", text)
        self.assertIn("| JOB-0001 | Job | shelfJob | library | library:sync:arg=shelfJob | S01@deploy/jobs.yaml#jobs；S01@src/SyncEntry.java#SyncEntry#run | 纳入 | 用途=技术支撑；触发方式=按时间（已核实）；名称来源=只有技术名；", text)
        self.assertIn("| Q1 | S03 | 能否取得调度平台的任务清单导出 | 待处理 |", text)

    def test_configured_name_and_reference_job(self):
        inv = self.inventory()
        inv["tasks"][0].update(code="sync-shelf", other_codes=["sync-shelf-2"], name="同步书架")
        inv["tasks"][1].update(timing="被其他流程引用触发", plans=[], situation="由关账流程调用")
        self.save(inv)
        self.check(0)
        a, b = self.listed()[0]["objects"]
        self.assertEqual((a["key"], a["note"]["其他任务名"], a["entry"]), ("library:sync-shelf", "sync-shelf-2", "SyncEntry#run"))
        self.assertNotIn("名称来源", a["note"])
        self.assertEqual((b["choice"], b["note"]["触发方式"], b["timing"]), ("纳入", "被引用（REF）", "被其他流程引用触发"))
        del inv["evidence"][1]["symbol"]
        self.save(inv)
        self.assertIn("须用 symbol 写配置项键", self.check(1))

    def test_listed_but_not_in_code_is_pending(self):
        inv = self.inventory()
        inv["materials"] = [{"id": "MAT-1", "kind": "平台任务清单", "location": "x", "exported_at": "2026-01-01"}]
        inv["code_only"] = [{"task": "JOB-0002", "whereabouts": "暂不能判断"}]
        inv["reconcile"] = [{"id": "CMP-1", "material": "MAT-1", "row": 30, "item": "第 30 行 旧任务 /library/cb/old|x", "refs": [], "verdict": "文档提及，代码待匹配", "reason": "搜不到"},
                            {"id": "CMP-2", "material": "MAT-1", "row": 31, "name": "书架", "item": "第 31 行 书架", "refs": ["JOB-0001"], "verdict": "已对应", "reason": "一致"}]
        self.save(inv)
        self.assertIn("须登记为待定对象", self.check(2))
        run(INV / "inventory.py", "add-pending", "--out", self.inv, "--searched", "已在 app、common 两个仓搜索 old，没有命中")
        self.check(0)
        text = self.publish().read_text(encoding="utf-8")
        self.assertIn("去重合并 1 +", text)
        self.assertIn("cb/old\\|x", text)  # a bar inside a cell never splits the row
        listed, _ = self.listed(self.inv / "Job.md")
        o = listed["objects"][2]
        self.assertEqual((o["id"], o["choice"], o["evidence"][0]["path"]), ("JOB-0003", "待定", "第 30 行"))
        self.assertEqual((o["note"]["implStatus"], o["note"]["待决问题"]), ("待补充", "Q1"))
        self.assertIn("平台任务清单 MAT-1 第 30 行登记为", o["note"]["情况"])
        self.assertIn("已在 app、common 两个仓搜索 old", o["note"]["情况"])
        self.assertEqual(listed["questions"][0]["关联对象或检查项"], "JOB-0003")
        state = self.sem / "_state"
        self.assertIn("待定 1 个", run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md"))
        self.assertNotIn("JOB-0003", run(SEM / "progress.py", "next", "--state", state))

    def test_rows_are_numbered_as_a_spreadsheet_shows_them(self):
        rows = contract.table_records('名称\t说明\n甲\t"两\n行"\n\n乙\t\n')
        self.assertEqual([(r["row"], r["cells"]["名称"]) for r in rows], [(2, "甲"), (4, "乙")])

    def test_newer_platform_list_renumbers_the_rows(self):
        inv = self.inventory()
        inv["materials"] = [{"id": "MAT-1", "kind": "平台任务清单", "location": "p.txt", "exported_at": "2026-01-01"}]
        inv["tasks"][0].update(register="CorpTask.shelfSync", dispatch={}, plans=[{**inv["tasks"][0]["plans"][0]}])
        self.save(inv)
        listing = self.root / "p.txt"
        load = lambda: run(INV / "inventory.py", "import-platform", "--out", self.inv, "--csv", listing, "--material", "MAT-1", "--url-col", "地址", "--name-col", "名称")
        stored = lambda: yaml.safe_load((self.inv / "_state/inventory.yaml").read_text(encoding="utf-8"))
        shelf, book = "书架同步\t/library/cb/shelfSync\n", "图书同步\t/library/cb/bookSync\n"
        listing.write_text("名称\t地址\n" + shelf.replace("/library", "/LIB-old") + book, encoding="utf-8")
        load()
        first, second = stored()["reconcile"]
        self.assertEqual((first["verdict"], first["row"], second["row"]), (None, 2, 3))
        self.assertIn("只有应用名写法不同", first["reason"])  # the prefix of the registered name is no obstacle
        data = stored()
        data["reconcile"][1].update(verdict="文档提及，代码待匹配", refs=[])
        self.save(data)
        run(INV / "inventory.py", "add-pending", "--out", self.inv, "--searched", "搜过")
        listing.write_text("名称\t地址\n新增\tx/new\n" + shelf + book, encoding="utf-8")
        out = load()
        self.assertIn("自动对应 1 行", out)
        self.assertIn("不在这份文件中的旧记录", out)
        data = stored()
        self.assertEqual([r["row"] for r in data["reconcile"] if not r.get("gone")], [4, 2, 3])
        self.assertEqual(data["pending"][0]["at"][0]["locator"], "第 4 行")
        self.assertIn("MAT-1 第 4 行登记为", data["pending"][0]["situation"])
        self.assertIn("已不在最近导入的文件中", self.check(2))

    def test_full_inventory_does_not_take_a_list_kept_by_people(self):
        inv = self.inventory()
        inv["materials"] = [{"id": "MAT-1", "kind": "人工清单", "location": "people.txt"}]
        self.save(inv)
        self.assertIn("不用于对账", self.check(2))

    def test_ways_of_writing_an_entry(self):
        from lookup import read_entry, read_url
        for cell, want in (("com.demo.lib.LentTask#run", {"完整类名": ["com.demo.lib.LentTask"], "类名": ["LentTask"]}), ("LentTask", {"类名": ["LentTask"]}), ("LentTask.java", {"类名": ["LentTask"]}),
                           ("LIB_PKG.CREATE_BILLS\n", {"过程名": ["LIB_PKG.CREATE_BILLS"]}), ("PROCEDURE CREATE_BILLS_P(PI_A IN VARCHAR2, PI_B IN NUMBER) IS", {"过程名": ["CREATE_BILLS_P"]}),
                           ("{call lib_pkg.create_bills(?)}", {"过程名": ["lib_pkg.create_bills"]}),
                           ("public void remindAll()", {"方法名": ["remindAll"]}), ("lentService.remindAll();", {"注册名": ["lentService"], "方法名": ["remindAll"]}),
                           ("lentSync", {"注册名": ["lentSync"]}), ("LentTask\nBookTask", {"类名": ["LentTask", "BookTask"]}), ("无", {}), ("", {})):
            names, unread = read_entry(cell)
            self.assertEqual((dict(names), unread), (want, []), cell)
        self.assertEqual(read_entry("LentTask -> run")[1], ["LentTask -> run"])
        self.assertEqual(read_url("http://x/LIB/cb/CorpTask.lentSync?taskId=007"), ({"注册名": ["lentSync"]}, {"taskId": "007"}))
        self.assertEqual(read_url("com.demo.lib.LentTask")[0]["完整类名"], ["com.demo.lib.LentTask"])
        self.assertEqual(read_url("无")[0], {})

    def workspace(self):
        """Three repositories side by side and a list kept by people that says nothing about which is which."""
        files = {"ws/lent/src/com/demo/lent/LentTask.java": "package com.demo.lent;\npublic class LentTask {\n  void run() { dao.call(\"lib_pkg.create_bills\"); }\n}\n",
                 "ws/lent/src/com/demo/lent/CleanTask.java": "package com.demo.lent;\nclass CleanTask {\n  void run() {}\n}\n",
                 "ws/lent/src/com/demo/lent/OldRemindTask.java": "package com.demo.lent;\nclass OldRemindTask {}\n",
                 "ws/shelf/src/com/demo/shelf/CleanTask.java": "package com.demo.shelf;\nclass CleanTask {\n  void run() {}\n}\n",
                 "ws/shelf/src/com/demo/shelf/Dispatch.java": "package com.demo.shelf;\nclass Dispatch {\n  @CorpTimed(\"callShelf\")\n  void run(String taskId) {}\n}\n",
                 "ws/shelf/src/com/demo/shelf/ExtraTask.java": "package com.demo.shelf;\nclass ExtraTask {}\n"}
        for name, text in files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        for repo in ("ws/lent", "ws/shelf"):
            self.commit(repo, "init")
        (self.root / "ws/lent/src/com/demo/lent/OldRemindTask.java").unlink()
        self.commit("ws/lent", "drop")
        self.found = self.root / "ws/metagraph/people" / contract.INVENTORY
        self.people = self.root / "people.txt"
        self.people.write_text("名称\t地址\t单元\t代码入口\t负责人\t功能详情\n"
                               "外借到期\tx/lentTask\tlent\tcom.demo.lent.LentTask#run\t张三\t\"很长，\n两行\"\n"
                               "\n"
                               "书架清理\tx/clean\tshelf\tCleanTask\t张三\t秘密\n"
                               "生成账单\tx/callShelf?taskId=7\tshelf\tLIB_PKG.CREATE_BILLS\t张三\t\n"
                               "分发八号\tx/callShelf?taskId=8\tshelf\t\t张三\t\n"
                               "到期提醒\t\tremind\tOldRemindTask\t张三\t\n"
                               "没有入口\t无\t\t\t张三\t\n"
                               "怪写法\t\t\tLentTask -> run\t张三\t\n"
                               "旧账单\tx/callShelf?taskId=9\tshelf\tLIB_PKG.DROP_BILLS\t张三\t\n", encoding="utf-8")
        return ("--out", self.found, "--repos", self.root / "ws", "--csv", self.people, "--entry-col", "代码入口", "--url-col", "地址", "--name-col", "名称", "--unit-col", "单元")

    def test_list_kept_by_people_is_looked_up_row_by_row(self):
        args = self.workspace()
        out = run(INV / "lookup.py", *args)
        self.assertIn("代码仓 2 个：lent、shelf", out)
        self.assertIn("工作区里没有痕迹的部署单元：remind", out)
        state = self.found / "_state"
        rows = {r["name"]: r for r in yaml.safe_load((state / "lookup.yaml").read_text(encoding="utf-8"))["rows"]}
        self.assertEqual([r["row"] for r in rows.values()], [2, 4, 5, 6, 7, 8, 9, 10])  # as a spreadsheet shows them
        self.assertEqual((rows["外借到期"]["candidates"][0]["step"], rows["外借到期"]["candidates"][0]["repo"]), ("完整类名", "lent"))
        self.assertEqual({c["repo"] for c in rows["书架清理"]["candidates"]}, {"lent", "shelf"})
        self.assertEqual([(c["step"], c["repo"], c["from"]) for c in rows["生成账单"]["candidates"]], [("过程名", "lent", "代码入口"), ("注册名", "shelf", "URL")])
        self.assertTrue(rows["生成账单"]["differ"])
        self.assertEqual({n: r["result"] for n, r in rows.items() if r["result"]}, {"到期提醒": "查不到", "没有入口": "没有可查的入口", "怪写法": "写法不认识"})
        self.assertIn("lent:src/com/demo/lent/OldRemindTask.java", rows["到期提醒"]["deleted"][0])
        self.assertNotIn("张三", (state / "lookup.yaml").read_text(encoding="utf-8"))
        self.assertNotIn("秘密", (state / "lookup.yaml").read_text(encoding="utf-8"))

        file = state / "inventory.yaml"
        stored = lambda: yaml.safe_load(file.read_text(encoding="utf-8"))
        def save(data):
            file.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        tool = lambda cmd, code=0: run(INV / "inventory.py", cmd, "--out", self.found, code=code)
        self.assertIn("没有结果，有 1 处候选待核实", tool("check", 2))
        self.assertIn("没有发布", tool("publish", 1))
        data = stored()
        path = {"lent": "src/com/demo/lent/LentTask.java", "shelf": "src/com/demo/shelf/CleanTask.java", "call": "src/com/demo/shelf/Dispatch.java"}
        def task(i, name, repo, file, entry, **more):
            return {"id": i, "name": name, "app": repo, "repo": repo, "entry": entry, "entry_path": path[file], "target": entry, "route": "直接处理", "purpose": "业务",
                    "timing": "触发方式未知", "situation": "仓内没有时间声明", "evidence": [f"E-{file}"], **more}
        data["tasks"] = [task("JOB-0001", "外借到期", "lent", "lent", "LentTask#run"), task("JOB-0002", "书架清理", "shelf", "shelf", "CleanTask#run"),
                         task("JOB-0003", "生成账单", "shelf", "call", "Dispatch#run", dispatch={"taskId": "7"}, param_role="已核实", situation="缺过程 lib_pkg.create_bills 的源码；仓内没有时间声明")]
        data["evidence"] = [{"id": f"E-{k}", "source": "lent" if k == "lent" else "shelf", "path": p, "kind": "代码", "proves": "入口", "hash": self.hash("ws/" + ("lent" if k == "lent" else "shelf"), p)} for k, p in path.items()]
        said = {"外借到期": ("找到", ["JOB-0001"], ""), "书架清理": ("找到", ["JOB-0002"], "部署单元是 shelf"), "生成账单": ("找到调用处，缺过程源码", ["JOB-0003"], ""), "分发八号": ("只找到分发入口", [], ""), "旧账单": ("只找到分发入口", [], "按 taskId 9 查不到处理程序")}
        for r in data["lookup"]:
            if r["name"] in said:
                r["result"], r["refs"], r["reason"] = said[r["name"]]
        save(data)
        tool("add-pending")
        self.assertIn("在 reason 写明找到哪个分发入口", tool("check", 2))
        data = stored()
        next(r for r in data["lookup"] if r["name"] == "分发八号")["reason"] = "入口是 Dispatch，按 taskId 8 查不到处理程序"
        save(data)
        tool("add-pending")
        self.assertIn("每行都有结果", tool("check"))
        tool("publish")
        text = (self.found / "Job.md").read_text(encoding="utf-8")
        listed, notes = contract.parse_job_md(text)
        self.assertEqual(notes, [])
        self.assertIn("按人工清单查找（people.txt，8 行），不是全部任务", text)
        self.assertNotIn("调度平台任务清单", text)
        by = {o["name"]: o for o in listed["objects"]}
        self.assertEqual([o["choice"] for o in listed["objects"]], ["纳入"] * 3 + ["待定"] * 5)
        self.assertEqual((by["外借到期"]["evidence"][-1], by["外借到期"]["entry"]), ({"source": "MAT-001", "path": "第 2 行", "anchor": ""}, "LentTask#run"))
        self.assertEqual(by["生成账单"]["note"]["查找结果"], "找到调用处，缺过程源码")
        why = by["到期提醒"]["note"]["情况"]
        for x in ("结果：查不到", "在 2 个代码仓中查过：类名 OldRemindTask（0 处）", "部署单元 remind 在工作区里没有痕迹", "历史中有同名文件"):
            self.assertIn(x, why)
        why = by["旧账单"]["note"]["情况"]
        self.assertIn("代码入口没有找到，只有 URL 对得上", why)
        self.assertIn("过程名没有查提交历史", why)  # never said to be absent from a history nobody looked at
        detail = (self.found / "inventory.md").read_text(encoding="utf-8")
        self.assertIn("按人工清单查找，不是全部任务", detail)
        self.assertIn("不认识的写法：LentTask -> run", detail)
        self.assertNotIn("ExtraTask", text + detail)

        # the extraction side takes the workspace as it is and mines only what was found
        sem = self.found.parent / contract.EXTRACT
        self.assertIn("不抽取：待定 5 个", run(SEM / "progress.py", "init", "--state", sem / "_state", "--model", "Demo", "--list", self.found / "Job.md", "--repos", self.root / "ws"))
        self.assertEqual(run(SEM / "progress.py", "next", "--state", sem / "_state").count("JOB-"), 3)

        # a task that no row asks for, and a task placed where the row does not point
        data = stored()
        data["tasks"].append(task("JOB-0009", "另一个", "shelf", "shelf", "CleanTask#other"))
        data["tasks"][0].update(repo="shelf", entry_path=path["shelf"], evidence=["E-shelf"])
        save(data)
        out = tool("check", 2)
        self.assertIn("JOB-0009 没有对应清单中的任何一行", out)
        self.assertIn("都不在这一行的候选中", out)

    def test_looking_up_again_keeps_what_was_judged(self):
        args = self.workspace()
        run(INV / "lookup.py", *args)
        file = self.found / "_state/inventory.yaml"
        stored = lambda: {r["name"]: r for r in yaml.safe_load(file.read_text(encoding="utf-8"))["lookup"]}
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        data["lookup"][0].update(result="找到", refs=["JOB-0001"])
        file.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        text = self.people.read_text(encoding="utf-8")
        self.people.write_text(text.replace("\n外借到期", "\n新的一行\t\t\tCleanTask\t\t\n外借到期", 1).replace("怪写法", "改了名"), encoding="utf-8")
        old = self.root / "ws/remind/src/OldRemindTask.java"
        old.parent.mkdir(parents=True)
        old.write_text("class OldRemindTask {}\n", encoding="utf-8")
        self.commit("ws/remind", "init")
        out = run(INV / "lookup.py", *args)
        self.assertIn("清单中已经没有的旧记录：\n  第 9 行 怪写法", out)
        now = stored()
        self.assertEqual((now["外借到期"]["row"], now["外借到期"]["result"], now["外借到期"]["refs"]), (3, "找到", ["JOB-0001"]))
        self.assertIsNone(now["到期提醒"]["result"])  # the missing repository has arrived

        self.assertIn("已用于按人工清单查找", run(INV / "scan.py", "--out", self.found, "--repos", self.root / "ws", code=1))
        (self.root / "ws/shelf/src/com/demo/shelf/Dispatch.java").write_text("class Dispatch {}\n", encoding="utf-8")
        self.assertIn("shelf：", run(INV / "lookup.py", *args, code=1))
        self.assertIn("没有查 shelf", run(INV / "lookup.py", *args, "--exclude", "shelf", "--allow-source-change"))
        self.scan()
        self.assertIn("已用于全仓盘点", run(INV / "lookup.py", "--out", self.inv, *args[2:], code=1))

    def test_meanings_only_people_know_are_asked_once(self):
        check, record = self.prepared()
        row = "| Q-1 | 2.3.sync-shelf.说明 | 平台登记 | 间隔的单位 |\n"
        self.assertIn(row, record)
        doc = self.task_doc().replace('"说明：规则', '"关闭的意思：不知道何时关闭", "说明：规则')
        record = record.replace(row, row + "| Q-2 | 3.1.RULE_SHELF_OPEN | 业务含义 | 关闭的意思 |\n")
        self.write_unit(doc, record)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md")
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, "--repos", *self.repos)
        run(SEM / "build_index.py", "--out", self.sem)
        asked = (self.sem / "human-questions.csv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(asked, ["清单编号,任务名称,请确认,缺口与影响,用在哪里", "JOB-0001,书架缓存自动更新,关闭的意思,不知道何时关闭,3.1.RULE_SHELF_OPEN"])

    def test_old_note_about_the_list_changes_nothing(self):
        self.save(self.inventory())
        self.check(0)
        job_md, state = self.publish(), self.sem / "_state"
        text = job_md.read_text(encoding="utf-8")
        job_md.write_text(text.replace("用途=技术支撑；", "人工说明=S01@第 3 行（书架同步）；用途=技术支撑；"), encoding="utf-8")
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", job_md)
        job_md.write_text(text, encoding="utf-8")
        self.assertIn("需重做 0 个", run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", job_md))

    def test_edited_job_md_is_still_read(self):
        self.save(self.inventory())
        self.check(0)
        p = self.publish()
        good = p.read_text(encoding="utf-8")
        state = self.sem / "_state"
        row = next(l for l in good.splitlines() if l.startswith("| JOB-0002"))
        p.write_text(good.replace(row, row.replace("| 纳入 |", "| 排除 |")), encoding="utf-8")
        out = run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", p)
        self.assertIn("提醒：对象统计", out)
        self.assertNotIn("JOB-0002", run(SEM / "progress.py", "next", "--state", state))
        for bad, why in ((good.replace("| JOB-0002 | Job |", "| JOB-0001 | Job |"), "对象 ID重复"), (good.replace("| 选择 |", "| 选 |"), "表头"),
                         (good.replace(row, row.replace("bookJob |", "book|Job |", 1)), "列"), (good.replace(row, row.replace("S01@", "S09@")), "检查项已登记")):
            p.write_text(bad, encoding="utf-8")
            self.assertIn(why, run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", p, code=1))

    def test_task_document_follows_the_standard(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        good = {"doc": self.task_doc(), "record": self.record(fp, listed["sources"][0]["snapshot"])}
        from validate_doc import validate
        repos = contract.parse_repo_args(self.repos)

        def report(**changes):
            """changes: which file -> [(old, new), ...]"""
            text = dict(good)
            for which, pairs in changes.items():
                for old, new in pairs:
                    self.assertIn(old, text[which])
                    text[which] = text[which].replace(old, new)
            return validate(str(self.write_unit(text["doc"], text["record"])), repos)
        self.assertEqual(report()["errors"], [])

        rule = "书架没有关闭才更新缓存，已关闭的跳过。"
        in_doc = [
            ('["中文名称", "书架缓存自动更新"]', '["中文名称", "待核实"]', "中文名称必填"),
            ('["所属应用", "library"]', '["所属应用", "未知"]', "不写“未知”"),
            ('["标签", "无"]', '["标签", ""]', "缺少“内容”"),
            ('["标签", "无"], ', "", "basicRows 须依次为"),
            ('["标签", "无"]', '["标签", "待核实"]', "没有把这个位置记为待核实"),
            ('["装配开关", "见 3.3"]', '["装配开关", "开"]', "固定写“见 3.3”"),
            ('["状态", "已挖取（mined）"]', '["情况", "已挖取（mined）"]', "versionRows 须依次为"),
            ('"文档版本", "v1"', '"文档版本", "V1.0"', "文档版本写成"),
            ('"FIXED_RATE"', '"固定频率"', "类型只能是"),
            ('"true", "syncArg: shelfJob"', '"是", "syncArg: shelfJob"', "启用状态只能是"),
            ("syncArg: shelfJob", "other: shelfJob", "other 没有在 2.4 中定义"),
            ("`period: 60`", "无", "类型已知，须原样写出"),
            ('"String", "true"', '"String", "是"', "必填只能是"),
            ('"String", "true"', '"String"', "须为 8 列文字"),
            ('"logicKey"', '"content"', "不认识 content"),
            ('"logicKey"', '"content"', "缺少 logicKey"),
            ('"stepRows": [["1"', '"stepRows": [["2"', "从 1 连续递增"),
            ('跳过。", "1", "E-1"', '跳过。", "1、3", "E-1"', "生效步骤 3 不在 4.2 中"),
            ('跳过。", "1", "E-1"', '跳过。", "1", "附录 A#1"', "证据写证据编号"),
            ('跳过。", "1", "E-1"', '跳过。", "1", "E-9"', "证据 E-9 不在文件头"),
            ("类型=CONSTRAINT", "类型=约束", "类型只能是"),
            ("类型=CONSTRAINT", "类型=CALCULATION", "须附算例"),
            ("粒度=ENTITY；", "", "缺少“粒度”"),
            ("粒度=ENTITY；", "粒度=ENTITY；等级=高；", "“等级”不在标准中"),
            ("RULE_SHELF_OPEN：类型", "RULE_NONE：类型", "RULE_NONE 不在 3.1 中"),
            ("说明：规则的适用范围没有依据", "说明：其他", "没写适用范围"),
            ("读者看到最新信息", "〈说明结果〉", "没替换的模板占位"),
            ("PERIOD（周期任务）", "CRON", "任务类型只能是"),
            ("PERIOD（周期任务）", "REF（引用任务）", "与清单的触发方式"),
            ("LOGIC_SYNC_SHELF", "logic", "logicKey 写成大写编码"),
            # every chapter tells the same story, and an answer is an answer
            ("会不会自动重试：没有找到相关处理", "其他：略", "issueNote 缺少“会不会自动重试"),
            ('"不报错", "缓存不变"', '"缓存旧", "缓存不变"', "写明会不会报错"),
            ("能自己恢复\"]]", "重跑\"]]", "写明能不能自己恢复"),
            ('"缓存没有更新"', '"更新过程的源码不在仓内"', "资料缺口不是业务异常"),
            ("RULE_SHELF_OPEN；每个", "RULE_GONE；每个", "RULE_GONE 在文中被引用，但没有定义"),
            ('"更新缓存", "lib.shelf_cache"', '"更新缓存", "lib.other"', "lib.other 没有在 3.2 登记"),
            ('"更新缓存", "lib.shelf_cache"', '"更新缓存", "lib.other"', "lib.shelf_cache 在 5 中没有对应"),
            ('"书架缓存", ""', '"书架缓存", "读"', "参与方式应为“写”"),
            ('"lib.shelf_cache", "写"', '"lib.shelf_cache", "读写"', "参与方式只能是"),
            ('"lib.shelf_cache", "写"', '"lib.shelf_cache", "删"', "有删除操作"),
            ("删除：无。", "删除：清理缓存，不可恢复", "没有删除操作"),
            ("lib.shelf_cache", "LIB.shelf_cache", "表名统一用小写"),
            ("lib.shelf_cache", "object:ShelfCacheVO", "是程序里的类名"),
            ("缓存不变", "缓存不变 E-1", "有证据编号"),
            (rule, "具体条件取决于 DAO 实现。", "把问题推给了代码"),
            (rule, "具体查询条件待核实。", "把问题推给了代码"),
            # a rule reads as a business sentence and names what it is about
            (rule, "1. 书架没有关闭。", "须写成完整的句子"),
            (rule, "书架没有关闭（`closed`）。", "规则描述有代码写法"),
            (rule, "书架的 closed 为否。", "规则描述有代码写法“closed”"),
            (rule, "书架状态 = 0。", "规则描述有代码写法“=”"),
            (rule, "书架的 shelf_state 为 0。", "规则描述有代码写法“shelf_state”"),
            (rule, "书架状态为 0，含义待核实。", "规则描述不写“待核实”"),
            ("书架缓存（lib.shelf_cache）的", "书架（lib.shelf）的", "lib.shelf 没有在 3.2 登记"),
            ("书架缓存（lib.shelf_cache）的", "书架（lib.shelf_cache）的", "与 3.2“书架缓存”不一致"),
            ("的关闭标记（closed）", "的关闭标记", "须写成“名称（表名）的属性（字段）"),
            ("间隔的单位：不能", "别的问题：不能", "没有列在附录 B"),
            ("间隔的单位：不能", "别的问题：不能", "附录 B 的“别的问题”"),
        ]
        in_record = [
            ("2.1.中文名称；2.2；", "2.1.中文名称；", "“2.2”没有对应的事实"),
            ("| PRM-1 | 2.4.syncArg |", "| PRM-1 | 2.4.other |", "没有位置“2.4.other”"),
            ("| Q-1 | 2.3.sync-shelf.说明 |", "| Q-1 | 2.3.sync-shelf.启用状态 |", "没有列入第 2 节"),
            ("| 平台登记 | 间隔的单位 |", "| 平台登记 | 别的 |", "没有列在附录 B"),
            ("| 平台登记 | 间隔的单位 |", "| 没有读到 | 间隔的单位 |", "原因只能是"),
            ("| 平台登记 | 间隔的单位 |", "| 缺来源：app | 间隔的单位 |", "app 已经提供，不算缺来源"),
            ("| 平台登记 | 间隔的单位 |", "| 缺来源：app:src/ShelfSync.java | 间隔的单位 |", "就在提供的来源中"),
            ("| 平台登记 | 间隔的单位 |", "| 缺来源：platform | 间隔的单位 |", "须为“部分完成（缺来源）”"),
            ("| E-2 |\n| FLD-category", "| E-9 |\n| FLD-category", "证据 E-9 不在"),
            ("| B2 |", "| ZZ |", "缺少检查项：B2"),
            ("| SEL-EDGE |", "| ZZ |", "缺少必答项：SEL-EDGE"),
            ("| IS-MIDWAY |", "| ZZ |", "缺少必答项：IS-MIDWAY"),
            ("| RE-AUTO | 6.会不会自动重试 |", "| RE-AUTO | — |", "须写明在文档中的位置"),
            ("| RE-AUTO | 6.会不会自动重试 | 未发现 | 归 | 未发现 |", "| RE-AUTO | 6.会不会自动重试 | 未发现 | 归 | 待核实 |", "“待核实”只用于缺来源"),
            ("code: sync_shelfJob", "code: other", "code 与载体不一致"),
            ("；6.ISSUE_STALE", "", "“6.ISSUE_STALE”没有对应的事实"),
            # the ledger: nothing read may stay without a row, a meaning with a source, and a destination
            ("| 证据 | 类型 |", "| 证据 | 种类 |", "缺少代码登记表"),
            ("| E-1:4 | 条件 |", "| E-1:4 | 计算 |", "没有登记：E-1:4 条件 if (shelf.closed)"),
            ("| E-1:4 | 条件 |", "| E-1 | 条件 |", "写成“证据编号:行号”"),
            ("| E-1:4 | 条件 |", "| E-1:5 | 条件 |", "行号不在 E-1 的片段"),
            ("`if (shelf.closed)`", "`if (…)`", "不能用省略号"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| 猜的 | 3.1.RULE_SHELF_OPEN |", "含义来源写证据编号"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| E-9 | 3.1.RULE_SHELF_OPEN |", "含义来源 E-9 不在"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| 原文自明 | RULE_NONE |", "去向“RULE_NONE”不对"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| 原文自明 | 不是规则： |", "去向“不是规则：”不对"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| 原文自明 | 无关：测试 |", "不影响处理哪些数据和结果的写"),
            ("| 原文自明 | 3.1.RULE_SHELF_OPEN |", "| 原文自明 | 不是规则：测试理由 |", "RULE_SHELF_OPEN 在代码登记表中没有依据"),
            ("| 跳过关闭的书架 | 原文自明 | 3.1", "| 待核实：关闭指什么 | 待核实 | 3.1", "含义查不到时写"),
            ("| 跳过关闭的书架 | 原文自明 |", "| 待核实：间隔的单位 | 原文自明 |", "两列一致"),
            ("；终点：直接写缓存", "", "调用要写下落"),
            ("| 继续读：E-1 |", "| 继续读：E-8 |", "继续读须指向文件头中的一条证据"),
            ("| 继续读：E-1 |", "| 无关：测试 |", "没有写明谁调用它"),
            ("；终点：直接写缓存", "；缺来源：platform", "第 2 节没有对应的缺口"),
            ("；终点：直接写缓存", "；缺来源：app", "app 已经提供"),
            ("route_vs_list: 一致", "route_vs_list: 差不多", "route_vs_list 写"),
            ("- 分发\n", "- 转发\n", "route 写实际的派活方式"),
            ("| SEL-NULL | — | 未发现 | 归 | 未发现 | 查过全部追踪方法 |", "| SEL-NULL | — | 未发现 | 归 | 未发现 | 查过 SyncEntry.java |", "还缺 ShelfSync.java"),
            ("| B2 | x | 未发现 | 归 | 未发现 | 查过全部追踪方法 |", "| B2 | x | 未检查 | 归 | 不适用 | — |", "没有检查不是答案"),
            ("| 更新缓存 | 归 | 已核实 | E-2 |", "| 更新缓存 | 归 | 已核实 | E-1 |", "没有出现表名 lib.shelf_cache"),
            ("SyncEntry.run（", "OtherEntry.run（", "入口方法与清单的入口不一致"),
            ("SyncEntry.java:3）", "SyncEntry.java:30）", "没有对应的证据片段"),
            ("| 调用链最大深度 | 1 |", "| 调用链最大深度 | 5 |", "应为 1"),
            ("| 做什么 | 3.1 | 只说明处理逻辑 |\n", "", "3 到 6 行"),
            ("没有任务关系，", "", "写“没有任务关系”"),
            ("没有任务关系，查过全部追踪方法。", "| 关系类型 | 目标 | 用途与触发条件 | 依据定位 |\n|---|---|---|---|\n| READS | lib.x | 查询 | ShelfSync.java:4 |", "读写由数据操作得出"),
            ("kind: 代码", "kind: 平台导出", "kind 取值非法"),
            ("| CF-0 | 3.3.SHELF_MODE |", "| CF-0 | 3.3.SHELF_MODE；3.2.lib.shelf_cache.实体编码 |", "只能取自登记资料"),
        ]
        for which, cases in (("doc", in_doc), ("record", in_record)):
            for old, new, why in cases:
                with self.subTest(why):
                    self.assertIn(why, "\n".join(report(**{which: [(old, new)]})["errors"]))

        # a rule may stay open only when the source is really missing, never because the platform or the environment decides
        unsure = [("| 关闭的跳过 | 归 | 已核实 | E-1 |", "| 关闭的跳过 | 归 | 待核实 | E-1；缺说明 |"),
                  ("| 平台登记 | 间隔的单位 |\n", "| 平台登记 | 间隔的单位 |\n| Q-2 | 3.1.RULE_SHELF_OPEN | 环境取值 | 间隔的单位 |\n")]
        self.assertIn("写在代码里", "\n".join(report(record=unsure)["errors"]))
        unsure[1] = (unsure[1][0], unsure[1][1].replace("环境取值", "业务含义"))
        self.assertEqual(report(record=unsure)["errors"], [])
        unsure[1] = (unsure[1][0], unsure[1][1].replace("业务含义", "缺来源：platform"))
        self.assertEqual(report(record=unsure + [("status: 完成", "status: 部分完成（缺来源）")])["errors"], [])

        # a value whose meaning nobody knows: the rule keeps the value, the ledger and appendix B say what is missing
        unknown = [("| 跳过关闭的书架 | 原文自明 | 3.1", "| 待核实：间隔的单位 | 待核实 | 3.1"), ("| 平台登记 | 间隔的单位 |\n", "| 平台登记 | 间隔的单位 |\n| Q-2 | 3.1.RULE_SHELF_OPEN | 业务含义 | 间隔的单位 |\n")]
        self.assertEqual(report(record=unknown)["errors"], [])
        self.assertEqual(report(doc=[("书架缓存（lib.shelf_cache）的关闭标记（closed）", "无，判断的是任务参数")])["errors"], [])
        self.assertEqual(report(doc=[('"更新缓存", "lib.shelf_cache"', '"更新缓存", "3.2 全部实体"')])["errors"], [])
        basis = "`if (shelf.closed)` | 跳过关闭的书架 | 原文自明 |"
        noticed = "\n".join(report(record=[(basis, "s.open_flag = 1 | 开放标记为 1 | 原文自明：测试 |")])["warnings"])
        for want in ("字段 open_flag 没有出现在", "写了 closed，登记表的代码原文中没有", "像是只翻译了字段名和取值", "确认不是只翻译了字段名"):
            self.assertIn(want, noticed)

        # no plan in the repositories: every cell says so, one gap covers the row, and nothing is guessed
        row = '["sync-shelf", "FIXED_RATE", "`period: 60`", "每隔 60 启动，单位待核实", "应用配置 deploy/jobs.yaml", "true", "syncArg: shelfJob"]'
        blank = [(row, json.dumps(["待核实"] * 7, ensure_ascii=False))]
        moved = [("2.3.sync-shelf.说明", "2.3.待核实.说明"), ("| 2.3.sync-shelf | 间隔 60 | 抄 | 已核实 | E-1 |", "| 2.3.待核实 | 没有计划证据 | 归 | 待核实 | 缺平台登记 |"),
                 ("| Q-1 | 2.3.待核实.说明 |", "| Q-1 | 2.3.待核实.说明；2.3.待核实 |")]
        self.assertIn("2.3 不能整行待核实", "\n".join(report(doc=blank, record=moved)["errors"]))
        later = [("timing: 时间触发关系已核实", "timing: 可调度实现已核实，时间未知")]
        self.assertEqual(report(doc=blank, record=moved + later)["errors"], [])
        self.assertIn("没有计划证据时写一行", "\n".join(report(doc=[(row, "")])["errors"]))

        # a required value nobody can verify is recorded as a gap, and the task is only partly done
        lost, gap = [('["所属应用", "library"]', '["所属应用", "待核实"]')], [("2.3.sync-shelf.说明 | 单位", "2.3.sync-shelf.说明；2.1.所属应用 | 单位"), ("| Q-1 | 2.3.sync-shelf.说明 |", "| Q-1 | 2.3.sync-shelf.说明；2.1.所属应用 |")]
        self.assertIn("status 须为", "\n".join(report(doc=lost, record=gap)["errors"]))
        self.assertEqual(report(doc=lost, record=gap + [("status: 完成", "status: 部分完成（缺来源）")])["errors"], [])

        warned = "\n".join(report(doc=[('"FIXED_RATE"', '"CRON"'), ("让读者看到最新的书架信息", "调用 cachePut 写入 shelf_t"), ("逐个检查，", "释放书架锁，逐个检查，"), ("变为“Y 新”", "变为“Y 更新中”，由“旧”变为“N 旧”"),
                                       ('跳过。", "1", "E-1"', '跳过。", "1", "E-1"'), ("不能自己恢复；人工清理", "不能自己恢复；下次运行重新处理"), ('"没有默认值", "按', '"默认 10", "按'), ("逐个处理全部", "每 10 天处理全部")])["warnings"])
        for want in ("没有写时区", "cachePut", "有释放锁，没有加锁", "只有进入、没有离开", "状态“旧”须写出原值和含义", "写了不能自己恢复，又写", "把 10 写成固定值"):
            self.assertIn(want, warned)
        self.assertNotIn("syncArg", warned)  # parameter codes may appear in the text
        more = report(doc=[('"stepRows": [["1", "更新书架", "逐个检查，未关闭的更新缓存", "缓存由“N 旧”变为“Y 新”"]', '"stepRows": [["1", "更新书架", "逐个检查，未关闭的更新缓存", "无"], ["2", "收尾", "通知读者", "无"]')],
                      record=[("| OP-1 | ", "| OP-1 | 4.2.2；")])
        self.assertIn("步骤 2 没有规则生效", "\n".join(more["unanswered"]))

        # a chapter without content says so, and the evidence file says why
        doc = good["doc"].replace('[["SHELF_MODE", "没有默认值", "按模式更新", "缓存不更新，不报错", "E-1"]]', "[]")
        record = good["record"].replace("| CF-0 | 3.3.SHELF_MODE |", "| CF-0 | 2.4.syncArg |")
        self.assertIn("没有配置时", "\n".join(validate(str(self.write_unit(doc, record)), repos)["errors"]))
        record = record.replace("| SEL-TIME |", "| CF-1 | 3.3 | 未发现 | 归 | 未发现 | 查过入口和处理代码 |\n| SEL-TIME |")
        path = self.write_unit(doc, record)
        self.assertEqual(validate(str(path), repos)["errors"], [])
        made = path.parent.parent / "Job/sync_shelfJob.md"
        self.assertIn("### 3.3 装配开关与配置\n\n无。\n", made.read_text(encoding="utf-8"))

        # what readers get is rendered, never written by hand
        made.write_text(made.read_text(encoding="utf-8").replace("逐个检查", "检查"), encoding="utf-8")
        self.assertIn("与载体和证据文件不一致", "\n".join(validate(str(path), repos)["errors"]))
        wrong = self.write_unit(doc, record, "JOB-0001")
        self.assertIn("文件名须为 sync_shelfJob", "\n".join(validate(str(wrong), repos)["errors"]))
        (path.parent.parent / "evidence/sync_shelfJob.md").unlink()
        self.assertIn("缺少文件", validate(str(path), repos)["errors"][0])

    def test_database_snapshot_gives_procedure_sources_only(self):
        check, record = self.prepared()
        (self.root / "app/manifest.yaml").write_text("objects: []\n", encoding="utf-8")
        (self.root / "app/source").mkdir()
        self.assertIn("只能提供过程源码", "\n".join(check(self.task_doc(), record)["errors"]))

    def test_rendered_document(self):
        from standard import lint
        check, record = self.prepared()
        path = self.write_unit(self.task_doc(), record)
        made = path.parent.parent / "Job/sync_shelfJob.md"
        first = made.read_bytes()
        run(SEM / "render_job_v2.py", path)
        self.assertEqual(made.read_bytes(), first)
        text = first.decode()
        self.assertEqual(lint(first, made.name), [])
        for want in ("list_ref: JOB-0001\n", "missing: []\n", "| RULE_SHELF_OPEN | 关闭的书架不处理 | 书架没有关闭才更新缓存，已关闭的跳过。 | 1 | 附录 A#1 |", "- RULE_SHELF_OPEN：类型=CONSTRAINT；", "| lib.shelf_cache | 书架缓存 | 写 |",
                     "| 1 | 代码 | app\\src\\ShelfSync.java#L4 | `a \\| b` | 2.3 / 2.4 / 3.1 / 3.3 |", "| 2 | 代码 | app\\src\\ShelfSync.java#L5 | y | 2.1 / 2.2 / 3.2 / 4.1 / 5 / 6 |"):
            self.assertIn(want, text)
        self.assertNotIn("E-1", text)
        for old, new, why in (("## 5. 数据操作", "## 5. 操作", "8 章、9 小节"), ("| 1 | 更新书架 |", "| 3 | 更新书架 |", "从 1 连续递增"), ("| 1 | 附录 A#1 |", "| 4 | 附录 A#1 |", "生效步骤 4 不在"), ("附录 A#1 |", "附录 A#9 |", "附录 A 中有的编号"),
                              ("| 标签 | 无 |\n", "", "对账字段须依次为"), ("| 更新缓存 | lib.shelf_cache |", "| 更新缓存 | lib.b |", "只出现一处"), ("| 口径 | Job", "| 口径 | x | Job", "3 列，应为 2 列"), ("strategy: job.v2\n", "", "文件头须依次为"),
                              ("\n", "\r\n", "换行用 LF"), (" / 3.3 |", " 3.3 |", "支持章节写成")):
            with self.subTest(why):
                self.assertIn(old, text)
                self.assertIn(why, "\n".join(lint(text.replace(old, new).encode(), made.name)))
        self.assertIn("文件名须为", "\n".join(lint(first, "other.md")))

    def test_template_sample_follows_the_standard(self):
        from standard import TaskDoc, lint, render
        text = (SEM.parent / "references/doc-template.md").read_text(encoding="utf-8")
        p = self.root / "sendInvoice.json"
        p.write_text(text.split("```json\n")[1].split("\n```")[0], encoding="utf-8")
        task = TaskDoc(p)
        opened = {"2.1.英文名称", "2.1.标签", "2.3.send-invoice-north.说明", "3.3.lib.invoice.send.enabled.当前值", "3.3.lib.invoice.send.enabled.关闭的业务后果"}
        self.assertEqual(task.check(opened), ([], [], False))
        self.assertTrue(opened <= task.positions())
        self.assertTrue(all(accepted & task.positions() for _, accepted in task.need_evidence()))
        fm = {"evidence": [{"id": f"E-0{n}", "source": "library-app", "path": "src/A.java", "lines": f"{n}-9", "kind": "代码"} for n in (1, 2, 3)]}
        self.assertEqual(lint(render(task, fm, "", ["JOB-0001"]).encode(), "sendInvoice.md"), [])

    def test_code_size(self):
        p = self.root / "app/src/Size.java"
        p.write_text("class Size {\n  void a() {\n    // if (x) skip\n    if (x) log(\"if (y)\");\n\n    try { b(); } catch (Exception e) { throw e; }\n  }\n}\n", encoding="utf-8")
        method = "app:src/Size.java:2-7"
        out = run(SEM / "code_size.py", "--repos", f"app={self.root / 'app'}", "--methods", method, method)
        for want in ("| 扫描方法 | 1 |", "| 代码行 | 4 |", "| if / throw / catch | 1 / 1 / 1 |"):
            self.assertIn(want, out)
        self.assertIn("行号超出范围", run(SEM / "code_size.py", "--repos", f"app={self.root / 'app'}", "--methods", "app:src/Size.java:2-70", code=1))

    def prepared(self, *edits):
        """A validator over the invented system after changing ShelfSync.java; returns (validate, record text)."""
        source = self.root / "app/src/ShelfSync.java"
        text = source.read_text(encoding="utf-8")
        for old, new in edits:
            self.assertIn(old, text)
            text = text.replace(old, new)
        source.write_text(text, encoding="utf-8")
        if edits:
            self.commit("app", "edit")
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        from validate_doc import validate
        repos = contract.parse_repo_args(self.repos)
        return (lambda doc, record: validate(str(self.write_unit(doc, record)), repos)), self.record(fp, listed["sources"][0]["snapshot"])

    def test_query_conditions_need_a_destination(self):
        check, record = self.prepared(('cache.put("shelf_cache", shelf);', 'db.exec("update lib.shelf_cache set fresh = 1 where id in (select id from lib.other) and open = 1 and d <= sysdate and nvl(k, 0) = 0");'))
        put = '| E-2:5 | 调用 | `cache.put("shelf_cache", shelf)` |'
        call = record.replace(put, "| E-2:5 | 调用 | `db.exec(sql)` |")
        said = "\n".join(check(self.task_doc(), call)["errors"])
        for want in ("条件 open = 1", "条件 d <= sysdate", "计算 fresh = 1"):
            self.assertIn(f"没有登记：E-2:5 {want}", said)
        self.assertIn("用到表 lib.other，3.2 和 3.3 都没有登记", said)
        more = "".join(f"| E-2:5 | {k} | `{raw}` | 说明 | 原文自明：测试 | 不是规则：测试理由 |\n" for k, raw in (("条件", "id in (select id from lib.other)"), ("条件", "open = 1"), ("条件", "d <= sysdate"), ("条件", "nvl(k, 0) = 0"), ("计算", "fresh = 1")))
        report = check(self.task_doc(), call.replace("| E-3:3 |", more + "| E-3:3 |").replace("## 4 证据明细", "表 lib.other 只用于测试，不登记。\n\n## 4 证据明细"))
        self.assertEqual(report["errors"], [])
        said = "\n".join(report["unanswered"])
        self.assertIn("SEL-TIME 没有写到数据库时间", said)
        self.assertIn("nvl(k, 0)", said)

    def test_new_standard_redoes_only_what_it_changed(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        record = self.record(fp, listed["sources"][0]["snapshot"])
        repo = ("--repo", f"app={self.root / 'app'}")
        path = self.sem / "evidence/S2A-TASK-书架缓存自动更新-V1.0.md"
        old = record.replace("3.1.RULE_SHELF_OPEN", "RULE_SHELF_OPEN").replace("2.3.sync", "scheduling.sync").replace("3.2.lib", "relatedEntities.lib")  # as 1.x wrote positions

        def written_under(version):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(old.replace("run_id: r1", f"run_id: r1\n  standard_version: '{version}'"), encoding="utf-8")
            load = lambda *a: yaml.safe_load(re.sub(r"(?m)^注意：.*\n", "", run(SEM / "impact.py", *a)))  # run() joins both streams
            return load("standard", "--out", self.sem), load("reuse", "--doc", path, *repo)
        plan, reuse = written_under("V2")
        self.assertEqual(plan, {})
        plan, reuse = written_under("0.6")  # another layout and another source for plans; nothing else is judged again
        self.assertEqual(set(plan["JOB-0001"]["重做"]), {"SCH-1", "SCH-2", "A1", "F1"})
        self.assertIn("RL-1", reuse["reusable"])
        self.assertIn("SCH-1", reuse["redo"])
        plan, reuse = written_under("1.7")  # the version of the skill in the wrong place: still an old format, and no reason to stop
        self.assertEqual(set(plan["JOB-0001"]["重做"]), {"SCH-1", "SCH-2", "A1", "F1"})
        plan, reuse = written_under("0.4")  # wording and meanings only
        self.assertTrue(any("业务含义" in x for x in plan["JOB-0001"]["补查"]))
        self.assertIn("RL-1", reuse["reusable"])
        plan, reuse = written_under("0.3")  # reading to the end: rules, tables and failures are judged again
        self.assertTrue({"RL-1", "OP-1", "RE-AUTO"} <= set(plan["JOB-0001"]["重做"]))
        self.assertTrue(any("代码架构" in x for x in plan["JOB-0001"]["补查"]))
        self.assertIn("RL-1", reuse["redo"])
        self.assertIn("PRM-1", reuse["reusable"])

        # documents of 1.x wait beside the new ones and go to history when their unit is done again
        (self.sem / "jobs").mkdir()
        (self.sem / "jobs" / path.name).write_text("# 旧\n", encoding="utf-8")
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md")
        data = yaml.safe_load((state / "progress.yaml").read_text(encoding="utf-8"))
        data["units"]["JOB-0001"].update(status="完成", doc=f"jobs/{path.name}", codes={"任务": ["TASK_OLD"]})
        (state / "progress.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        run(SEM / "build_index.py", "--out", self.sem)
        self.assertIn("还没有转成 V2，没有列入：JOB-0001", (self.sem / "index.md").read_text(encoding="utf-8"))
        self.write_unit(self.task_doc(), record)
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, "--repos", *self.repos)
        self.assertFalse(path.exists())
        self.assertTrue((state / "history" / path.stem / "1.x/jobs" / path.name).exists())

        from standard import STANDARD_VERSION
        changes = yaml.safe_load((SEM.parent / "references/standard-changes.yaml").read_text(encoding="utf-8"))
        self.assertEqual(changes[-1]["version"], STANDARD_VERSION)
        self.assertLessEqual({c["kind"] for v in changes for c in v["changes"]}, {"写法", "换位置", "增加内容", "改变口径"})

    def test_entity_code_needs_a_registry(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        lists = self.root / "lists"
        lists.mkdir()
        (lists / "entities.csv").write_text("code,name,schema,table\nShelfCache,书架缓存,lib,shelf_cache\n", encoding="utf-8")
        from validate_doc import validate
        doc = self.task_doc()

        def record(at):
            head, _, body = self.record(fp, listed["sources"][0]["snapshot"])[4:].partition("---\n")
            fm = yaml.safe_load(head)
            fm["run"]["sources"]["lists"] = None
            fm["evidence"].append({"id": "E-4", "source": "lists", "path": "entities.csv", "kind": "登记资料", "hash": contract.content_hash((lists / "entities.csv").read_text(encoding="utf-8"))})
            body = body.replace("| SEL-TIME |", f"| ENT-1 | {at} | 实体编码 | 抄 | 已核实 | E-4 |\n| SEL-TIME |") + "| E-4 | 实体编码 | 清单 | ShelfCache |\n"
            return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body
        repos = contract.parse_repo_args([*self.repos, f"lists={lists}"])
        check = lambda at: "\n".join(validate(str(self.write_unit(doc, record(at))), repos)["errors"])
        self.assertEqual(check("3.2.lib.shelf_cache.实体编码"), "")
        self.assertIn("登记资料只能支持编码", check("4.2.1"))  # a list says nothing about behaviour

    def test_concept_check(self):
        questions = yaml.safe_load((SEM.parent / "references/concept-check.yaml").read_text(encoding="utf-8"))
        self.assertTrue(all(q["answer"] in q["options"] and q["why"] for q in questions))
        shown = run(SEM / "concept_check.py")
        self.assertFalse(any(q["why"] in shown for q in questions))
        right = [q["answer"] for q in questions]
        self.assertIn("全部正确", run(SEM / "concept_check.py", "--answers", *right))
        self.assertIn("第 1 题不对", run(SEM / "concept_check.py", "--answers", "A", *right[1:], code=1))

    def test_config_reads_must_be_registered(self):
        check, record = self.prepared(("if (shelf.closed)", 'if (lookup.find("SHELF_MODE").closed)'))
        record = record.replace("| 决定是否开放 | 归 | 已核实 | E-1 |", "| 决定是否开放 | 归 | 已核实 | E-2 |").replace("| E-1:4 | 条件 | `if (shelf.closed)` |", '| E-1:4 | 条件 | `if (lookup.find("SHELF_MODE").closed)` |')
        record = record.replace("| E-3:3 |", '| E-1:4 | 调用 | `lookup.find("SHELF_MODE")` | 读书架模式 | 原文自明 | 3.3.SHELF_MODE；终点：公共查询 |\n| E-3:3 |')
        report = check(self.task_doc(), record)
        self.assertEqual(report["errors"], [])
        kept = next(w for w in report["unanswered"] if "像是读取了配置" in w)
        answer = f"| 警告 | 保留理由 |\n|---|---|\n| {kept} | 测试 |\n\n"
        self.assertEqual(check(self.task_doc(), record.replace("## 4 证据明细", answer + "## 4 证据明细"))["unanswered"], [])  # kept for a stated reason
        record = record.replace("| SEL-TIME |", "| CF-1 | 3.3.SHELF_MODE | 决定是否开放 | 归 | 已核实 | E-1 |\n| SEL-TIME |")
        self.assertNotIn("像是读取了配置", "\n".join(check(self.task_doc(), record)["warnings"]))

    def test_answers_cover_every_path(self):
        check, record = self.prepared()
        said = "\n".join(check(self.task_doc(), record.replace("route_vs_list: 一致", "route_vs_list: 一致\npaths: [北区, 南区]"))["errors"])
        self.assertIn("必答项 SEL-TIME 没有回答处理路径“南区”", said)
        self.assertEqual(check(self.task_doc(), self.by_path(record, "北区", "南区"))["errors"], [])

    def test_everything_read_is_listed(self):
        """The shape of a missed review: settings with defaults, a batch loop inside a range loop, a failure that is only logged."""
        java = '''class Billing {
  public void bill(Vo vo) {
    int max = 90;
    max = getMax(vo, max);
    do {
      vo.setMax(max);
      do { more = batch(vo); } while (more);
      max = max - 10;
    } while (max > 0);
  }

  private boolean batch(Vo vo) {
    billDao.createBills(vo);
    try {
      // 明细合计与总额不一致的退回草稿
      billDao.backToDraft(vo.getIds());
      vo.setFlag(Constants.YES);  vo.setState(State.DRAFT.getCode());
      names.add(vo.getName().trim());
    } catch (Exception e) {
      LOG.error("failed", e);
    }
    submitService.submit(vo.getIds());
    return "Y".equals(vo.getMore());
  }
}
'''
        xml = '''<mapper>
  <select id="createBills" statementType="CALLABLE">{call lib_pkg.create_bills(#{max})}</select>
  <update id="backToDraft">
    update lib.bill set status = 1
    <where>
      status &lt;= 20 and nvl(kind, 'N') = 'N' and d between 1 and 5
      <if test="ids != null">and id in (select bill_id from lib.bill_line)</if>
    </where>
  </update>
  <insert id="add">insert into lib.bill_log (id, status) values (1, 20)</insert>
</mapper>
'''
        for name, text in (("Billing.java", java), ("BillDao.xml", xml)):
            (self.root / "app/src" / name).write_text(text, encoding="utf-8")
        ev = lambda i, path, symbol, lines: {"id": i, "source": "app", "path": f"src/{path}", "symbol": symbol, "lines": lines, "kind": "代码"}
        fm = {"entry": "Billing#bill", "run": {"sources": {"app": None}}, "evidence": [ev("E-1", "Billing.java", "Billing#bill", "3-4"), ev("E-2", "Billing.java", "Billing#batch", "12-23"), ev("E-3", "BillDao.xml", "backToDraft", "3-9")]}
        record = self.root / "record.md"
        head = "| 证据 | 类型 | 代码原文 | 业务含义 | 含义来源 | 去向 |\n|---|---|---|---|---|---|\n"

        def listed(*rows, code=1, evidence=None):
            body = "\n## 3 技术检查\n" + head + "".join(f"| {r} |\n" for r in rows)
            record.write_text("---\n" + yaml.safe_dump({**fm, **({"evidence": evidence} if evidence else {})}, allow_unicode=True) + "---" + body, encoding="utf-8")
            return run(SEM / "code_points.py", record, "--repos", f"app={self.root / 'app'}", "--skipped", code=code)
        out = listed()
        for want in ("| E-1:3 | 计算 | `int max = 90;`", "| E-1:4 | 调用 | `max = getMax(vo, max);`", "| E-1?:7 | 循环 | `while (more)`", "| E-1?:7 | 调用 | `do { more = batch(vo); } while (more);`",
                     "| E-1?:9 | 循环 | `while (max > 0)`", "| E-2:13 | 调用 |", "| E-2:15 | 注释 |", "| E-2:16 | 调用 |", "| E-2:17 | 计算 | `vo.setFlag(Constants.YES);`", "| E-2:17 | 计算 | `vo.setState(State.DRAFT.getCode());`", "| E-2:19 | 异常 | `catch (Exception e)`",
                     "| E-2:22 | 调用 |", "| E-3:4 | 计算 | `status = 1`", "| E-3:6 | 条件 | `status <= 20`", "| E-3:6 | 条件 | `nvl(kind, 'N') = 'N'`", "| E-3:6 | 条件 | `d between 1 and 5`",
                     "| E-3:7 | 条件 | `id in (select bill_id from lib.bill_line)`", "Billing.java:18 names.add", "没有写明谁调用它"):
            self.assertIn(want, out)
        self.assertNotIn("E-2:20", out)  # logging is not a step
        self.assertIn("包含 2 个方法", listed(evidence=[ev("E-1", "Billing.java", "Billing#bill", "2-24")]))

        # a row counts only when it quotes the line it is about, and a call in a loop that nothing catches is pointed out
        batch = "E-1:7 | 调用 | `more = batch(vo)` | 逐批开票 | 原文自明 | 继续读：E-2"
        whole = [ev("E-1", "Billing.java", "Billing#bill", "2-10"), *fm["evidence"][1:]]
        out = listed(batch, "E-1:9 | 循环 | `while (max > 0)` | 从最早的区间开始 | 原文自明 | 不是规则：循环逻辑", evidence=whole)
        self.assertNotIn("| E-1:9 |", out)
        self.assertIn("| E-1:7 | 循环 |", out)
        self.assertIn("E-1:7 的 batch 在循环中", out)
        self.assertIn("循环写成不是规则", out)
        fixed = lambda source: listed(f"E-3:4 | 计算 | `status = 1` | 改为草稿 | {source} | 状态")
        self.assertIn("写明它的含义出自哪里", fixed("原文自明"))
        self.assertIn("不能用这一行自己证明", fixed("E-3:4"))
        for source in ("E-2:15", "待核实"):
            self.assertNotIn("不能用这一行自己证明", fixed(source))

    def test_calls_do_not_end_where_code_is_at_hand(self):
        """The shape of a second review: calls called endings, a log table never opened, rows that say nothing."""
        java = '''class Billing extends BaseBilling {
  private IBillDao billDao;
  private MessageSender messageSender;
  private RepositoryService repositoryService;

  public void bill(Vo vo) {
    billDao.addLog(vo);
    this.approve(vo);
    messageSender.send(vo);
    repositoryService.createQuery(vo);
    max = billDao.findSetting(vo);
  }

  private void approve(Vo vo) {
    flow.start(vo);
  }
}
'''
        xml = '''<mapper>
  <insert id="addLog">insert into lib.bill_log (id) values (1)</insert>
  <select id="findSetting">select v from lib.setting where id in <foreach collection="list" item="i">#{i}</foreach></select>
</mapper>
'''
        for name, text in (("Billing.java", java), ("IBillDao.xml", xml), ("IBillDao.java", "interface IBillDao {\n  void addLog(Vo vo);\n  int findSetting(Vo vo);\n}\n")):
            (self.root / "app/src" / name).write_text(text, encoding="utf-8")
        ev = lambda i, path, symbol, lines: {"id": i, "source": "app", "path": f"src/{path}", "symbol": symbol, "lines": lines, "kind": "代码"}
        fm = {"entry": "Billing#bill", "run": {"sources": {"app": None}}, "evidence": [ev("E-1", "Billing.java", "Billing#bill", "6-12"), ev("E-2", "Billing.java", "Billing#approve", "14-16"),
                                                                                    ev("E-3", "IBillDao.xml", "addLog", "2-2"), ev("E-4", "IBillDao.xml", "findSetting", "3-3")]}
        record = self.root / "record.md"

        def listed(**to):
            calls = {"addLog": (7, "billDao.addLog(vo);"), "approve": (8, "this.approve(vo);"), "send": (9, "messageSender.send(vo);"), "createQuery": (10, "repositoryService.createQuery(vo);"), "findSetting": (11, "max = billDao.findSetting(vo);")}
            body = "\n## 3 技术检查\n| 证据 | 类型 | 代码原文 | 业务含义 | 含义来源 | 去向 |\n|---|---|---|---|---|---|\n"
            body += "".join(f"| E-1:{n} | 调用 | `{raw}` | 说明 | 原文自明 | {to.get(name, '终点：框架方法')} |\n" for name, (n, raw) in calls.items()) + to.get("extra", "")
            record.write_text("---\n" + yaml.safe_dump(fm, allow_unicode=True) + "---" + body, encoding="utf-8")
            return run(SEM / "code_points.py", record, "--repos", f"app={self.root / 'app'}", code=None)
        out = listed()
        self.assertIn("addlog 的代码在 src/IBillDao.xml，不是终点", out)
        self.assertIn("approve 的代码在 src/Billing.java，不是终点", out)
        self.assertIn("发送消息不是终点", out)
        self.assertNotIn("createquery 的代码", out)  # a library: nothing to open
        self.assertNotIn("<foreach", out)
        # a write cannot be waved away; a search that found no consumer says where it looked; reading a setting ends at the setting
        out = listed(addLog="无关：日志", approve="继续读：E-2", send="缺来源：消费者", findSetting="3.3.lib.max；终点：读取配置")
        self.assertIn("会写数据，不能写无关", out)
        self.assertIn("发送消息不是终点", out)
        self.assertNotIn("findsetting 的代码", out)
        out = listed(addLog="继续读：E-3", approve="继续读：E-2", send="缺来源：消费者，查过全部绑定配置", findSetting="继续读：E-4")
        for gone in ("不是终点", "不能写无关"):
            self.assertNotIn(gone, out)
        self.assertNotIn("不用登记", out)
        row = lambda n, kind, raw, to: f"| E-1:{n} | {kind} | `{raw}` | 说明 | 原文自明 | {to} |\n"
        out = listed(extra=row(6, "调用", "public void bill(Vo vo) {", "STEP_01") + row(12, "条件", "}", "STEP_01") + row(9, "计算", "vo", "不是规则：取值") + row(10, "条件", "反射得到的条件", "RULE_X"))
        said = next(l for l in out.splitlines() if "不用登记" in l)
        for raw in ("public void bill", "E-1:12 `}`", "E-1:9 `vo`"):
            self.assertIn(raw, said)
        self.assertNotIn("反射", said)  # what the script cannot see may be added when it leads somewhere

    def test_rule_text_covers_registered_conditions(self):
        check, record = self.prepared(("if (shelf.closed) return;", "if (shelf.closed || shelf.region == lent) return;"))
        row = "| E-1:4 | 条件 | `if (shelf.closed)` | 跳过关闭的书架 |"
        self.assertIn(row, record)
        record = record.replace(row, "| E-1:4 | 条件 | `if (shelf.closed \\|\\| shelf.region == lent)` | 跳过外借区域的图书 |")
        said = "\n".join(check(self.task_doc(), record)["unanswered"])
        self.assertIn("没有看到这些登记过的条件：E-1:4 跳过外借区域的图书", said)
        told = self.task_doc().replace("已关闭的跳过。", "已关闭的跳过，外借区域的图书也跳过。")
        self.assertNotIn("没有看到", "\n".join(check(told, record)["unanswered"]))

    def test_documents_without_a_validation_record_are_marked(self):
        check, record = self.prepared()
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.inv / "Job.md", "--repos", *self.repos)
        self.write_unit(self.task_doc(), record)
        run(SEM / "progress.py", "done", "JOB-0001", "--state", state, "--repos", *self.repos)
        index = lambda: (run(SEM / "build_index.py", "--out", self.sem), (self.sem / "index.md").read_text(encoding="utf-8"))[1]
        self.assertNotIn("没有通过校验的记录", index())
        formal, doc = self.root / "out/Demo/Job/sync_shelfJob.md", self.sem / "carriers/sync_shelfJob.json"
        said = formal.read_text(encoding="utf-8")
        formal.write_text(said + "补一句\n", encoding="utf-8")
        self.assertIn("JOB-0001（正式文档被手工改过）", index())
        formal.write_text(said, encoding="utf-8")
        doc.write_text(doc.read_text(encoding="utf-8").replace("读者看到最新的书架信息", "读者看到书架信息"), encoding="utf-8")
        self.assertIn("JOB-0001（校验后改过）", index())
        (self.sem / "evidence/sync_shelfJob.md").write_text(record, encoding="utf-8")  # put there by hand
        self.assertIn("JOB-0001（未经校验）", index())

    def test_route_that_differs_is_reported(self):
        self.save(self.inventory())
        self.check(0)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--model", "Demo", "--list", self.publish())
        listed, fp = self.listed(self.inv / "Job.md")
        self.write_unit(self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]).replace("route_vs_list: 一致", "route_vs_list: 不符：清单写直接处理，实际是分发"))
        done = ("done", "JOB-0001", "--state", state)
        self.assertIn("须用 --repos", run(SEM / "progress.py", *done, code=1))
        self.assertIn("派活方式与清单不符", run(SEM / "progress.py", *done, "--repos", *self.repos, code=1))
        run(SEM / "progress.py", "feedback", "--out", self.sem, "--kind", "粒度调整", "--at", "JOB-0001", "--text", "派活方式是分发", "--task", "JOB-0001")
        self.assertIn("完成", run(SEM / "progress.py", *done, "--repos", *self.repos))

    def test_shared_unit_keeps_its_own_format(self):
        head = {"unit_id": "table-x", "unit_type": "table", "names": {"业务名": "书架"}, "status": "完成",
                "run": {"run_id": "r1", "inventory_fingerprint": "f", "sources": {"app": "x"}},
                "evidence": [{"id": "E-1", "source": "app", "path": "a", "kind": "代码", "hash": "h"}]}
        body = ("## 1 概要\n存放书架。〔编号 SUM-1｜取法 归｜核实状态 已核实｜证据 E-1〕\n## 2 内容\n无\n## 3 被哪些任务引用\n无\n## 4 仍未核实的内容\n无\n"
                "## 5 依据区\n| 证据编号 | 支持什么 | 位置 | 关键原文 |\n|---|---|---|---|\n| E-1 | 用途 | a | b |\n")
        p = self.sem / "shared/table-x.md"
        p.parent.mkdir(parents=True)
        p.write_text("---\n" + yaml.safe_dump(head, allow_unicode=True) + "---\n" + body, encoding="utf-8")
        self.assertEqual(json.loads(run(SEM / "validate_doc.py", p))["errors"], [])


if __name__ == "__main__":
    unittest.main()
