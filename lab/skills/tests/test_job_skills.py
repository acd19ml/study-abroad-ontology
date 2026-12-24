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

    def doc(self, fp, snap, extra=""):
        tier1 = [f"{c}{i}" for c, n in (("A", 8), ("B", 6), ("C", 4), ("F", 4)) for i in range(1, n + 1)] + ["G1"]
        must = ["ENG-PAGING", "ENG-LOSS", "ENG-STOP", "ENG-UNBOUNDED"]
        none = lambda codes: "\n".join(f"| {i} | x | 未发现 | 归 | 未发现 | 查过入口 |" for i in codes)
        head = "| 编号 | 项 | 内容 | 取法 | 置信度 | 证据 |\n|---|---|---|---|---|---|\n"
        fm = {"unit_id": "JOB-0001", "unit_type": "job", "names": {"业务名": "同步书架"}, "entry": "SyncEntry#run", "purpose": "技术支撑",
              "timing": "时间触发关系已核实", "in_use": "未确认", "status": "完成", "shared_units": [],
              "run": {"run_id": "r1", "inventory_fingerprint": fp, "skill_version": "0.4", "model": "m", "sources": {"app": snap}},
              "evidence": [{"id": "E-1", "source": "app", "path": "src/ShelfSync.java", "symbol": "ShelfSync#sync", "lines": "4-4", "kind": "代码",
                            "hash": self.hash("app", "src/ShelfSync.java", "4-4")},
                           {"id": "E-2", "source": "app", "path": "src/ShelfSync.java", "symbol": "ShelfSync#sync", "lines": "5-5", "kind": "代码",
                            "hash": self.hash("app", "src/ShelfSync.java", "5-5")}]}
        body = ["# 同步书架", "## 1 任务做什么", "更新书架缓存。〔编号 SUM-1｜取法 归｜置信度 推断｜证据 E-2〕" + extra, "## 2 什么时候执行", "无",
                "## 3 每次处理哪些事项", head + none(("SEL-TIME", "SEL-EDGE", "SEL-NULL", "SEL-RECHECK")),
                "## 4 按什么顺序处理", "### 挑选书架", "#### 规则：关闭的书架不处理", "- 适用条件：每个书架", "- 判断：书架是否已关闭",
                "- 满足时：跳过这个书架", "- 不满足时：更新它的缓存", "〔编号 RL-1｜取法 归｜置信度 推断｜证据 E-1〕",
                "## 5 参数和配置怎样影响处理", "| 参数 | 含义 | 是否必填 | 默认值 | 允许范围 | 不传或为空时 | 谁覆盖谁 | 证据 |\n|---|---|---|---|---|---|---|---|\n"
                "| 同步对象（syncArg） | 同步哪类数据 | 是 | 无 | 待采集 | 待采集 | 无 | E-1 |", "## 6 改变什么、影响谁", "无", "## 7 没处理成功怎么办",
                head + none(("IS-ENTRY", "IS-SILENT", "IS-STALL", "RE-SCOPE", "RE-ALLOWED", "RE-AUTO", "RE-EFFECT")),
                "## 8 仍未核实的内容", "无", "## 9 依据区", head + none(tier1 + must), "",
                "| 关系 | 目标 | 条件 | 适用计划 | 证据 |\n|---|---|---|---|---|\n| 写 | 书架缓存 | 未关闭 | 全部 | E-2 |",
                "", "| 证据编号 | 支持什么 | 位置 | 关键原文 |\n|---|---|---|---|\n| E-1 | 排除条件 | a | `a \\| b` |\n| E-2 | 动作 | b | y |", ""]
        return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + "\n".join(body)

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
        path = self.sem / "jobs/JOB-0001.md"
        path.parent.mkdir(parents=True)
        path.write_text(self.doc(fp, listed["sources"][0]["snapshot"]), encoding="utf-8")
        rep = json.loads(run(SEM / "validate_doc.py", path, *repo_args))
        self.assertEqual((rep["errors"], rep["warnings"]), ([], []))
        run(SEM / "progress.py", "done", "JOB-0001", "--doc", path, "--state", state, *repo_args)
        run(SEM / "progress.py", "feedback", "--out", self.sem, "--kind", "漏检", "--at", "app:src/X.java", "--text", "还有一个入口")
        run(SEM / "build_index.py", "--out", self.sem)
        index = (self.sem / "index.md").read_text(encoding="utf-8")
        self.assertIn("同步书架", index)
        self.assertIn("漏检 1 项", index)
        self.assertIn("调度平台任务清单（未执行）", index)  # never claims to be the full set without it

        # one line of evidence changes: only the conclusion that cites it must be redone
        p = self.root / "app/src/ShelfSync.java"
        p.write_text(p.read_text(encoding="utf-8").replace("cache.put(shelf)", "cache.put(shelf, 5)"), encoding="utf-8")
        self.commit("app", "change")
        new = subprocess.run(["git", "-C", str(self.root / "app"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        repo = f"app={self.root / 'app'}@{new}"
        self.assertIn("JOB-0001", run(SEM / "impact.py", "affected", "--out", self.sem, "--repo", repo))
        reuse = yaml.safe_load(run(SEM / "impact.py", "reuse", "--doc", path, "--repo", repo))
        self.assertIn("RL-1", reuse["reusable"])
        self.assertIn("SUM-1", reuse["redo"])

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

    def test_doc_errors(self):
        self.save(self.inventory())
        self.check(0)
        listed, fp = self.listed()
        text = self.doc(fp, listed["sources"][0]["snapshot"], extra="调用 cachePut 写入 shelf_t")
        p = self.root / "d.md"
        p.write_text(text.replace("证据 E-2〕", "证据 E-9〕").replace("| B2 |", "| ZZ |"), encoding="utf-8")
        rep = json.loads(run(SEM / "validate_doc.py", p, "--repos", *self.repos, code=1))
        joined = "\n".join(rep["errors"])
        self.assertIn("E-9", joined)
        self.assertIn("B2", joined)
        self.assertIn("cachePut", "\n".join(rep["warnings"]))
        self.assertNotIn("syncArg", "\n".join(rep["warnings"]))  # parameter names may appear in the parameter table

        def errors(old, new):
            self.assertIn(old, text)
            p.write_text(text.replace(old, new), encoding="utf-8")
            return "\n".join(json.loads(run(SEM / "validate_doc.py", p, "--repos", *self.repos, code=1))["errors"])
        self.assertIn("缺少“不满足时”", errors("- 不满足时：更新它的缓存\n", ""))
        self.assertIn("“待采集”只用于缺来源", errors("| RE-AUTO | x | 未发现 | 归 | 未发现 |", "| RE-AUTO | x | 未发现 | 归 | 待采集 |"))
        self.assertIn("必答项缺失：SEL-EDGE", errors("| SEL-EDGE |", "| ZZ |"))
        self.assertIn("关系只能是", errors("| 写 | 书架缓存 |", "| 有关 | 书架缓存 |"))
        self.assertIn("“谁覆盖谁”为空", errors("| 待采集 | 待采集 | 无 | E-1 |", "| 待采集 | 待采集 |  | E-1 |"))


if __name__ == "__main__":
    unittest.main()
