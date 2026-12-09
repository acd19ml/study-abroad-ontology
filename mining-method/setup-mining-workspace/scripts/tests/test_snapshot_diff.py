"""setup-mining-workspace 脚本的测试。运行：python3 -m unittest discover -b -s <本技能目录>/scripts/tests"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import snapshot_diff as sd  # noqa: E402

DDL = """
CREATE TABLE metagraph_node (metagraph_id INTEGER PRIMARY KEY, code TEXT, class_code TEXT, name TEXT,
  description TEXT, metadata_content TEXT, source_evidence TEXT, delete_flag TEXT DEFAULT 'N', last_update_date TEXT);
CREATE TABLE metagraph_relation (metagraph_rel_id INTEGER PRIMARY KEY, source_metagraph_id INTEGER,
  target_metagraph_id INTEGER, description TEXT, delete_flag TEXT DEFAULT 'N');
"""


def snap(path, nodes, rels=()):
    """nodes: [(class, code, name, meta, sourceType)]，id 按顺序从 1 起；rels: [(源键, 目标键)]。"""
    con = sqlite3.connect(path)
    con.executescript(DDL)
    ids = {}
    for i, (c, code, name, meta, st) in enumerate(nodes, 1):
        ids[f"{c}:{code}"] = i
        ev = json.dumps({"sourceType": st}) if st else None
        con.execute("INSERT INTO metagraph_node VALUES (?,?,?,?,?,?,?,'N',?)",
                    (i, code, c, name, None, json.dumps(meta or {}), ev, f"t{i}"))
    for j, (s, t) in enumerate(rels, 1):
        con.execute("INSERT INTO metagraph_relation VALUES (?,?,?,?,'N')", (j, ids[s], ids[t], "r"))
    con.commit()
    con.close()
    return str(path)


class TestSnapshotDiff(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        base = [("BO", "order", "订单", {"owner": "sales"}, "code"), ("BO", "refund", "退款", {}, "code")]
        self.s0 = snap(self.tmp / "0.db", base)
        # 这一步：新增两个 API、一条关系；改写上游 order 的 owner；删掉 refund；
        # 另有一个 code 只差大小写的新节点，不能和别的节点配上
        self.s1 = snap(self.tmp / "1.db", [
            ("BO", "order", "订单", {"owner": "trade"}, "code"),
            ("API", "getOrder", "查订单", {"path": "/o", "params": [{"name": "id"}]}, "code"),
            ("API", "listOrder", "列订单", {"path": "/l"}, "doc"),
            ("BO", "Refund", "退款", {}, "code")], [("API:getOrder", "BO:order")])

    def test_writes_and_implicit_coupling(self):
        d = sd.diff(sd.load(self.s0), sd.load(self.s1), "mine-api")
        self.assertEqual(d["added"], ["API:getOrder", "API:listOrder", "BO:Refund"])
        self.assertEqual(d["removed"], ["BO:refund"])                      # 只按业务键，不做规范化配对
        self.assertEqual(d["changed"][0]["key"], "BO:order")
        self.assertEqual(d["changed"][0]["entries"],
                         [{"path": "metadata_content.owner", "before": "sales", "after": "trade"}])
        self.assertEqual(d["relations_added"], ["API:getOrder -> BO:order"])

    def test_measured(self):
        m = sd.diff(sd.load(self.s0), sd.load(self.s1))["measured"]
        api = m["classes"]["API"]
        self.assertEqual(api["count"], 2)
        self.assertEqual(api["fill"]["metadata_content.path"], 1.0)
        self.assertEqual(api["fill"]["metadata_content.params[].name"], 0.5)
        self.assertEqual(api["source_types"], {"code": 1, "doc": 1})
        self.assertEqual(m["relation_class_pairs"], [{"source": "API", "target": "BO", "count": 1}])

    def test_overlap_and_cli(self):
        d1, d2, md = self.tmp / "d1.json", self.tmp / "d2.json", self.tmp / "o.md"
        self.assertEqual(sd.main(["diff", self.s0, self.s1, "--skill", "a", "--json", str(d1)]), 0)
        s2 = snap(self.tmp / "2.db", [("BO", "order", "订单", {"owner": "x"}, "code"),
                                      ("API", "getOrder", "查订单 v2", {"path": "/o"}, "code"),
                                      ("API", "listOrder", "列订单", {"path": "/l"}, "doc"),
                                      ("API", "newOne", "新", {}, "code"), ("BO", "Refund", "退款", {}, "code")])
        self.assertEqual(sd.main(["diff", self.s1, s2, "--skill", "b", "--json", str(d2)]), 0)
        self.assertEqual(sd.main(["overlap", str(d1), str(d2), "--json", str(self.tmp / "o.json"), "--md", str(md)]), 0)
        o = json.loads((self.tmp / "o.json").read_text(encoding="utf-8"))
        api = next(c for c in o["classes"] if c["class"] == "API")
        self.assertEqual((api["both"], api["only_1"], api["only_2"]), (1, 1, 1))
        self.assertIn("API:getOrder", api["samples_both"])
        self.assertIn("| API | 1 | 1 | 1 |", md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
