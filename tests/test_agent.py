"""语义服务与工具的确定性测试（白皮书 10.7：每层先测后进）。不调用大模型，不花钱。

用模型自己的正反例（model/cases.yaml）检验服务：事实计算与排序规则逐条对上；业务活动的前置条件
不满足的必须拒绝、满足的不得拒绝。规则和决策场景的正反例由 model/validate.py 用同一个表达式求值器检验。
运行：python3 -m unittest discover -s tests
"""
import json
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/agent"))
from semantic import M  # noqa: E402
from tools import TOOLS, call  # noqa: E402

CASES = yaml.safe_load((ROOT / "model/cases.yaml").read_text(encoding="utf-8"))["cases"]


def result_of(r):
    got = r.get("结果")
    if isinstance(got, list):
        got = [x if isinstance(x, str) else x.get("id") for x in got]
    return got


class FactCases(unittest.TestCase):
    def test_facts_and_orderings(self):
        n = 0
        for c in CASES:
            t = c["target"]
            if not (t.startswith("fact.") or "items" in c):
                continue
            sit = {M.el[t]["check"]["among"]: c["items"]} if "items" in c else (c.get("given") or {})
            got, exp = result_of(M.compute_fact(t, sit)), c["expect"]
            with self.subTest(case=c["id"]):
                self.assertTrue(got == exp or (isinstance(got, str) and got.startswith(str(exp))), f"{got!r} != {exp!r}")
            n += 1
        self.assertGreater(n, 40)


class PreconditionCases(unittest.TestCase):
    def test_activity_preconditions(self):
        for c in CASES:
            if not c["target"].startswith("act.") or c["expect"] not in ("满足", "不满足"):
                continue
            verdict = M.check_action(c["target"], c.get("given") or {}).get("判定")
            with self.subTest(case=c["id"]):
                if c["expect"] == "不满足":
                    self.assertEqual(verdict, "拒绝")
                else:
                    self.assertNotEqual(verdict, "拒绝")


class Reads(unittest.TestCase):
    def test_every_element_readable(self):
        for i in M.el:
            if "/" in i or "#" in i:
                continue
            r = json.loads(call("get", {"id": i}))
            with self.subTest(id=i):
                self.assertNotIn("错误", r)
                self.assertNotEqual(r.get("判定"), "未找到")

    def test_unknown_id_says_not_found(self):
        r = json.loads(call("get", {"id": "act.nowhere.nothing"}))
        self.assertTrue("未找到" in json.dumps(r, ensure_ascii=False))

    def test_version_on_every_answer(self):
        self.assertRegex(json.loads(call("browse", {}))["模型版本"], r"^model-v")


class ToolDefinitions(unittest.TestCase):
    def test_names_unique_and_described(self):
        names = [t["name"] for t in TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for t in TOOLS:
            self.assertTrue(t["description"])

    def test_no_golden_ids(self):
        self.assertIsNone(re.search(r"GS-\d{3}", json.dumps(TOOLS, ensure_ascii=False)))


if __name__ == "__main__":
    unittest.main()
