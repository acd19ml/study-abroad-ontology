"""End-to-end checks for metagraph-job-inventory and metagraph-job-extract on an invented two-repo system.

Run: python -m unittest discover -s lab/skills/tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SKILLS = Path(__file__).resolve().parent.parent
INV, SEM = SKILLS / "metagraph-job-inventory" / "scripts", SKILLS / "metagraph-job-extract" / "scripts"

sys.path.insert(0, str(INV))
import contract  # noqa: E402

FILES = {
    "app/pom.xml": "<project xmlns='http://maven.apache.org/POM/4.0.0'><dependencies><!-- <dependency><artifactId>ghost</artifactId></dependency> -->"
                   "<dependency><groupId>demo.corp</groupId><artifactId>corp-timer</artifactId></dependency>"
                   "<dependency><groupId>org.quartz-scheduler</groupId><artifactId>quartz</artifactId></dependency></dependencies></project>",
    "app/deploy/jobs.yaml": "kind: DemoSchedule\njobs:\n- name: sync-shelf\n  period: 60\n  arg: shelfJob\n- name: sync-book\n  period: 60\n  arg: bookJob\n",
    "app/src/SyncEntry.java": "class SyncEntry {\n  @CorpTimed(\"sync\")\n  void run(String arg) { beans.get(arg).sync(); }\n}\n",
    "app/src/ShelfSync.java": "// 同步书架\nclass ShelfSync {\n  void sync() {\n    if (shelf.closed) return;\n    cache.put(shelf);\n  }\n}\n",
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
        self.inv, self.sem = self.root / "inv", self.root / "sem"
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
        """The task in the standard's own format: one YAML block, then one section per listed item."""
        data = {"code": "TASK_LIB_SYNC_SHELF", "name": "书架缓存自动更新", "description": "每隔 60 更新一次未关闭书架的缓存。", "applicationCode": "library", "category": "PERIOD",
                "scheduling": [{"scheduleKey": "sync-shelf", "scheduleType": "FIXED_RATE", "scheduleExpression": "period: 60",
                                "scheduleDescription": "每隔 60 启动，单位待确认", "configurationSource": "应用配置 deploy/jobs.yaml", "enabled": True,
                                "parameterBindings": {"syncArg": "shelfJob"}}],
                "parameters": [{"code": "syncArg", "name": "同步对象", "description": "决定同步哪类数据", "dataType": "String", "required": True}],
                "relatedEntities": [{"tableName": "lib.shelf_cache", "entityName": "书架缓存", "roles": ["TARGET", "RESULT"], "access": "WRITE", "description": "被更新的对象"}],
                "relatedConfigurations": [{"configKey": "SHELF_MODE", "configName": "书架模式", "configType": "LOOKUP", "valueRange": "未配置按开放处理",
                                           "description": "决定书架是否开放", "misconfigurationImpact": "缓存不更新"}],
                "processingLogic": {"logicKey": "LOGIC_LIB_SYNC_SHELF", "logicName": "更新书架缓存", "description": "逐个检查书架，未关闭的更新缓存。"},
                "dataOperations": [{"code": "OP_WRITE_CACHE", "name": "更新缓存", "tableName": "lib.shelf_cache", "action": "UPDATE", "description": "覆盖书架的缓存。"}],
                "potentialIssues": [{"problemKey": "ISSUE_STALE", "problemName": "缓存没有更新", "description": "已关闭的书架不再更新。"},
                                    {"problemKey": "ISSUE_LOST", "problemName": "缓存丢失", "description": "缓存被清空。"}]}
        item = lambda head, *names: f"## {head}\n" + "".join(f"\n**{n}**　说明{n}。\n" for n in names) + "\n"
        issue = ("现象", "发生条件", "错误码", "数据状态", "怎么处理")
        return ("# 一、结构化信息\n\n```yaml\n" + yaml.safe_dump(data, allow_unicode=True, sort_keys=False) + "```\n\n"
                "# 二、业务概述\n\n## 2.1 业务目的\n让读者看到最新的书架信息。\n\n## 2.2 触发与前提\n按计划执行。\n\n"
                "# 三、调度计划\n\n" + item("3.1 【sync-shelf】定时更新", "启动时间", "处理范围", "生效情况")
                + "# 四、任务参数\n\n" + item("4.1 【syncArg】同步对象", "作用", "取值", "不传时")
                + "# 五、关联实体与表\n\n" + item("5.1 【lib.shelf_cache】书架缓存", "在任务中的作用", "用到的数据", "与其他数据的关系")
                + "# 六、关联配置\n\n" + item("6.1 【SHELF_MODE】书架模式", "控制什么", "怎样匹配", "各取值的结果", "未配置或配错")
                + """# 七、数据处理范围
每次处理 syncArg 指定的书架。

# 九、详细业务处理逻辑

## 9.1 更新书架
逐个处理。

#### 【RULE_LIB_SHELF_OPEN】关闭的书架不处理

| 属性 | 内容 |
|---|---|
| 规则描述 | 只更新未关闭的书架 |
| 规则分类 | CONSTRAINT |

##### 规则内容

**适用条件**　每个书架。

**规则内容**　书架没有关闭。

**规则结果**　未关闭的更新缓存；已关闭的跳过。

##### 关联实体属性

| 实体编码 | 实体名称 | 属性编码 | 属性名称 | 属性类型 | 参与说明 |
|---|---|---|---|---|---|
|  | 书架 |  | 是否关闭（isClosed） | Boolean | 须为否 |

# 十、数据操作

""" + item("10.1 【OP_WRITE_CACHE】更新缓存", "实体与操作", "操作条件", "频次", "失败影响")
                + "# 十一、状态变化\n\n" + item("11.1 旧 → 新", "触发方", "触发条件", "生效时点", "后续影响")
                + "# 十二、特殊场景及异常处理\n\n" + item("12.1 【ISSUE_STALE】缓存没有更新", *issue) + item("12.2 【ISSUE_LOST】缓存丢失", *issue)
                + "# 十三、重跑与恢复\n" + "".join(f"\n## 13.{n} {x}\n没有找到相关处理。\n" for n, x in enumerate(("失败影响范围", "能否重新执行", "是否自动重试", "重复执行的影响"), 1))
                + "\n# 十四、执行结果及业务影响\n书架缓存被更新。\n")

    def record(self, fp, snap):
        tier1 = [f"{c}{i}" for c, n in (("A", 8), ("B", 6), ("C", 4), ("F", 4)) for i in range(1, n + 1)] + ["G1"]
        table = lambda *head: "| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n"
        line = lambda *cells: "| " + " | ".join(cells) + " |\n"
        none = lambda codes, at: "".join(line(i, at, "未发现", "归", "未发现", "查过入口") for i in codes)
        fm = {"unit_id": "JOB-0001", "unit_type": "job", "code": "TASK_LIB_SYNC_SHELF", "entry": "SyncEntry#run", "purpose": "技术支撑",
              "timing": "时间触发关系已核实", "in_use": "未确认", "status": "完成", "shared_units": [],
              "run": {"run_id": "r1", "inventory_fingerprint": fp, "skill_version": "0.9", "standard_version": "0.3", "model": "m", "sources": {"app": snap}},
              "evidence": [{"id": "E-1", "source": "app", "path": "src/ShelfSync.java", "symbol": "ShelfSync#sync", "lines": "4-4", "kind": "代码",
                            "hash": self.hash("app", "src/ShelfSync.java", "4-4")},
                           {"id": "E-2", "source": "app", "path": "src/ShelfSync.java", "symbol": "ShelfSync#sync", "lines": "5-5", "kind": "代码",
                            "hash": self.hash("app", "src/ShelfSync.java", "5-5")}]}
        facts = [("FLD-name", "name；description；2.1；2.2；第七章；第十四章；11.1", "更新书架缓存", "归", "已核实", "E-2"),
                 ("FLD-category", "category；relatedEntities.lib.shelf_cache；relatedConfigurations.SHELF_MODE；dataOperations.OP_WRITE_CACHE；potentialIssues.ISSUE_STALE；potentialIssues.ISSUE_LOST", "周期更新", "归", "已核实", "E-2"),
                 ("SCH-1", "scheduling.sync-shelf", "间隔 60", "抄", "已核实", "E-1"), ("SCH-2", "scheduling.sync-shelf.scheduleExpression", "单位", "归", "待核实", "缺平台说明"),
                 ("PRM-1", "parameters.syncArg", "同步哪类数据", "归", "已核实", "E-1"), ("RL-1", "RULE_LIB_SHELF_OPEN", "关闭的跳过", "归", "已核实", "E-1")]
        body = ("## 1 事实与依据\n" + table("编号", "位置", "内容", "取法", "核实状态", "证据") + "".join(line(*f) for f in facts)
                + none(("SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK", "IS-ENTRY", "IS-SILENT", "IS-STALL"), "—")
                + "".join(none((c,), f"13.{n}") for n, c in enumerate(("RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT"), 1))
                + "## 2 关系\n" + table("源任务", "关系", "目标", "条件", "适用计划", "依据位置", "证据")
                + line("TASK_LIB_SYNC_SHELF", "WRITES", "书架缓存", "未关闭", "全部", "步骤 9.1", "E-2")
                + "## 3 未核实与冲突\n" + table("编号", "位置", "缺什么", "不能给出的结论", "向哪里核对")
                + line("Q-1", "scheduling.sync-shelf.scheduleExpression", "平台说明", "实际间隔", "平台方")
                + "## 4 技术检查\n" + table("编号", "项", "内容", "取法", "核实状态", "证据")
                + none(tier1 + ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED"], "x")
                + "\n" + table("证据", "条件原文", "业务含义", "去向") + line("E-1", "shelf.closed", "跳过关闭的书架", "RULE_LIB_SHELF_OPEN")
                + "## 5 原始标识\n无\n## 6 证据明细\n" + table("证据编号", "支持什么", "位置", "关键原文")
                + line("E-1", "排除条件", "a", "`a \\| b`") + line("E-2", "动作", "b", "y"))
        return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body

    def write_unit(self, doc, record):
        path = self.sem / "jobs/JOB-0001.md"
        for p, text in ((path, doc), (self.sem / "evidence/JOB-0001.md", record)):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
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
        run(SEM / "progress.py", "init", "--state", self.sem / "_state", "--list", self.publish(), "--repos", *self.repos)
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
        run(SEM / "progress.py", "init", "--state", state, "--list", self.inv / "Job.md")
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
        run(SEM / "progress.py", "init", "--state", state, "--list", moved, *repo_args)
        self.assertEqual(run(SEM / "progress.py", "next", "--state", state).count("待处理"), 2)

        listed, fp = self.listed(moved)
        path = self.write_unit(self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]))
        rep = json.loads(run(SEM / "validate_doc.py", path, *repo_args))
        self.assertEqual((rep["errors"], rep["warnings"]), ([], []))
        run(SEM / "progress.py", "done", "JOB-0001", "--doc", path, "--state", state, *repo_args)
        run(SEM / "progress.py", "feedback", "--out", self.sem, "--kind", "漏检", "--at", "app:src/X.java", "--text", "还有一个入口")
        run(SEM / "build_index.py", "--out", self.sem)
        index = (self.sem / "index.md").read_text(encoding="utf-8")
        self.assertIn("| JOB-0001 | TASK_LIB_SYNC_SHELF | [书架缓存自动更新](jobs/JOB-0001.md) | library | 1 |", index)
        self.assertIn("TASK_LIB_SYNC_SHELF,WRITES,书架缓存,未关闭,全部,步骤 9.1,E-2", (self.sem / "relations.csv").read_text(encoding="utf-8"))
        self.assertIn("漏检 1 项", index)
        self.assertIn("1 张表的实体编码待匹配", index)
        self.assertIn("lib.shelf_cache,书架缓存,待匹配,TASK_LIB_SYNC_SHELF,JOB-0001,WRITE", (self.sem / "entities.csv").read_text(encoding="utf-8"))
        self.assertIn("调度平台任务清单（未执行）", index)  # never claims to be the full set without it

        # codes are what other systems refer to: a lost one is reported, a duplicate is refused
        renamed = [t.replace("RULE_LIB_SHELF_OPEN", "RULE_LIB_OTHER") for t in (self.task_doc(), self.record(fp, listed["sources"][0]["snapshot"]))]
        self.write_unit(*renamed)
        done = ("done", "JOB-0001", "--doc", path, "--state", state, *repo_args)
        self.assertIn("RULE_LIB_SHELF_OPEN", run(SEM / "progress.py", *done))
        pf = state / "progress.yaml"
        saved = pf.read_text(encoding="utf-8")
        data = yaml.safe_load(saved)
        data["units"]["JOB-0002"]["codes"] = {"任务": ["TASK_LIB_SYNC_SHELF"]}
        pf.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        self.assertIn("已被 JOB-0002 使用", run(SEM / "progress.py", *done, code=1))
        pf.write_text(saved, encoding="utf-8")

        # one line of evidence changes: only the conclusion that cites it must be redone
        p = self.root / "app/src/ShelfSync.java"
        p.write_text(p.read_text(encoding="utf-8").replace("cache.put(shelf)", "cache.put(shelf, 5)"), encoding="utf-8")
        self.commit("app", "change")
        new = subprocess.run(["git", "-C", str(self.root / "app"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        repo = f"app={self.root / 'app'}@{new}"
        self.assertIn("JOB-0001", run(SEM / "impact.py", "affected", "--out", self.sem, "--repo", repo))
        reuse = yaml.safe_load(run(SEM / "impact.py", "reuse", "--doc", self.sem / "evidence/JOB-0001.md", "--repo", repo))
        self.assertIn("RL-1", reuse["reusable"])
        self.assertIn("FLD-name", reuse["redo"])

    def test_new_list_resets_only_changed_tasks(self):
        inv = self.inventory()
        self.save(inv)
        self.check(0)
        first = self.root / "one.md"
        shutil.copy(self.publish(), first)
        state = self.sem / "_state"
        run(SEM / "progress.py", "init", "--state", state, "--list", first)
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
        run(SEM / "progress.py", "init", "--state", state, "--list", self.publish())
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
        inv["materials"] = [{"id": "MAT-1", "kind": "人工清单", "location": "x"}]
        inv["reconcile"] = [{"id": "CMP-1", "material": "MAT-1", "row": 30, "item": "第 30 行 旧任务 /library/cb/old|x", "refs": [], "verdict": "文档提及，代码待匹配", "reason": "搜不到"},
                            {"id": "CMP-2", "material": "MAT-1", "row": 31, "item": "第 31 行 书架", "refs": ["JOB-0001"], "verdict": "已对应", "reason": "一致"}]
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
        self.assertIn("人工清单 MAT-1 第 30 行登记为", o["note"]["情况"])
        self.assertIn("已在 app、common 两个仓搜索 old", o["note"]["情况"])
        self.assertEqual(listed["questions"][0]["关联对象或检查项"], "JOB-0003")
        state = self.sem / "_state"
        self.assertIn("待定 1 个", run(SEM / "progress.py", "init", "--state", state, "--list", self.inv / "Job.md"))
        self.assertNotIn("JOB-0003", run(SEM / "progress.py", "next", "--state", state))

    def test_edited_job_md_is_still_read(self):
        self.save(self.inventory())
        self.check(0)
        p = self.publish()
        good = p.read_text(encoding="utf-8")
        state = self.sem / "_state"
        row = next(l for l in good.splitlines() if l.startswith("| JOB-0002"))
        p.write_text(good.replace(row, row.replace("| 纳入 |", "| 排除 |")), encoding="utf-8")
        out = run(SEM / "progress.py", "init", "--state", state, "--list", p)
        self.assertIn("提醒：对象统计", out)
        self.assertNotIn("JOB-0002", run(SEM / "progress.py", "next", "--state", state))
        for bad, why in ((good.replace("| JOB-0002 | Job |", "| JOB-0001 | Job |"), "对象 ID重复"), (good.replace("| 选择 |", "| 选 |"), "表头"),
                         (good.replace(row, row.replace("bookJob |", "book|Job |", 1)), "列"), (good.replace(row, row.replace("S01@", "S09@")), "检查项已登记")):
            p.write_text(bad, encoding="utf-8")
            self.assertIn(why, run(SEM / "progress.py", "init", "--state", state, "--list", p, code=1))

    def test_task_document_follows_the_standard(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        good = {"doc": self.task_doc(), "record": self.record(fp, listed["sources"][0]["snapshot"])}
        sys.path.insert(0, str(SEM))
        self.addCleanup(sys.path.remove, str(SEM))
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

        in_doc = [
            ("name: 书架缓存自动更新\n", "", "name：必填"),
            ("applicationCode: library", "applicationCode: 未知", "不写“未知”"),
            ("applicationCode: library", "applicationCode: library\nowner: x", "标准中没有这个字段"),
            ("scheduleType: FIXED_RATE", "scheduleType: 固定频率", "scheduleType：只能是"),
            ("enabled: true", "enabled: 是", "须为true 或 false"),
            ("    syncArg: shelfJob", "    other: shelfJob", "other 没有在 parameters 中定义"),
            ("  dataType: String\n", "", "parameters.syncArg.dataType：必填"),
            ("# 十四、执行结果及业务影响\n书架缓存被更新。\n", "", "缺少“十四、"),
            ("# 七、数据处理范围", "# 七、处理范围", "一级标题不在模板中"),
            ("## 13.3 是否自动重试\n没有找到相关处理。\n", "## 13.3 是否自动重试\n", "“13.3 是否自动重试”没有内容"),
            ("# 九、详细", "# 八、业务处理流程图\n略\n\n# 九、详细", "没有 Mermaid 图"),
            ("## 9.1 更新书架", "## 9.2 更新书架", "从 9.1 连续排列"),
            ("| 规则分类 | CONSTRAINT |", "| 规则分类 | 约束 |", "“规则分类”只能是"),
            ("**规则结果**　未关闭的更新缓存；已关闭的跳过。", "", "缺少“**规则结果**”"),
            ("书架缓存被更新。", "〈说明结果〉", "没替换的模板占位"),
            ("category: PERIOD", "category: CRON", "category：只能是"),
            ("category: PERIOD", "category: REF", "与清单的触发方式"),
            # the YAML and the chapters cover each other, item by item
            ("```yaml", "```", "完整的 yaml 代码块"),
            ("  description: 缓存被清空。", "  description: 缓存被清空。\n- problemKey: ISSUE_NEW\n  problemName: 新问题\n  description: 没有展开。", "potentialIssues.ISSUE_NEW：第十二章没有展开"),
            ("## 12.2 【ISSUE_LOST】缓存丢失", "## 12.2 【ISSUE_OTHER】缓存丢失", "ISSUE_OTHER 没有在 potentialIssues 中登记"),
            ("【ISSUE_LOST】缓存丢失", "【ISSUE_LOST】别的名称", "与 potentialIssues 中的“缓存丢失”不一致"),
            ("**数据状态**　说明数据状态。\n", "", "缺少要点：数据状态"),
            ("# 十二、特殊场景及异常处理\n", "# 十二、特殊场景及异常处理\n两个问题合在一起写。\n", "章标题下不直接写"),
            ("## 11.1 旧 → 新", "## 11.1 更新", "起始状态 → 目标状态"),
            ("category: PERIOD\n", "category: PERIOD\ncarrier: 书架表\n", "2.3 数据载体与归属"),
            ("category: PERIOD\n", "category: PERIOD\nswitchConfig: shelf.on 默认开\n", "开关没有在 relatedConfigurations 中登记"),
            ("name: 更新缓存\n  tableName: lib.shelf_cache", "name: 更新缓存\n  tableName: lib.other", "lib.other 没有在 relatedEntities 中登记"),
            ("  access: WRITE", "  access: READ", "与 dataOperations 中的读写不一致"),
            ("lib.shelf_cache", "LIB.shelf_cache", "表名统一用小写"),
            ("lib.shelf_cache", "object:ShelfCache", "还没有查到表名"),
            ("  entityName: 书架缓存", "  entityName: 书架缓存\n  entityCode: ShelfCache", "只能取自登记资料"),  # a class name is no proof
            ("category: PERIOD\n", "category: PERIOD\nbusinessObject: ShelfCache\n", "businessObject 只能取自登记资料"),
            ("  configType: LOOKUP", "  configType: 快码", "configType：只能是"),
            ("  misconfigurationImpact: 缓存不更新\n", "", "misconfigurationImpact：必填"),
            ("  description: 被更新的对象", "  description: 被更新的对象\n  content: 长文", "详细内容写在正文对应的小节"),
            ("| 是否关闭（isClosed） | Boolean | 须为否 |", "| 是否关闭（isClosed） | Boolean |  |", "第 1 行缺少“参与说明”"),
        ]
        in_record = [
            ("证据 |\n|---|---|---|---|---|---|\n| FLD-name | name；description；", "证据 |\n|---|---|---|---|---|---|\n| FLD-name | name；", "“description”没有对应的事实"),
            ("| PRM-1 | parameters.syncArg |", "| PRM-1 | parameters.other |", "没有位置“parameters.other”"),
            ("| Q-1 | scheduling.sync-shelf.scheduleExpression |", "| Q-1 | 关系 |", "没有列入第 3 节"),
            ("| 书架缓存 | 未关闭 | 全部 |", "| 书架缓存 | 未关闭 | north |", "适用计划写"),
            ("| WRITES |", "| 写 |", "关系只能是"),
            ("| E-2 |\n## 3", "| E-9 |\n## 3", "证据 E-9 不在"),
            ("| B2 |", "| ZZ |", "缺少检查项：B2"),
            ("| SEL-EDGE |", "| ZZ |", "缺少必答项：SEL-EDGE"),
            ("| RE-AUTO | 13.3 |", "| RE-AUTO | — |", "须写明在标准文档中的位置"),
            ("| RE-AUTO | 13.3 | 未发现 | 归 | 未发现 |", "| RE-AUTO | 13.3 | 未发现 | 归 | 待核实 |", "“待核实”只用于缺来源"),
            ("code: TASK_LIB_SYNC_SHELF", "code: TASK_OTHER", "code 与标准文档不一致"),
            ("；potentialIssues.ISSUE_STALE", "", "“potentialIssues.ISSUE_STALE”没有对应的事实"),
            ("standard_version: '0.3'", "standard_version: '0.1'", "须为当前标准版本"),
            ("| WRITES | 书架缓存 |", "| WRITES | 借阅记录 |", "目标没有在 relatedEntities 中登记"),
            ("| 证据 | 条件原文 |", "| 证据 | 原文 |", "缺少查询条件对照表"),
            ("| 跳过关闭的书架 | RULE_LIB_SHELF_OPEN |", "| 跳过关闭的书架 | RULE_NONE |", "去向须为"),
            ("| 跳过关闭的书架 | RULE_LIB_SHELF_OPEN |", "| 跳过关闭的书架 | 不是规则： |", "去向须为"),
        ]
        for which, cases in (("doc", in_doc), ("record", in_record)):
            for old, new, why in cases:
                with self.subTest(why):
                    self.assertIn(why, "\n".join(report(**{which: [(old, new)]})["errors"]))

        lost = [("  scheduleExpression: 'period: 60'\n", "")]  # allowed only while the gap is on record
        self.assertEqual(report(doc=lost)["errors"], [])
        self.assertIn("须原样写出表达式", "\n".join(report(doc=lost, record=[("sync-shelf.scheduleExpression", "sync-shelf.enabled")])["errors"]))

        # a required value nobody can verify is left out, recorded as a gap, and the task is only partly done
        gap = [("scheduling.sync-shelf.scheduleExpression", "scheduling.sync-shelf.scheduleType")]
        kind = [("  scheduleType: FIXED_RATE\n", "")]
        self.assertIn("status 须为", "\n".join(report(doc=kind, record=gap)["errors"]))
        self.assertEqual(report(doc=kind, record=gap + [("status: 完成", "status: 部分完成（缺来源）")])["errors"], [])

        warned = "\n".join(report(doc=[("  enabled: true\n", ""), ("让读者看到最新", "调用 cachePut 写入 shelf_t，让读者看到最新")])["warnings"])
        self.assertIn("scheduling.sync-shelf：没有启用状态", warned)
        self.assertIn("cachePut", warned)
        self.assertNotIn("syncArg", warned)  # parameter codes may appear in the text
        self.assertNotIn("isClosed", warned)  # nor are attribute codes misplaced in their own table
        # an empty list drops its chapter, and the evidence file says why it is empty
        text = good["doc"]
        start, end = text.index("relatedConfigurations:"), text.index("processingLogic:")
        text = text[:start] + "relatedConfigurations: []\n" + text[end:]
        text = text[:text.index("# 六、")] + text[text.index("# 七、"):]
        record = good["record"].replace("relatedConfigurations.SHELF_MODE；", "")
        self.assertIn("relatedConfigurations 为空时", "\n".join(validate(str(self.write_unit(text, record)), repos)["errors"]))
        record = record.replace("| SEL-TIME |", "| CF-1 | relatedConfigurations | 未发现 | 归 | 未发现 | 查过入口和处理代码 |\n| SEL-TIME |")
        self.assertEqual(validate(str(self.write_unit(text, record)), repos)["errors"], [])
        (self.sem / "evidence/JOB-0001.md").unlink()
        self.assertIn("缺少文件", validate(str(self.sem / "jobs/JOB-0001.md"), repos)["errors"][0])

    def test_query_conditions_need_a_destination(self):
        source = self.root / "app/src/ShelfSync.java"
        source.write_text(source.read_text(encoding="utf-8").replace("cache.put(shelf);", 'db.query("select * from s where open = 1");'), encoding="utf-8")
        self.commit("app", "query")
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        record = self.record(fp, listed["sources"][0]["snapshot"])
        sys.path.insert(0, str(SEM))
        self.addCleanup(sys.path.remove, str(SEM))
        from validate_doc import validate
        repos = contract.parse_repo_args(self.repos)
        self.assertIn("像是有 SQL 条件", "\n".join(validate(str(self.write_unit(self.task_doc(), record)), repos)["warnings"]))
        row = "| E-1 | shelf.closed | 跳过关闭的书架 | RULE_LIB_SHELF_OPEN |\n"
        report = validate(str(self.write_unit(self.task_doc(), record.replace(row, row + "| E-2 | open = 1 | 只取开放的 | 不是规则：测试理由 |\n"))), repos)
        self.assertEqual(report["errors"], [])
        self.assertNotIn("像是有 SQL 条件", "\n".join(report["warnings"]))

    def test_new_standard_redoes_only_what_it_changed(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        record = self.record(fp, listed["sources"][0]["snapshot"])
        repo = ("--repo", f"app={self.root / 'app'}")
        path = self.sem / "evidence/JOB-0001.md"

        def written_under(version):
            self.write_unit(self.task_doc(), record.replace("standard_version: '0.3'", f"standard_version: '{version}'"))
            return yaml.safe_load(run(SEM / "impact.py", "standard", "--out", self.sem)), yaml.safe_load(run(SEM / "impact.py", "reuse", "--doc", path, *repo))
        plan, reuse = written_under("0.3")
        self.assertEqual(plan, {})
        self.assertIn("RL-1", reuse["reusable"])
        plan, reuse = written_under("0.1-20261224")  # new modules and a new layout: nothing already judged is lost
        self.assertEqual(plan["JOB-0001"]["重做"], ["FLD-category"])  # the fact that covers the entity and the configuration
        self.assertTrue(any("relatedConfigurations" in x for x in plan["JOB-0001"]["补查"]))
        self.assertIn("RL-1", reuse["reusable"])
        plan, reuse = written_under("0.1")  # before SQL conditions counted as rules
        self.assertIn("RL-1", plan["JOB-0001"]["重做"])
        self.assertIn("RL-1", reuse["redo"])
        self.assertIn("PRM-1", reuse["reusable"])

        sys.path.insert(0, str(SEM))
        self.addCleanup(sys.path.remove, str(SEM))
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
        sys.path.insert(0, str(SEM))
        self.addCleanup(sys.path.remove, str(SEM))
        from validate_doc import validate
        doc = self.task_doc().replace("  entityName: 书架缓存", "  entityName: 书架缓存\n  entityCode: ShelfCache")

        def record(at):
            head, _, body = self.record(fp, listed["sources"][0]["snapshot"])[4:].partition("---\n")
            fm = yaml.safe_load(head)
            fm["run"]["sources"]["lists"] = None
            fm["evidence"].append({"id": "E-3", "source": "lists", "path": "entities.csv", "kind": "登记资料", "hash": contract.content_hash((lists / "entities.csv").read_text(encoding="utf-8"))})
            body = body.replace("| SEL-TIME |", f"| ENT-1 | {at} | 实体编码 | 抄 | 已核实 | E-3 |\n| SEL-TIME |") + "| E-3 | 实体编码 | 清单 | ShelfCache |\n"
            return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body
        repos = contract.parse_repo_args([*self.repos, f"lists={lists}"])
        check = lambda at: "\n".join(validate(str(self.write_unit(doc, record(at))), repos)["errors"])
        self.assertEqual(check("relatedEntities.lib.shelf_cache.entityCode"), "")
        self.assertIn("登记资料只能支持编码", check("步骤 9.1"))  # a list says nothing about behaviour

    def test_concept_check(self):
        questions = yaml.safe_load((SEM.parent / "references/concept-check.yaml").read_text(encoding="utf-8"))
        self.assertTrue(all(q["answer"] in q["options"] and q["why"] for q in questions))
        shown = run(SEM / "concept_check.py")
        self.assertFalse(any(q["why"] in shown for q in questions))
        right = [q["answer"] for q in questions]
        self.assertIn("全部正确", run(SEM / "concept_check.py", "--answers", *right))
        self.assertIn("第 1 题不对", run(SEM / "concept_check.py", "--answers", "A", *right[1:], code=1))

    def test_config_reads_must_be_registered(self):
        source = self.root / "app/src/ShelfSync.java"
        source.write_text(source.read_text(encoding="utf-8").replace("if (shelf.closed)", 'if (lookup.find("SHELF_MODE").closed)'), encoding="utf-8")
        self.commit("app", "config")
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        record = self.record(fp, listed["sources"][0]["snapshot"])
        sys.path.insert(0, str(SEM))
        self.addCleanup(sys.path.remove, str(SEM))
        from validate_doc import validate
        repos = contract.parse_repo_args(self.repos)
        self.assertIn("像是读取了配置", "\n".join(validate(str(self.write_unit(self.task_doc(), record)), repos)["warnings"]))
        record = record.replace("| SEL-TIME |", "| CF-1 | relatedConfigurations.SHELF_MODE | 决定是否开放 | 归 | 已核实 | E-1 |\n| SEL-TIME |")
        self.assertNotIn("像是读取了配置", "\n".join(validate(str(self.write_unit(self.task_doc(), record)), repos)["warnings"]))

    def test_shared_unit_keeps_its_own_format(self):
        head = {"unit_id": "table-x", "unit_type": "table", "names": {"业务名": "书架"}, "status": "完成",
                "run": {"run_id": "r1", "inventory_fingerprint": "f", "skill_version": "0.6", "model": "m", "sources": {"app": "x"}},
                "evidence": [{"id": "E-1", "source": "app", "path": "a", "kind": "代码", "hash": "h"}]}
        body = ("## 1 概要\n存放书架。〔编号 SUM-1｜取法 归｜核实状态 已核实｜证据 E-1〕\n## 2 内容\n无\n## 3 被哪些任务引用\n无\n## 4 仍未核实的内容\n无\n"
                "## 5 依据区\n| 证据编号 | 支持什么 | 位置 | 关键原文 |\n|---|---|---|---|\n| E-1 | 用途 | a | b |\n")
        p = self.sem / "shared/table-x.md"
        p.parent.mkdir(parents=True)
        p.write_text("---\n" + yaml.safe_dump(head, allow_unicode=True) + "---\n" + body, encoding="utf-8")
        self.assertEqual(json.loads(run(SEM / "validate_doc.py", p))["errors"], [])


if __name__ == "__main__":
    unittest.main()
