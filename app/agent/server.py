"""本地 HTTP 服务：提问页的后端（切片 1）。只用标准库，只监听本机。

  POST /api/ask       {"question"}            → 回答与运行记录摘要
  POST /api/feedback  {"run_id", "note"}      → 记录“答错了”
  GET  /api/element?id=<元素编号>              → 元素全文（依据链接用）
  其他路径：app/web/dist 下的页面（先在 app/web 运行 npm run build）

运行：python3 app/agent/server.py [端口，默认 8765]；AGENT_FAKE=1 时不调用大模型。
"""
from __future__ import annotations

import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import runtime as R
from semantic import M, ROOT
from tools import call

DIST = ROOT / "app/web/dist"


def summary(rec: dict) -> dict:
    """返回给页面的内容：回答、引用元素的名称和类型、模型版本、耗时、费用。"""
    cited = [{"id": i, "name": M.el[i].get("name", i), "kind": M.kind.get(i, "")} for i in rec["cited"]]
    return {"run_id": rec["run_id"], "answer": rec["answer"], "cited": cited, "model_version": rec["model_version"],
            "llm": rec["llm"], "seconds": rec["seconds"], "cost": rec["cost"], "tool_calls": len(rec["tool_calls"])}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/ask":
                q = (self._body().get("question") or "").strip()
                if not q:
                    return self._json(400, {"error": "问题不能为空"})
                return self._json(200, summary(R.ask(q)))
            if path == "/api/feedback":
                b = self._body()
                if not b.get("run_id"):
                    return self._json(400, {"error": "缺少 run_id"})
                return self._json(200, R.feedback(b["run_id"], b.get("note", ""), b.get("by", "")))
            return self._json(404, {"error": "没有这个接口"})
        except Exception as e:  # 大模型接口失败等，原样告诉页面
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/element":
            i = (parse_qs(u.query).get("id") or [""])[0]
            return self._send(200, call("get", {"id": i}).encode(), "application/json; charset=utf-8")
        f = (DIST / u.path.lstrip("/")).resolve()
        if u.path in ("", "/") or not f.is_file() or DIST.resolve() not in f.parents:
            f = DIST / "index.html"
        if not f.exists():
            return self._send(200, "页面还没构建：在 app/web 下运行 npm install && npm run build".encode(), "text/plain; charset=utf-8")
        return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"http://127.0.0.1:{port}  模型版本 {M.version}  大模型 {R.Endpoint().model or '未配置'}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
