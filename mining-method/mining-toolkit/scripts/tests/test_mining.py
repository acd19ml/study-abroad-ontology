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


REL_TYPED = DDL.replace("description TEXT NOT NULL, metadata_content TEXT NOT NULL DEFAULT '{}', delete_flag",
                        "description TEXT NOT NULL, relation_type TEXT, metadata_content TEXT NOT NULL DEFAULT '{}', delete_flag")
DDL_OLD = REL_TYPED
DDL_NEW = REL_TYPED.replace("tags TEXT,", "labels TEXT,")


class TestArtifactDiff(Base):
    """两个没有版本记录的库：旧库 a，新库 b。"""

    def build(self):
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        old, new = [], []
        for i in range(1, 7):
            old.append({"cls": "BO", "code": f"o{i}", "cols": {"tags": f"t{i}", "description": "订单" if i != 1 else "旧口径"},
                        "meta": {"owner": f"u{i}", "path": f"dom{i}/p{i}", "legacy": "", "secret": f"s{i}"}})
            new.append({"cls": "BO", "code": f"o{i}", "cols": {"labels": f"t{i}", "description": "订单"},
                        "meta": {"owner_team": f"u{i}", "domain": f"dom{i}", "person": f"p{i}"}})
        old += [{"cls": "BE", "code": "x1"}, {"cls": "BE", "code": "x2"},
                {"cls": "BO", "code": "line_v1", "name": "订单项", "ev": json.dumps({"path": "src/Line.java", "start_line": 3})},
                {"cls": "BO", "code": "gone"}, {"cls": "BE", "code": "x2"}]  # 最后一条：旧库重复业务键
        new += [{"cls": "ENT", "code": "x1"}, {"cls": "ENT", "code": "x2"},
                {"cls": "BO", "code": "line_v2", "name": "订单项", "ev": json.dumps({"path": "src/Line.java", "start_line": 40})},
                {"cls": "BO", "code": "fresh"}]
        make_db(a, old, [("BO:o2", "BO:o3", "has"), ("BO:o3", "BO:o4", "has")], ddl=DDL_OLD)
        make_db(b, new, [("BO:o2", "BO:o3", "owns"), ("BO:o3", "BO:o4", "owns"), ("BO:o2", 999, "owns")], ddl=DDL_NEW)
        return a, b

    def field(self, d, name):
        return next(r for r in d["fields"]["rows"] if r["field"] == name)

    def test_alignment_and_probe(self):
        d = mm.artifact_diff(*self.build())
        p = d["probe"]
        self.assertEqual(p["aligned_by"], {"key": 6, "code": 2, "content": 1})
        self.assertEqual(p["path"], ["key", "code", "content"])
        self.assertFalse(p["low_confidence"])
        self.assertEqual(d["alignment"]["pairs"]["BO:line_v1"], ["BO:line_v2", "content"])  # 行号不同不影响

    def test_class_drift_is_rename(self):
        d = mm.artifact_diff(*self.build())
        be = next(c for c in d["classes"]["rows"] if c["class"] == "BE")
        self.assertEqual((be["status"], be["to"]), ("renamed", "ENT"))
        self.assertNotIn("ENT", [c["class"] for c in d["classes"]["rows"]])  # 改名目标不重复报“新增”
        self.assertEqual(be["count_b"], 2)
        self.assertFalse([f for f in d["findings"] if f["layer"] == "item" and f["subject"] == "BE"])  # 不重复报搬家
        self.assertNotIn("source_evidence", [v["field"] for v in d["values"]])  # 行号变化不算值变化

    def test_field_mapping(self):
        d = mm.artifact_diff(*self.build())
        self.assertEqual(self.field(d, "tags")["status"], "renamed")
        self.assertEqual(self.field(d, "tags")["to"], "labels")
        self.assertEqual(self.field(d, "metadata_content.owner")["to"], "metadata_content.owner_team")
        split = self.field(d, "metadata_content.path")
        self.assertEqual((split["status"], sorted(split["to"])),
                         ("split", ["metadata_content.domain", "metadata_content.person"]))
        self.assertEqual(self.field(d, "metadata_content.secret")["status"], "removed")
        self.assertEqual(self.field(d, "metadata_content.legacy")["status"], "removed-empty")

    def test_levels(self):
        d = mm.artifact_diff(*self.build())
        level = {(f["layer"], f["subject"]): f["level"] for f in d["findings"] if f["layer"] != "item"}
        self.assertEqual(level[("field", "metadata_content.secret")], "breaking")
        self.assertEqual(level[("field", "metadata_content.legacy")], "info")  # 本来全空，不报警
        self.assertEqual(level[("field", "tags")], "adapt")
        self.assertEqual(level[("class", "BE")], "adapt")
        gone = next(f for f in d["findings"] if f["layer"] == "item" and "找不到对应" in f["detail"])
        self.assertEqual((gone["subject"], gone["level"]), ("BO", "breaking"))  # BO:gone 没有对应
        self.assertEqual(level[("relation", "关系类型 has")], "adapt")

    def test_values_relations_integrity(self):
        d = mm.artifact_diff(*self.build())
        desc = next(v for v in d["values"] if v["field"] == "description")
        self.assertEqual((desc["changed"], desc["samples"][0]["before"]), (1, "旧口径"))
        self.assertEqual(d["relations"]["type_renamed"], [{"type_a": "has", "type_b": "owns", "share": 1.0}])
        self.assertEqual(d["integrity"]["a"]["duplicate_keys"], ["BE:x2"])
        self.assertEqual(d["integrity"]["b"]["dangling_relations"], 1)
        bo = next(i for i in d["items"] if i["class"] == "BO")
        self.assertEqual((bo["removed"], bo["suspect"], bo["added"]), (1, 1, 1))

    def test_schema_layer(self):
        d = mm.artifact_diff(*self.build())
        node = d["schema"]["common"]["metagraph_node"]
        self.assertEqual([c["column"] for c in node["only_a"]], ["tags"])
        self.assertEqual([c["column"] for c in node["only_b"]], ["labels"])

    def test_uses_downgrades_untouched(self):
        d = mm.artifact_diff(*self.build(), uses={"fields": ["tags"]})
        level = {(f["layer"], f["subject"]): f["level"] for f in d["findings"]}
        self.assertEqual(level[("field", "tags")], "adapt")
        self.assertEqual(level[("field", "metadata_content.secret")], "info")

    def test_low_overlap_and_scope(self):
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        make_db(a, [{"cls": "BO", "code": f"a{i}"} for i in range(4)])
        make_db(b, [{"cls": "BO", "code": f"b{i}"} for i in range(4)])
        d = mm.artifact_diff(a, b)
        self.assertTrue(d["probe"]["low_confidence"])
        self.assertEqual(d["scope"]["a"]["values"]["application_code"], {"APP": 4})
        self.assertEqual(mm.artifact_diff(a, b, filters_b=[("application_code", "OTHER")])["probe"]["count_b"], 0)

    def test_blocked_when_key_columns_missing(self):
        a, b = str(self.tmp / "a.db"), str(self.tmp / "b.db")
        make_db(a, [{"cls": "BO", "code": "x"}])
        con = sqlite3.connect(b)
        con.execute("CREATE TABLE other (id INTEGER)")
        con.close()
        d = mm.artifact_diff(a, b)
        self.assertTrue(d["blocked"])
        self.assertEqual(d["schema"]["tables_only_a"], ["metagraph_node", "metagraph_relation"])

    def test_cli(self):
        a, b = self.build()
        md = self.tmp / "r.md"
        self.assertEqual(mm.main(["artifact-diff", a, b, "--md", str(md), "--min-pairs", "3"]), 0)
        text = md.read_text(encoding="utf-8")
        self.assertIn("## 新库没有对应", text)
        self.assertIn("改读 labels", text)
        self.assertIn("本报告只描述两个库的差异", text)
