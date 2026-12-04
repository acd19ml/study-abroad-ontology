"""工具包测试。运行：python3 -m unittest discover -s toolkit/tests"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mining as mm  # noqa: E402

DDL = """
CREATE TABLE metagraph_node (
  metagraph_id INTEGER PRIMARY KEY, code TEXT NOT NULL, name TEXT NOT NULL, class_code TEXT NOT NULL,
  category TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]', tags TEXT, description TEXT,
  metadata_content TEXT NOT NULL DEFAULT '{}', application_code TEXT NOT NULL, business_object_code TEXT NOT NULL,
  source_evidence TEXT, status TEXT NOT NULL DEFAULT 'DRAFT', delete_flag TEXT NOT NULL DEFAULT 'N',
  created_by INTEGER NOT NULL DEFAULT 0, creation_date TEXT NOT NULL, last_updated_by INTEGER NOT NULL DEFAULT 0,
  last_update_date TEXT NOT NULL, renter_id INTEGER NOT NULL);
CREATE TABLE metagraph_relation (
  metagraph_rel_id INTEGER PRIMARY KEY, source_metagraph_id INTEGER NOT NULL, target_metagraph_id INTEGER NOT NULL,
  description TEXT NOT NULL, metadata_content TEXT NOT NULL DEFAULT '{}', delete_flag TEXT NOT NULL DEFAULT 'N',
  created_by INTEGER NOT NULL DEFAULT 0, creation_date TEXT NOT NULL, last_updated_by INTEGER NOT NULL DEFAULT 0,
  last_update_date TEXT NOT NULL, renter_id INTEGER NOT NULL);
"""


def make_db(path, nodes, rels=(), deleted=(), ddl=None):
    """ddl 可覆盖表结构，让两个库在表、列层面不同；节点的 cols 覆盖或补充列值；关系可带第三项类型。"""
    con = sqlite3.connect(path)
    con.executescript(ddl or DDL)
    ids = {}
    for i, n in enumerate(nodes, 1):
        row = {"name": n.get("name", n["code"]), "category": "C", "application_code": "APP",
               "business_object_code": n.get("bo", "BO"), "creation_date": "d", "last_update_date": "d",
               "renter_id": 1, "metadata_content": json.dumps(n.get("meta", {})),
               "source_evidence": n.get("ev"), "delete_flag": "Y" if n["code"] in deleted else "N",
               "class_code": n["cls"], "code": n["code"], "metagraph_id": i}
        row.update(n.get("cols", {}))
        con.execute(f"INSERT INTO metagraph_node ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                    list(row.values()))
        ids[f"{n['cls']}:{n['code']}"] = i
    for j, rel in enumerate(rels, 1):
        s, t = rel[0], rel[1]
        sid = ids[s] if isinstance(s, str) else s  # 整数表示直接写入的 id，可用来造悬空关系
        tid = ids[t] if isinstance(t, str) else t
        extra = {"relation_type": rel[2]} if len(rel) > 2 else {}
        row = {"metagraph_rel_id": j, "source_metagraph_id": sid, "target_metagraph_id": tid, "description": "r",
               "creation_date": "d", "last_update_date": "d", "renter_id": 1, **extra}
        con.execute(f"INSERT INTO metagraph_relation ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                    list(row.values()))
    con.commit()
    con.close()


def col(name, type_="TEXT", notnull=False, default=None, pk=False):
    return {"name": name, "type": type_, "notnull": notnull, "default": default, "pk": pk}


BASE_TABLES = [{"name": "metagraph_node", "columns": [col("metagraph_id", "INTEGER", pk=True),
                                                      col("code", notnull=True), col("tags")],
                "indexes": [{"name": "idx_code", "columns": ["code"], "unique": False}],
                "unique_constraints": [], "foreign_keys": []}]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, rel, obj):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj), encoding="utf-8")
        return p


class TestMetamodelDiff(Base):
    def diff(self, new_tables, old_classes=None, new_classes=None):
        self.write("v1/schema.json", BASE_TABLES)
        self.write("v2/schema.json", {"tables": new_tables})
        if old_classes is not None:
            self.write("v1/classes.json", {"classes": old_classes})
        if new_classes is not None:
            self.write("v2/classes.json", {"classes": new_classes})
        return mm.diff_metamodel(self.tmp / "v1", self.tmp / "v2")

    def kinds(self, d):
        return {(c["kind"], c["category"]) for c in d["changes"]}

    def test_no_change(self):
        self.assertEqual(self.diff(BASE_TABLES)["changes"], [])

    def test_column_changes_classified(self):
        t = json.loads(json.dumps(BASE_TABLES))
        cols = t[0]["columns"]
        cols.append(col("opt"))
        cols.append(col("req", notnull=True))
        cols.append(col("req_with_default", notnull=True, default="'x'"))
        cols[2] = col("tags", notnull=True)  # 可空 → 必填无默认
        t[0]["indexes"] = [{"name": "idx_code", "columns": ["code"], "unique": True}]
        k = self.kinds(self.diff(t))
        self.assertIn(("column_added", "additive-required"), k)
        self.assertIn(("column_now_required", "constraint"), k)
        self.assertIn(("index_changed", "constraint"), k)
        added = [c for c in self.diff(t)["changes"] if c["kind"] == "column_added"]
        cats = {c["target"]["column"]: c["category"] for c in added}
        self.assertEqual(cats, {"opt": "additive-optional", "req": "additive-required",
                                "req_with_default": "additive-optional"})

    def test_removed_and_type_changed_are_breaking(self):
        t = json.loads(json.dumps(BASE_TABLES))
        t[0]["columns"] = [col("metagraph_id", "INTEGER", pk=True), col("code", "INTEGER", notnull=True)]
        k = self.kinds(self.diff(t))
        self.assertIn(("column_removed", "breaking"), k)
        self.assertIn(("column_type_changed", "breaking"), k)

    def test_plain_index_is_internal(self):
        t = json.loads(json.dumps(BASE_TABLES))
        t[0]["indexes"].append({"name": "idx_new", "columns": ["tags"], "unique": False})
        self.assertEqual(self.kinds(self.diff(t)), {("index_added", "internal")})

    def test_class_changes(self):
        old = [{"class_code": "BO", "definition": "业务对象", "attributes": [
            {"code": "owner", "required": False, "definition": "负责人"},
            {"code": "gone", "required": False}], "relations": [{"to": "BE", "definition": "包含"}]}]
        new = [{"class_code": "BO", "definition": "业务对象（含外部系统）", "attributes": [
            {"code": "owner", "required": True, "definition": "责任人"},
            {"code": "level", "required": True}], "relations": [{"to": "BE", "definition": "包含"},
                                                                {"to": "PROC"}]},
               {"class_code": "PROC", "definition": "流程"}]
        k = self.kinds(self.diff(BASE_TABLES, old, new))
        for expected in [("class_definition_changed", "semantic"), ("attribute_required_changed", "constraint"),
                         ("attribute_definition_changed", "semantic"), ("attribute_removed", "breaking"),
                         ("attribute_added", "additive-required"), ("relation_added", "uncovered"),
                         ("class_added", "uncovered")]:
            self.assertIn(expected, k)


class TestImpact(Base):
    def test_routing(self):
        diff = {"from": "v1", "to": "v2", "changes": [
            {"id": "C001", "category": "internal", "kind": "index_added", "target": {"table": "metagraph_node", "index": "i"}},
            {"id": "C002", "category": "additive-required", "kind": "column_added", "target": {"table": "metagraph_node", "column": "x"}},
            {"id": "C003", "category": "breaking", "kind": "column_removed", "target": {"table": "metagraph_node", "column": "tags"}},
            {"id": "C004", "category": "semantic", "kind": "class_definition_changed", "target": {"class": "BO"}},
            {"id": "C005", "category": "uncovered", "kind": "class_added", "target": {"class": "NEW"}},
            {"id": "C006", "category": "additive-optional", "kind": "column_added", "target": {"table": "metagraph_node", "column": "y"}},
        ]}
        contracts = [
            {"skill": "db-init", "role": "gate", "_path": "a"},
            {"skill": "mine-bo", "writes_tables": ["metagraph_node"], "_path": "b",
             "produces": {"classes": ["BO"], "node_fields": ["name"]}},
            {"skill": "mine-tag", "writes_tables": ["metagraph_node"], "_path": "c",
             "produces": {"classes": ["TAG"], "node_fields": ["tags"]}},
        ]
        r = mm.impact(diff, contracts, ["legacy"])
        ps = r["per_skill"]
        self.assertEqual(ps["db-init"]["low"], ["C001"])
        self.assertIn("C002", ps["db-init"]["must"])
        self.assertIn("C002", ps["mine-bo"]["must"])
        self.assertIn("C003", ps["mine-tag"]["must"])
        self.assertNotIn("C003", ps["mine-bo"]["must"])  # 不写 tags 列
        self.assertIn("C004", ps["mine-bo"]["must"])
        self.assertIn("C006", ps["mine-bo"]["optional"])
        self.assertNotIn("C001", ps["legacy"]["unknown"])
        self.assertIn("C004", ps["legacy"]["unknown"])
        self.assertEqual(set(r["needs_human"]), {"C004", "C005"})
        self.assertTrue(next(i for i in r["items"] if i["change"] == "C005")["uncovered"])


class TestRunDiffAndStability(Base):
    def test_run_diff(self):
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        make_db(a, [{"cls": "BO", "code": "order"}, {"cls": "BO", "code": "user"}, {"cls": "BE", "code": "x"}],
                [("BO:order", "BO:user")])
        make_db(b, [{"cls": "BO", "code": "order", "name": "订单"}, {"cls": "BO", "code": "pay"},
                    {"cls": "BE", "code": "x", "meta": {}}, {"cls": "BO", "code": "user"}],
                [("BO:order", "BO:pay")], deleted={"user"})
        d = mm.run_diff(a, b)
        self.assertEqual(d["nodes"]["added"], ["BO:pay"])
        self.assertEqual(d["nodes"]["removed"], ["BO:user"])  # 软删除视为消失
        self.assertEqual([c["key"] for c in d["nodes"]["changed"]], ["BO:order"])
        self.assertEqual(d["relations"]["added"], [["BO:order", "BO:pay"]])
        self.assertEqual(d["relations"]["removed"], [["BO:order", "BO:user"]])
        self.assertIn("消失节点", mm.md_run_diff(d))

    def test_stability(self):
        dbs = []
        for i, extra in enumerate([True, False, True]):
            p = str(self.tmp / f"r{i}.db")
            nodes = [{"cls": "BO", "code": "order", "bo": "A" if i < 2 else "B"}]
            if extra:
                nodes.append({"cls": "BO", "code": "maybe"})
            make_db(p, nodes)
            dbs.append(p)
        d = mm.stability(dbs)
        self.assertEqual(d["nodes"]["unstable"], [{"key": "BO:maybe", "seen": 2, "of": 3}])
        self.assertEqual(d["field_drift"], [{"key": "BO:order", "fields": ["business_object_code"]}])


class TestEvidence(Base):
    def test_check(self):
        repo = self.tmp / "repo"
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "Order.java").write_text("class Order {\n  String id;\n}\n", encoding="utf-8")
        ok = json.dumps({"path": "src/Order.java", "start_line": 1, "end_line": 2, "snippet": "class Order {  String id;"})
        db = str(self.tmp / "e.db")
        make_db(db, [
            {"cls": "BO", "code": "ok", "ev": ok},
            {"cls": "BO", "code": "list_ok", "ev": json.dumps([json.loads(ok)])},
            {"cls": "BO", "code": "nofile", "ev": json.dumps({"path": "src/Nope.java", "start_line": 1, "end_line": 1})},
            {"cls": "BO", "code": "range", "ev": json.dumps({"path": "src/Order.java", "start_line": 2, "end_line": 9})},
            {"cls": "BO", "code": "snip", "ev": json.dumps({"path": "src/Order.java", "start_line": 1, "end_line": 1, "snippet": "class User"})},
            {"cls": "BO", "code": "escape", "ev": json.dumps({"path": "../e.db", "start_line": 1, "end_line": 1})},
            {"cls": "BO", "code": "missing"},
            {"cls": "BO", "code": "garbage", "ev": "not json"},
        ])
        d = mm.check_evidence(db, str(repo))
        self.assertEqual(d["counts"], {"ok": 2, "missing": 1, "unparseable": 1, "broken": 4})
        self.assertEqual(mm.main(["check-evidence", db, "--repo", str(repo)]), 1)


class TestScore(Base):
    def setUp(self):
        super().setUp()
        self.db = str(self.tmp / "s.db")
        make_db(self.db, [
            {"cls": "BO", "code": "order", "name": "订单", "meta": {"owner": "trade"}},
            {"cls": "BO", "code": "user", "name": "用户"},
            {"cls": "BO", "code": "util", "name": "工具类"},
            {"cls": "BO", "code": "new", "name": "未判定"},
        ], [("BO:order", "BO:user")])
        self.gold = self.write("gold.json", {
            "nodes": {
                "positive": [
                    {"class_code": "BO", "code": "order", "fields": {"name": "订单", "metadata_content.owner": "sales"}},
                    {"class_code": "BO", "code": "user"},
                    {"class_code": "BO", "code": "refund"}],
                "negative": [{"class_code": "BO", "code": "util", "reason": "技术类，不是业务对象"}]},
            "relations": {"positive": [{"source": ["BO", "order"], "target": ["BO", "user"]}]}})

    def test_metrics(self):
        d = mm.score(self.db, str(self.gold))
        bo = d["per_class"]["BO"]
        self.assertEqual((bo["true_positive"], bo["false_positive"], bo["unjudged"]), (2, 1, 1))
        self.assertEqual(bo["recall"], round(2 / 3, 4))
        self.assertEqual(bo["precision_judged"], round(2 / 3, 4))
        self.assertEqual(d["missed"], ["BO:refund"])
        self.assertEqual(d["unjudged"], ["BO:new"])
        self.assertEqual(d["overall"]["field_accuracy"], 0.5)
        self.assertEqual(d["field_mismatches"][0]["field"], "metadata_content.owner")
        self.assertEqual(d["relations"]["recall"], 1.0)

    def test_bar_and_candidates(self):
        cands = self.write("cands.json", [{"class_code": "BO", "code": c} for c in ("order", "user", "refund", "pay")])
        d = mm.score(self.db, str(self.gold), str(cands))
        self.assertEqual(d["candidate_coverage"]["coverage"], 0.5)
        fails = mm.check_bar(d, {"recall": 0.6, "precision_judged": 0.9, "coverage": 0.4,
                                 "per_class": {"BO": {"field_accuracy": 0.9}, "GHOST": {"recall": 0.5}}})
        self.assertEqual(len(fails), 3)  # 精确率、BO 字段准确率、GHOST 无法计算
        code = mm.main(["score", self.db, "--gold", str(self.gold), "--bar", '{"recall": 0.5}'])
        self.assertEqual(code, 0)
        sectioned = self.write("bar.json", {"score": {"recall": 0.9}, "flow_completeness": 1.0})
        self.assertEqual(mm.main(["score", self.db, "--gold", str(self.gold), "--bar", str(sectioned)]), 1)

    def test_contradictory_gold(self):
        bad = self.write("bad.json", {"nodes": {"positive": [{"class_code": "BO", "code": "x"}],
                                                "negative": [{"class_code": "BO", "code": "x"}]}})
        with self.assertRaises(SystemExit):
            mm.score(self.db, str(bad))


class TestLedger(Base):
    def test_reconcile(self):
        db = str(self.tmp / "l.db")
        make_db(db, [{"cls": "MQ", "code": "a"}, {"cls": "MQ", "code": "b"}, {"cls": "MQ", "code": "stray"}])
        p = self.tmp / "ledger.jsonl"
        p.write_text("\n".join(json.dumps(r) for r in [
            {"candidate": 1, "state": "failed", "reason": "timeout"},
            {"candidate": 1, "state": "stored", "key": "MQ:a"},  # 重试成功，覆盖失败记录
            {"candidate": 2, "state": "stored", "key": "MQ:b"},
            {"candidate": 3, "state": "rejected", "reason": "内部消息"},
            {"candidate": 4, "state": "analyzing"},
            {"candidate": 5, "state": "failed", "reason": "parse error"},
            {"candidate": 6, "state": "stored", "key": "MQ:ghost"},
        ]), encoding="utf-8")
        d = mm.ledger(str(p), db)
        self.assertEqual(d["candidates"], 6)
        self.assertEqual(d["open"], ["4"])
        self.assertEqual([f["candidate"] for f in d["failed"]], [5])
        self.assertEqual(d["retried"], ["1"])
        self.assertEqual(d["stored_missing_in_db"], ["MQ:ghost"])
        self.assertEqual(d["db_untracked"], ["MQ:stray"])
        self.assertEqual(d["flow_completeness"], round(4 / 6, 4))
        self.assertFalse(mm.ledger_ok(d))

    def test_clean_ledger_passes(self):
        db = str(self.tmp / "ok.db")
        make_db(db, [{"cls": "MQ", "code": "a"}])
        p = self.write("ledger.json", [{"candidate": "x", "state": "stored", "key": "MQ:a"},
                                       {"candidate": "y", "state": "rejected", "reason": "r"}])
        self.assertEqual(mm.main(["ledger", str(p), "--db", db]), 0)


class TestCrosscheck(Base):
    def test_estimate_and_disagreements(self):
        a = {f"MQ:{i}" for i in range(80)}
        b = {f"MQ:{i}" for i in range(5, 95)}  # 重合 75
        d = mm.crosscheck({"static": a, "llm": b})
        p = d["pairs"][0]
        self.assertEqual((p["a"], p["b"]), ("llm", "static"))  # 来源按名称排序
        self.assertEqual((p["n_a"], p["n_b"], p["overlap"], p["union"]), (90, 80, 75, 95))
        self.assertAlmostEqual(p["estimated_total"], 96.0, delta=0.5)
        self.assertEqual(len(d["disagreements"]), 20)
        d2 = mm.crosscheck({"static": a, "llm": b}, judged={"MQ:0", "MQ:1"})
        self.assertEqual(len(d2["disagreements"]), 18)

    def test_cli_with_db_source(self):
        db = str(self.tmp / "c.db")
        make_db(db, [{"cls": "MQ", "code": "a"}, {"cls": "MQ", "code": "b"}, {"cls": "BO", "code": "z"}])
        ext = self.write("ext.json", [{"class_code": "MQ", "code": "a"}, {"class_code": "MQ", "code": "c"}])
        code = mm.main(["crosscheck", "--source", f"registry={ext}", "--db", f"output={db}", "--class", "MQ"])
        self.assertEqual(code, 0)
        d = mm.crosscheck({"registry": {"MQ:a", "MQ:c"}, "output": {"MQ:a", "MQ:b"}})
        self.assertEqual([x["key"] for x in d["disagreements"]], ["MQ:b", "MQ:c"])


class TestSample(Base):
    def test_deterministic_and_excludes(self):
        db = str(self.tmp / "p.db")
        make_db(db, [{"cls": "MQ", "code": str(i)} for i in range(30)] + [{"cls": "BO", "code": "x"}])
        s1 = mm.sample(db, 5, seed=7)
        s2 = mm.sample(db, 5, seed=7)
        self.assertEqual(s1["sample"], s2["sample"])
        self.assertEqual(len(s1["sample"]["MQ"]), 5)
        self.assertEqual(len(s1["sample"]["BO"]), 1)
        s3 = mm.sample(db, 50, seed=7, classes=["MQ"], exclude={"MQ:0"})
        self.assertEqual(len(s3["sample"]["MQ"]), 29)


class TestContractDiff(Base):
    def contracts(self, root, items):
        for c in items:
            self.write(f"{root}/{c['skill']}/contract.json", c)
        return str(self.tmp / root)

    BASE = [
        {"skill": "db-init", "role": "gate", "consumes": ["metamodel"]},
        {"skill": "mine-bo", "consumes": ["db-init"], "writes_tables": ["metagraph_node"],
         "produces": {"classes": ["BO"], "node_fields": ["name", "tags"]}},
        {"skill": "mine-rel", "consumes": ["db-init", "class:BO"], "writes_tables": ["metagraph_relation"],
         "produces": {"classes": [], "relations": [{"from": "BO", "to": "BO"}]}},
        {"skill": "mine-api", "consumes": ["db-init"], "writes_tables": ["metagraph_node"],
         "produces": {"classes": ["API"]}},
    ]

    def test_impl_only_change_closure_follows_class_consumers(self):
        old = self.contracts("old", self.BASE)
        new = self.contracts("new", self.BASE)
        d = mm.contract_diff(mm.load_contract_dir(old), mm.load_contract_dir(new), ["mine-bo"])
        self.assertEqual(d["changes"], [])
        self.assertEqual(d["closure"], ["mine-bo", "mine-rel"])  # mine-api 不受影响

    def test_gate_change_reaches_all_writers(self):
        old = self.contracts("old", self.BASE)
        new = self.contracts("new", self.BASE)
        d = mm.contract_diff(mm.load_contract_dir(old), mm.load_contract_dir(new), ["db-init"])
        self.assertEqual(d["closure"][0], "db-init")
        self.assertEqual(set(d["closure"]), {"db-init", "mine-bo", "mine-rel", "mine-api"})

    def test_breaking_overlap_and_new_skill(self):
        old = self.contracts("old", self.BASE)
        changed = json.loads(json.dumps(self.BASE))
        changed[1]["produces"]["node_fields"] = ["name"]  # 删除 tags
        changed.append({"skill": "mine-bo-v2", "consumes": ["db-init"], "writes_tables": ["metagraph_node"],
                        "produces": {"classes": ["BO"]}})
        new = self.contracts("new", changed)
        d = mm.contract_diff(mm.load_contract_dir(old), mm.load_contract_dir(new))
        kinds = {c["kind"] for c in d["changes"]}
        self.assertEqual(kinds, {"skill_added", "field_removed", "output_overlap"})
        self.assertEqual(d["overlaps"][0]["producers"], ["mine-bo", "mine-bo-v2"])
        self.assertIn("mine-rel", d["closure"])
        self.assertEqual(mm.main(["contract-diff", "--old", old, "--new", new]), 1)

    def test_cycle_detected(self):
        items = json.loads(json.dumps(self.BASE))
        items[1]["consumes"].append("mine-rel")  # mine-bo 读 mine-rel，而 mine-rel 读 BO
        old = self.contracts("old", self.BASE)
        new = self.contracts("new", items)
        d = mm.contract_diff(mm.load_contract_dir(old), mm.load_contract_dir(new))
        self.assertTrue(d["cycle"])
        self.assertEqual(d["closure"], [])


class TestCompare(Base):
    def test_gains_losses_majority(self):
        gold = self.write("gold.json", {"nodes": {
            "positive": [{"class_code": "BO", "code": "order", "fields": {"name": "订单"}},
                         {"class_code": "BO", "code": "user"},
                         {"class_code": "BO", "code": "pay"}],
            "negative": [{"class_code": "BO", "code": "util"}]}})

        def runs(prefix, specs):
            paths = []
            for i, nodes in enumerate(specs):
                p = str(self.tmp / f"{prefix}{i}.db")
                make_db(p, nodes)
                paths.append(p)
            return paths

        order_bad = {"cls": "BO", "code": "order", "name": "order"}
        order_ok = {"cls": "BO", "code": "order", "name": "订单"}
        user = {"cls": "BO", "code": "user"}
        pay = {"cls": "BO", "code": "pay"}
        util = {"cls": "BO", "code": "util"}
        new = {"cls": "BO", "code": "new"}
        # 主线：order 字段错，user 稳定，util 误收，pay 只在 1/3 次出现（多数原则下算漏挖）
        a = runs("a", [[order_bad, user, util, pay], [order_bad, user, util], [order_bad, user, util]])
        # 提案：order 字段修好，util 不再误收，user 丢了（退化），pay 稳定找回，新增未判定 new
        b = runs("b", [[order_ok, pay, new], [order_ok, pay, new], [order_ok, pay, user]])
        d = mm.compare(a, b, str(gold))
        gains = {x["key"]: (x["a"], x["b"]) for x in d["nodes"]["gains"]}
        self.assertEqual(gains, {"BO:order": ("field_wrong", "ok"), "BO:pay": ("missed", "ok"),
                                 "BO:util": ("false_positive", "ok")})
        self.assertEqual([x["key"] for x in d["nodes"]["losses"]], ["BO:user"])
        self.assertEqual([x["key"] for x in d["nodes"]["new_unjudged"]], ["BO:new"])
        self.assertEqual(d["per_class"]["BO"], {"gains": 3, "losses": 1, "new_unjudged": 1})
        unstable = {x["key"] for x in d["nodes"]["unstable"]}
        self.assertEqual(unstable, {"BO:pay", "BO:user", "BO:new"})
        self.assertEqual(mm.main(["compare", "--a", *a, "--b", *b, "--gold", str(gold), "--fail-on-loss"]), 1)


class TestStale(Base):
    def test_intersection_and_fixture_move(self):
        root = self.tmp / "c"
        for c in TestContractDiff.BASE:
            self.write(f"c/{c['skill']}/contract.json", c)
        contracts = mm.load_contract_dir(str(root))
        reports = [
            {"_path": "r-bo", "metamodel_version": "v1", "fixtures": {"f1": "aaa"}, "closure": ["mine-bo", "mine-rel"]},
            {"_path": "r-api", "metamodel_version": "v1", "fixtures": {"f1": "aaa"}, "closure": ["mine-api"]},
            {"_path": "r-api-f2", "metamodel_version": "v1", "fixtures": {"f2": "old"}, "closure": ["mine-api"]},
        ]
        target = {"metamodel_version": "v2", "fixtures": {"f1": "aaa", "f2": "new"}}
        d = mm.stale(reports, target, {"mine-bo"}, contracts)
        self.assertEqual(d["closure"], ["mine-bo", "mine-rel"])
        stale = {x["report"]: x["rerun"] for x in d["stale"]}
        self.assertEqual(stale, {"r-bo": ["mine-bo", "mine-rel"], "r-api-f2": ["mine-api"]})
        valid = d["valid"][0]
        self.assertEqual(valid["report"], "r-api")
        self.assertIn("结论保留", valid["reasons"][0])

    def test_gate_change_invalidates_everything(self):
        for c in TestContractDiff.BASE:
            self.write(f"c/{c['skill']}/contract.json", c)
        contracts = mm.load_contract_dir(str(self.tmp / "c"))
        reports = [{"_path": "r", "closure": ["mine-api"]}]
        d = mm.stale(reports, {}, {"db-init"}, contracts)
        self.assertEqual([x["report"] for x in d["stale"]], ["r"])


if __name__ == "__main__":
    unittest.main()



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
        return mm.artifact_diff.artifact_diff(a, b, dyn_min_keys=3, **kw)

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
        pend = mm.artifact_diff.pending(d)
        groups = {g["group"]: (g["a"], g["b"]) for g in pend["groups"]}
        # 同类剩余：API（不是口径变化，也要判断）、MQ；只在一边的类合成跨类组
        self.assertEqual(groups["API"], (1, 1))
        self.assertEqual(groups["MQ"], (2, 6))
        self.assertEqual(groups[mm.artifact_diff.CROSS], (1, 1))
        self.assertEqual({x["key"] for x in pend["reverse"]},
                         {"API:DF_old", "MQ:AConsumer_begin", "MQ:BProcessor_process", "Job:InvoiceSync"})
        self.assertEqual(len(pend["forward"]), 8)

    def test_candidates_use_words_mentions_and_neighbors(self):
        pend = mm.artifact_diff.pending(self.run_diff())
        rev = {x["key"]: x for x in pend["reverse"]}
        top = rev["MQ:AConsumer_begin"]["candidates"][0]
        self.assertEqual(top["key"], "MQ:T_TOPIC_1")       # 旧消费者的 metadata 里写着这个 topic
        self.assertTrue(top["mentions_code"])
        job = rev["Job:InvoiceSync"]["candidates"][0]     # 类改了名：Job → Task
        self.assertEqual(job["key"], "Task:invoice_sync")
        self.assertIn("invoice", job["shared_words"])
        self.assertEqual(job["shared_neighbors"], ["Page:p1"])
        self.assertLessEqual(len(rev["MQ:BProcessor_process"]["candidates"]), 5)

    def test_merge_and_related_mapping(self):
        ad = mm.artifact_diff
        fw = [{"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "代码里订阅了它"},
              {"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same", "reason": "同名"},
              {"a": "API:DF_old", "b": "API:new_only", "kind": "same", "reason": "猜的"}]
        rv = [{"a": "MQ:AConsumer_begin", "b": "MQ:T_TOPIC_1", "kind": "related", "reason": "订阅"},
              {"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same", "reason": "同名同邻居"}]
        existing = [{"a": "MQ:BProcessor_process", "b": "MQ:T_TOPIC_2", "kind": "related", "source": "人工",
                     "confidence": "confirmed", "reason": ""}]
        m = {(x["a"], x["b"]): x for x in ad.merge_matches(fw, rv, existing)}
        self.assertEqual(m[("MQ:BProcessor_process", "MQ:T_TOPIC_2")]["confidence"], "confirmed")
        self.assertEqual((m[("Job:InvoiceSync", "Task:invoice_sync")]["kind"],
                          m[("Job:InvoiceSync", "Task:invoice_sync")]["confidence"]), ("same", "疑似（两次一致）"))
        self.assertEqual((m[("API:DF_old", "API:new_only")]["kind"],
                          m[("API:DF_old", "API:new_only")]["confidence"]), ("related", "疑似（不稳定）"))
        d = self.run_diff(mapping=list(m.values()))
        self.assertEqual(self.node(d, "Job:InvoiceSync")["b"], "Task:invoice_sync")   # same 参与逐节点比较
        n = self.node(d, "MQ:AConsumer_begin")
        self.assertEqual((n["status"], n["links"][0]["key"]), ("related", "MQ:T_TOPIC_1"))
        self.assertEqual(self.node(d, "MQ:T_TOPIC_1")["status"], "related")
        self.assertNotIn("MQ:AConsumer_begin", {x["key"] for x in mm.artifact_diff.pending(d)["reverse"]})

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
        self.assertTrue(mm.artifact_diff.artifact_diff(a, b)["blocked"])

    def test_cli_writes_html_pending_json(self):
        a, b = self.build()
        out = {k: self.tmp / f"r.{k}" for k in ("html", "json", "md")}
        pend, summ = self.tmp / "pending.json", self.tmp / "s.md"
        summ.write_text("- MQ 口径换了", encoding="utf-8")
        code = mm.main(["artifact-diff", a, b, "--html", str(out["html"]), "--json", str(out["json"]), "--md", str(out["md"]),
                        "--pending", str(pend), "--summary", str(summ), "--dyn-min-keys", "3"])
        self.assertEqual(code, 0)
        page = out["html"].read_text(encoding="utf-8")
        self.assertIn("数量总览", page)
        self.assertIn("MQ 口径换了", page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertIn("nodes", json.loads(out["json"].read_text(encoding="utf-8")))
        self.assertIn("待模型判断的节点", out["md"].read_text(encoding="utf-8"))
        self.assertEqual(len(json.loads(pend.read_text(encoding="utf-8"))["reverse"]), 4)
        self.assertNotIn("forward", json.loads(out["json"].read_text(encoding="utf-8"))["matching"])
        fw, rv, mp = self.tmp / "fw.json", self.tmp / "rv.json", self.tmp / "mapping.json"
        fw.write_text(json.dumps([{"a": "Job:InvoiceSync", "b": "Task:invoice_sync", "kind": "same"}]), encoding="utf-8")
        rv.write_text("[]", encoding="utf-8")
        self.assertEqual(mm.main(["artifact-merge", "--forward", str(fw), "--reverse", str(rv), "-o", str(mp)]), 0)
        self.assertEqual(json.loads(mp.read_text(encoding="utf-8"))[0]["confidence"], "疑似（不稳定）")
