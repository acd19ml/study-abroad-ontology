"""compare-artifacts 脚本的测试，放在技能目录之外，不随技能安装。运行：python3 -m unittest discover -b -s compare-artifacts-tests"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compare-artifacts" / "scripts"))
import artifact_diff as ad  # noqa: E402
import compare  # noqa: E402
import artifact_check as ad_check  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())


ABEC_DDL = """
CREATE TABLE abec_semantic_metagraph_t (
  metagraph_id INTEGER PRIMARY KEY, code TEXT NOT NULL, name TEXT NOT NULL, name_en TEXT, class_code TEXT NOT NULL,
  category TEXT NOT NULL, aliases TEXT NOT NULL, tags TEXT, description TEXT, metadata_content TEXT NOT NULL,
  application_code TEXT NOT NULL, business_object_code TEXT NOT NULL, source_evidence TEXT, status TEXT NOT NULL,
  delete_flag TEXT NOT NULL, created_by INTEGER NOT NULL, creation_date TEXT NOT NULL, last_updated_by INTEGER NOT NULL,
  last_update_date TEXT NOT NULL, renter_id INTEGER NOT NULL);
CREATE TABLE abec_semantic_metagraph_relation_t (
  metagraph_rel_id INTEGER PRIMARY KEY, source_metagraph_id INTEGER NOT NULL, target_metagraph_id INTEGER NOT NULL,
  description TEXT, metadata_content TEXT NOT NULL, delete_flag TEXT NOT NULL, created_by INTEGER NOT NULL,
  creation_date TEXT NOT NULL, last_updated_by INTEGER NOT NULL, last_update_date TEXT NOT NULL, renter_id INTEGER NOT NULL);
"""


def make_abec(path, nodes, rels=(), id_base=1):
    """nodes: [{cls, code, name?, desc?, meta?, ev?, app?}]；rels: [(源键, 目标键, 描述)]。id 从 id_base 起，模拟两库 id 不同。"""
    con = sqlite3.connect(path)
    con.executescript(ABEC_DDL)
    ids = {}
    for i, n in enumerate(nodes):
        mid = id_base + i
        ids[f"{n['cls']}:{n['code']}"] = mid
        con.execute("INSERT INTO abec_semantic_metagraph_t VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, n["code"], n.get("name", n["code"]), None, n["cls"], "DEFAULT", "[]", None, n.get("desc"),
                     json.dumps(n.get("meta", {}), ensure_ascii=False), n.get("app", "CFS"), "BO",
                     json.dumps(n["ev"], ensure_ascii=False) if n.get("ev") else None, "DRAFT", "N", 0, "d", 0, "d", 1))
    for j, (s, t, desc) in enumerate(rels, 1):
        con.execute("INSERT INTO abec_semantic_metagraph_relation_t VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (j, ids[s], ids[t], desc, "{}", "N", 0, "d", 0, "d", 1))
    con.commit()
    con.close()


class TestArtifactDiff(Base):
    """两个没有版本记录的库：旧库 a，新库 b。表名与真实库一致，需要自动识别。"""

    def build(self):
        code_ev = {"sourceType": "code", "path": "src/X.java"}
        excel_ev = {"sourceType": "excel", "file": "资产.xlsx", "sheet": "MQ"}
        old = [{"cls": "API", "code": "svc_get", "meta": {"mainEntities": [
                    {"entityCode": "E1", "readWrite": "R"}, {"entityCode": "E2", "readWrite": "W"}]}},
               {"cls": "API", "code": "CommUserService_findUserByuserId", "desc": "查用户"},
               {"cls": "API", "code": "DF_old"},
               {"cls": "Page", "code": "p1", "desc": "订单列表页面，展示全部订单"},
               {"cls": "Page", "code": "p2", "ev": {"path": "a.vue", "start_line": 3}},
               {"cls": "MQ", "code": "AConsumer_begin", "desc": "消费开票消息", "ev": code_ev},
               {"cls": "MQ", "code": "BProcessor_process", "desc": "处理回写", "ev": code_ev},
               {"cls": "Job", "code": "InvoiceSync", "desc": "invoice sync job"}]
        old[5]["meta"] = {"topic": "T_TOPIC_1"}
        old += [{"cls": "API", "code": f"s{i}", "meta": {"owner": f"u{i}"}} for i in range(1, 6)]
        new = [{"cls": "API", "code": "svc_get", "meta": {"mainEntities": [
                    {"entityCode": "E3", "readWrite": "R"}, {"entityCode": "E2", "readWrite": "RW"},
                    {"entityCode": "E1", "readWrite": "R"}]}},
               {"cls": "API", "code": "API-CommUserServiceFindUserByuserId", "desc": "查用户"},
               {"cls": "API", "code": "new_only"},
               {"cls": "Page", "code": "p1", "desc": "订单列表页，展示全部订单", "app": "ERP"},
               {"cls": "Page", "code": "p2", "ev": {"path": "a.vue", "start_line": 40}}]
        new += [{"cls": "API", "code": f"s{i}", "meta": {"ownerTeam": f"u{i}", "schema": {"paths": {f"/api/s{i}": {
                    "get": {"operationId": f"op{i}"}}}}}} for i in range(1, 6)]
        new += [{"cls": "MQ", "code": f"T_TOPIC_{i}", "name": "无需分析", "desc": f"topic {i}",
                 "meta": {"messageBody": []}, "ev": excel_ev} for i in range(6)]
        new += [{"cls": "Task", "code": "invoice_sync", "desc": "发票同步 invoice"}]
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        if Path(a).exists():
            return a, b
        make_abec(a, old, [("API:svc_get", "Page:p1", "调用"), ("Page:p1", "Page:p2", "跳转"),
                           ("Job:InvoiceSync", "Page:p1", None)])
        make_abec(b, new, [("API:svc_get", "Page:p1", None), ("API:svc_get", "Page:p2", "新连线"),
                           ("Task:invoice_sync", "Page:p1", None)], id_base=500)
        return a, b

    def run_diff(self, **kw):
        a, b = self.build()
        return ad.artifact_diff(a, b, dyn_min_keys=3, **kw)

    def node(self, d, key):
        return next(n for n in d["nodes"] if key in (n["a"], n["b"]))

    def test_tables_and_pairing(self):
        d = self.run_diff()
        self.assertEqual(d["tables"]["node_table"], ["abec_semantic_metagraph_t"] * 2)
        self.assertEqual(d["tables"]["rel_table"], ["abec_semantic_metagraph_relation_t"] * 2)
        n = self.node(d, "API:CommUserService_findUserByuserId")
        self.assertEqual((n["b"], n["how"]), ("API:API-CommUserServiceFindUserByuserId", "normalized"))
        self.assertEqual(self.node(d, "API:DF_old")["status"], "only_a")
        self.assertEqual(self.node(d, "API:new_only")["status"], "only_b")

    def test_array_elements_matched_by_identity(self):
        paths = {e["path"]: e for e in self.node(self.run_diff(), "API:svc_get")["entries"]}
        self.assertEqual(paths["metadata_content.mainEntities[entityCode=E2].readWrite"]["after"], "RW")
        self.assertEqual(paths["metadata_content.mainEntities[entityCode=E3]"]["op"], "added")
        self.assertNotIn("metadata_content.mainEntities[entityCode=E1].readWrite", paths)  # 只是换了位置

    def test_rename_and_dynamic_region(self):
        d = self.run_diff()
        self.assertIn({"from": "metadata_content.owner", "to": "metadata_content.ownerTeam", "agreement": 1.0, "pairs": 5},
                      d["renames"])
        s1 = self.node(d, "API:s1")
        self.assertTrue(any(e["op"] == "renamed" and e["quiet"] for e in s1["entries"]))
        api = d["structure"]["API"]
        self.assertIn("metadata_content.schema.paths.<*>", [x["path"] for x in api["dynamic"]])
        self.assertIn("metadata_content.schema.paths.<*>.get.operationId", [x["path"] for x in api["rows"]])
        owner = next(x for x in api["rows"] if x["path"] == "metadata_content.owner")
        self.assertEqual((owner["status"], owner["to"]), ("renamed", "metadata_content.ownerTeam"))

    def test_content_and_evidence_status(self):
        d = self.run_diff()
        p1 = self.node(d, "Page:p1")
        self.assertEqual(p1["status"], "changed")
        self.assertEqual({e["path"] for e in p1["entries"]}, {"description", "application_code"})
        self.assertEqual(self.node(d, "Page:p2")["status"], "evidence_only")
        self.assertEqual(self.node(d, "API:CommUserService_findUserByuserId")["entries"][0]["path"], "code")
        p1 = self.node(self.run_diff(ignore=["application_code"]), "Page:p1")
        self.assertEqual([e["path"] for e in p1["entries"]], ["description"])

    def test_scope_change_is_only_a_note(self):
        mq = next(s for s in self.run_diff()["scope_changes"] if s["class"] == "MQ")
        self.assertEqual((mq["source_types_a"], mq["source_types_b"]), ({"code": 2}, {"excel": 6}))

    def test_pending_covers_every_unpaired_node(self):
        d = self.run_diff()
        pend = ad.pending(d)
        groups = {g["group"]: (g["a"], g["b"]) for g in pend["groups"]}
        # 同类剩余：API（不是口径变化，也要判断）、MQ；跨类（Job 与 Task）不可比，不生成组
        self.assertEqual(groups, {"API": (1, 1), "MQ": (2, 6)})
        self.assertEqual({x["key"] for x in pend["reverse"]},
                         {"API:DF_old", "MQ:AConsumer_begin", "MQ:BProcessor_process"})
        self.assertEqual(len(pend["forward"]), 7)

    def test_candidates_use_words_mentions_and_neighbors(self):
        pend = ad.pending(self.run_diff())
        rev = {x["key"]: x for x in pend["reverse"]}
        top = rev["MQ:AConsumer_begin"]["candidates"][0]
        self.assertEqual(top["key"], "MQ:T_TOPIC_1")       # 旧消费者的 metadata 里写着这个 topic
        self.assertTrue(top["mentions_code"])
        self.assertLessEqual(len(rev["MQ:BProcessor_process"]["candidates"]), 5)

    def test_merge_and_related_mapping(self):
        fw = [{"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "代码里订阅了它"},
              {"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same", "reason": "同名"},
              {"a": "API:DF_old", "b": "API:new_only", "kind": "same", "reason": "猜的"}]
        rv = [{"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "订阅"},
              {"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same", "reason": "同名同邻居"}]
        existing = [{"a": "MQ:BProcessor_process", "b": "MQ:T_TOPIC_2", "kind": "related", "source": "人工",
                     "confidence": "confirmed", "reason": ""}]
        m = {(x["a"], x["b"]): x for x in ad.merge_matches(fw, rv, existing)}
        self.assertEqual(m[("MQ:BProcessor_process", "MQ:T_TOPIC_2")]["confidence"], "confirmed")
        self.assertNotIn(("Job:InvoiceSync", "Task:invoice_sync"), m)   # 跨类不做对照，判断直接丢弃
        self.assertEqual(m[("MQ:AConsumer_begin", "MQ:T_TOPIC_1")]["confidence"], "疑似（两次一致）")
        self.assertEqual((m[("API:DF_old", "API:new_only")]["kind"],
                          m[("API:DF_old", "API:new_only")]["confidence"]), ("related", "疑似（不稳定）"))
        d = self.run_diff(mapping=list(m.values()))
        self.assertEqual(self.node(d, "Job:InvoiceSync")["status"], "only_a")
        cross = [{"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same", "source": "人工",
                  "confidence": "confirmed", "reason": ""}]
        self.assertEqual(self.run_diff(mapping=cross)["pairing"]["mapping_issues"][0]["problem"], "跨类节点不可比，不使用")
        n = self.node(d, "MQ:AConsumer_begin")
        self.assertEqual((n["status"], n["links"][0]["key"]), ("related", "MQ:T_TOPIC_1"))
        self.assertEqual(self.node(d, "MQ:T_TOPIC_1")["status"], "related")
        self.assertNotIn("MQ:AConsumer_begin", {x["key"] for x in ad.pending(d)["reverse"]})

    def test_relations_per_node(self):
        d = self.run_diff()
        fates = {(r["other"], r["fate"]) for r in self.node(d, "API:svc_get")["rels"]}
        self.assertEqual(fates, {("Page:p1", "changed"), ("Page:p2", "added")})
        self.assertIn(("Page:p2", "removed"), {(r["other"], r["fate"]) for r in self.node(d, "Page:p1")["rels"]})

    def test_overview_and_quality(self):
        d = self.run_diff()
        api = next(o for o in d["overview"] if o["class"] == "API")
        self.assertEqual((api["count_a"], api["count_b"], api["by_key"], api["by_normalized"], api["only_a"], api["only_b"]),
                         (8, 8, 6, 1, 1, 1))
        mq = next(o for o in d["overview"] if o["class"] == "MQ")
        self.assertTrue(mq["scope_changed"])
        q = d["quality"]["b"]
        self.assertEqual((q["placeholders"][0]["class"], q["placeholders"][0]["value"]), ("MQ", "无需分析"))
        self.assertEqual(q["empty_structures"][0]["class"], "MQ")

    def test_blocked_without_node_table(self):
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        make_abec(a, [{"cls": "API", "code": "x"}])
        con = sqlite3.connect(b)
        con.execute("CREATE TABLE other (id INTEGER)")
        con.close()
        self.assertTrue(ad.artifact_diff(a, b)["blocked"])

    def test_cli_writes_html_pending_json(self):
        a, b = self.build()
        out = {k: self.tmp / f"r.{k}" for k in ("html", "json", "md")}
        pend, summ = self.tmp / "pending.json", self.tmp / "s.md"
        summ.write_text("- MQ 口径换了", encoding="utf-8")
        code = compare.main(["artifact-diff", a, b, "--html", str(out["html"]), "--json", str(out["json"]), "--md", str(out["md"]),
                        "--pending", str(pend), "--summary", str(summ), "--dyn-min-keys", "3"])
        self.assertEqual(code, 0)
        page = out["html"].read_text(encoding="utf-8")
        self.assertIn("MQ 口径换了", page)
        self.assertIn("字段值变化明细", page)
        self.assertIn("nodes", json.loads(out["json"].read_text(encoding="utf-8")))
        self.assertIn("待模型判断的节点", out["md"].read_text(encoding="utf-8"))
        self.assertEqual(len(json.loads(pend.read_text(encoding="utf-8"))["reverse"]), 3)
        self.assertNotIn("forward", json.loads(out["json"].read_text(encoding="utf-8"))["matching"])
        fw, rv, mp = self.tmp / "fw.json", self.tmp / "rv.json", self.tmp / "mapping.json"
        fw.write_text(json.dumps([{"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related"}]), encoding="utf-8")
        rv.write_text("[]", encoding="utf-8")
        self.assertEqual(compare.main(["artifact-merge", "--forward", str(fw), "--reverse", str(rv), "-o", str(mp)]), 0)
        self.assertEqual(json.loads(mp.read_text(encoding="utf-8"))[0]["confidence"], "疑似（不稳定）")


class TestAnySchema(Base):
    """表名、列都和上面不同的库：不依赖特定领域的表名、列名和字段名。"""

    DDL = """
    CREATE TABLE kg_node (metagraph_id INTEGER PRIMARY KEY, class_code TEXT, code TEXT, name TEXT, description TEXT,
      metadata_content TEXT, source_evidence TEXT, owner TEXT);
    CREATE TABLE kg_link (metagraph_rel_id INTEGER PRIMARY KEY, source_metagraph_id INTEGER, target_metagraph_id INTEGER, note TEXT);
    """

    def db(self, name, nodes):
        path = self.tmp / name
        con = sqlite3.connect(path)
        con.executescript(self.DDL)
        for i, (cls, code, owner, steps) in enumerate(nodes, 1):
            con.execute("INSERT INTO kg_node VALUES (?,?,?,?,?,?,?,?)",
                        (i, cls, code, code, None, json.dumps({"steps": steps}), None, owner))
        con.commit()
        con.close()
        return str(path)

    def test_report_on_other_schema_and_identity_field(self):
        a = self.db("a.db", [("Flow", "f1", "alice", [{"stepNo": "s1", "op": "read"}, {"stepNo": "s2", "op": "write"}])])
        b = self.db("b.db", [("Flow", "f1", "bob", [{"stepNo": "s2", "op": "write"}, {"stepNo": "s1", "op": "append"}])])
        d = ad.artifact_diff(a, b)
        self.assertEqual(d["tables"]["node_table"], ["kg_node", "kg_node"])
        paths = {e["path"] for e in self.node_entries(d, "Flow:f1")}
        self.assertIn("metadata_content.steps[stepNo=s1].op", paths)       # 按元素自己的唯一字段配对，不按位置
        self.assertNotIn("metadata_content.steps[stepNo=s2].op", paths)
        self.assertIn("owner", paths)                                       # 库里实际有的列都参与比较
        html = self.tmp / "r.html"
        self.assertEqual(compare.main(["artifact-diff", a, b, "--json", str(self.tmp / "d.json"),
                                       "--html", str(html)]), 0)
        page = html.read_text(encoding="utf-8")
        self.assertIn("append", page)
        self.assertIn("bob", page)

    def node_entries(self, d, key):
        return next(n for n in d["nodes"] if key in (n["a"], n["b"]))["entries"]


class TestCheck(Base):
    """artifact-check：按技能的步骤走完一遍应当全部通过，每种问题都能查出来。"""

    def run_all(self):
        a, b = TestArtifactDiff.build(self)
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        run = lambda *args: compare.main(list(args))
        run("artifact-diff", a, b, "--json", str(out / "diff.json"), "--md", str(out / "diff.md"),
            "--pending", str(out / "pending.json"), "--dyn-min-keys", "3")
        pend = json.loads((out / "pending.json").read_text(encoding="utf-8"))
        (out / "matches").mkdir()
        fw = [{"a": None, "b": x["key"], "reason": "没有把握"} for x in pend["forward"]]
        fw[[x["key"] for x in pend["forward"]].index("MQ:T_TOPIC_1")] = \
            {"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "写着对方 code"}
        rv = [{"a": x["key"], "b": None, "reason": "没有把握"} for x in pend["reverse"]]
        rv[[x["key"] for x in pend["reverse"]].index("MQ:AConsumer_begin")] = \
            {"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "写着对方 code"}
        (out / "matches/forward-01.json").write_text(json.dumps(fw), encoding="utf-8")
        (out / "matches/reverse-01.json").write_text(json.dumps(rv), encoding="utf-8")
        run("artifact-merge", "--forward", str(out / "matches/forward-01.json"),
            "--reverse", str(out / "matches/reverse-01.json"), "-o", str(out / "mapping.json"))
        run("artifact-diff", a, b, "--mapping", str(out / "mapping.json"), "--json", str(out / "diff.json"),
            "--md", str(out / "diff.md"), "--dyn-min-keys", "3")
        tot = json.loads((out / "diff.json").read_text(encoding="utf-8"))["totals"]
        (out / "summary.md").write_text(
            f"1. 总体：旧库 {tot['count_a']} 个节点，新库 {tot['count_b']} 个。\n"
            "2. MQ 换了口径：旧库是消费者，新库是 topic。\n"
            "3. 模型判断：1 对对应，两次一致。\n", encoding="utf-8")
        run("artifact-report", "--diff", str(out / "diff.json"), "--old-db", a, "--new-db", b,
            "--summary", str(out / "summary.md"), "--out", str(out / "report.html"))
        return out, a, b

    def failed(self, out):
        return {c["id"] for c in ad_check.check(str(out))["checks"] if not c["ok"]}

    def test_full_run_passes(self):
        out, _, _ = self.run_all()
        r = ad_check.check(str(out))
        self.assertTrue(r["passed"], [c for c in r["checks"] if not c["ok"]])
        self.assertEqual(compare.main(["artifact-check", str(out)]), 0)

    def test_each_problem_is_caught(self):
        out, a, b = self.run_all()
        s = out / "summary.md"
        s.write_text("## 结论\n- 旧库 9999 个节点\n", encoding="utf-8")
        self.assertTrue({"summary_format", "summary_numbers"} <= self.failed(out))
        self.assertEqual(compare.main(["artifact-check", str(out)]), 1)

        out, a, b = self.run_all()
        fw = out / "matches/forward-01.json"
        fw.write_text(json.dumps(json.loads(fw.read_text(encoding="utf-8"))[1:]), encoding="utf-8")
        self.assertIn("matching_complete", self.failed(out))

        out, a, b = self.run_all()
        m = json.loads((out / "mapping.json").read_text(encoding="utf-8"))
        m.append({"a": "API:DF_old", "b": "MQ:T_TOPIC_2", "kind": "related", "source": "model",
                  "confidence": "疑似（不稳定）", "reason": ""})
        (out / "mapping.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        self.assertIn("no_cross_class", self.failed(out))

        out, a, b = self.run_all()   # 忘了带对照文件重跑
        compare.main(["artifact-diff", a, b, "--json", str(out / "diff.json"), "--md", str(out / "diff.md"),
                      "--dyn-min-keys", "3"])
        self.assertIn("diff_has_mapping", self.failed(out))

        out, a, b = self.run_all()
        h = out / "report.html"
        h.write_text(h.read_text(encoding="utf-8").replace("</head>", '<script src="https://x.test/a.js"></script></head>'),
                     encoding="utf-8")
        self.assertIn("report_file", self.failed(out))


if __name__ == "__main__":
    unittest.main()
