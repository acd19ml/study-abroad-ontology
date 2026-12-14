"""agent 运行时与本地 HTTP 服务的测试，用测试模式（AGENT_FAKE=1），不调用大模型、不花钱。"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["AGENT_FAKE"] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/agent"))
import runtime as R  # noqa: E402
import server as S  # noqa: E402
from semantic import M  # noqa: E402


class Runtime(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        R.RUNS, R.FEEDBACK = self.tmp / "runs", self.tmp / "feedback.jsonl"

    def test_run_record_uses_ids(self):
        name = next(e["name"] for i, e in sorted(M.el.items()) if M.kind[i] == "业务活动")
        rec = R.ask(name)
        saved = json.loads(next(R.RUNS.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(saved["run_id"], rec["run_id"])
        self.assertRegex(saved["model_version"], r"^model-v")
        self.assertTrue(saved["cited"] and all(i in M.el for i in saved["cited"]))
        self.assertTrue(all(set(c) == {"tool", "args", "ids"} for c in saved["tool_calls"]))

    def test_feedback_recorded(self):
        R.feedback("abc", "说明")
        self.assertEqual(json.loads(R.FEEDBACK.read_text(encoding="utf-8"))["run_id"], "abc")

    def test_system_prompt_from_model(self):
        ctx = next(e["name"] for i, e in M.el.items() if M.kind[i] == "限界上下文")
        self.assertIn(ctx, R.system_prompt())


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        R.RUNS, R.FEEDBACK = tmp / "runs", tmp / "feedback.jsonl"
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_ask_feedback_element(self):
        code, a = self.post("/api/ask", {"question": "状态"})
        self.assertEqual(code, 200)
        self.assertTrue(a["run_id"] and a["answer"])
        code, f = self.post("/api/feedback", {"run_id": a["run_id"], "note": ""})
        self.assertEqual((code, f["run_id"]), (200, a["run_id"]))
        some = next(i for i in M.el if "/" not in i)
        with urllib.request.urlopen(f"{self.base}/api/element?id={some}") as r:
            self.assertEqual(json.loads(r.read())["id"], some)

    def test_empty_question_rejected(self):
        self.assertEqual(self.post("/api/ask", {"question": " "})[0], 400)


if __name__ == "__main__":
    unittest.main()
