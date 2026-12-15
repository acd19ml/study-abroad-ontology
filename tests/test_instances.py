"""读业务数据（US-1805）：在按 backend/db/schema.sql 建的临时库上检查标识、关系和按口径算出的事实。不调用大模型。"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/agent"))
from instances import Instances  # noqa: E402

C = "'2026-12-15','2026-12-15','t','m'"
ROWS = [
    f"INSERT INTO program (id, school, program_name, created_at, updated_at, updated_by, model_version) VALUES ('p','港湾大学','市场营销理学硕士',{C})",
    f"INSERT INTO program_requirement (id, program_id, season, ps_word_limit, ps_limit_certainty, created_at, updated_at, updated_by, model_version) VALUES ('r','p','2027',500,'found',{C})",
    f"INSERT INTO student (id, name, created_at, updated_at, updated_by, model_version) VALUES ('s','林可',{C})",
    f"INSERT INTO application (id, student_id, program_requirement_id, status, created_at, updated_at, updated_by, model_version) VALUES ('a','s','r','preparing',{C})",
    f"INSERT INTO ps_document (id, application_id, created_at, updated_at, updated_by, model_version) VALUES ('d','a',{C})",
    f"INSERT INTO ps_version (id, ps_document_id, version_no, status, word_count, created_at, updated_at, updated_by, model_version) VALUES ('v1','d',1,'check_failed',620,{C})",
    f"INSERT INTO ps_version (id, ps_document_id, version_no, status, word_count, created_at, updated_at, updated_by, model_version) VALUES ('v2','d',2,'pending_check',480,{C})",
]


class InstancesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db = Path(tempfile.mkdtemp()) / "t.db"
        con = sqlite3.connect(db)
        con.executescript((ROOT / "backend/db/schema.sql").read_text(encoding="utf-8"))
        for r in ROWS:
            con.execute(r)
        con.commit()
        con.close()
        cls.I = Instances(db)

    def test_label_from_identity(self):
        r = self.I.list("申请", {"object": "学生", "id": "s"})
        self.assertEqual(r["结果"][0]["标识"], "林可 · 港湾大学 · 市场营销理学硕士 · 2027")
        self.assertEqual(r["结果"][0]["状态"], "准备中")

    def test_related_collection_and_facts(self):
        vs = self.I.list("PS 版本", {"object": "PS 稿件", "id": "d"})["结果"]
        self.assertEqual([v["id"] for v in vs], ["v1", "v2"])
        g1, g2 = self.I.get("PS 版本", "v1"), self.I.get("PS 版本", "v2")
        self.assertEqual(g1["业务事实"]["是当前版本"], "否")
        self.assertEqual(g2["业务事实"]["是当前版本"], "是")
        self.assertEqual(g1["业务事实"]["是否超长"], "是")   # 620 > 500，按模型口径算出
        self.assertEqual(g2["业务事实"]["是否超长"], "否")
        self.assertEqual(g1["成员"]["状态"], "检查不合格")

    def test_unknown(self):
        self.assertIn("错误", self.I.list("不存在的对象"))
        self.assertIn("错误", self.I.get("PS 版本", "nope"))


if __name__ == "__main__":
    unittest.main()
