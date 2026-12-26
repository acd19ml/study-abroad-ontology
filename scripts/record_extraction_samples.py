"""录“AI 提取背景事实”的评测样例（工单 07，Q-238）：对 tests/modules/data/extraction/inputs.json 中的虚构文本各调用一次大模型，
把回答原样存为 <id>.json，自动测试回放它们，不调用真实接口。会花钱：改提示词后经用户同意再重录。

运行：LLM_BASE_URL=… LLM_API_KEY=… LLM_MODEL=… uv run python scripts/record_extraction_samples.py [样例 ID …]
用量记入 DATABASE_URL 所指库的 llm_call。
"""
import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import llm  # noqa: E402
from server.student_profile import extract  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "tests" / "modules" / "data" / "extraction"


class Tap(httpx.HTTPTransport):
    """记下发出的请求和收到的回答内容。"""
    def handle_request(self, request):
        self.sent = json.loads(request.content)
        r = super().handle_request(request)
        r.read()
        self.content = r.json()["choices"][0]["message"]["content"] if r.status_code == 200 else None
        return r


def main(only):
    cfg = llm.Config.from_env()
    if cfg is None:
        sys.exit("没有配置 LLM_BASE_URL、LLM_API_KEY、LLM_MODEL")
    db = os.environ.get("DATABASE_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    for case in json.loads((DATA / "inputs.json").read_text(encoding="utf-8")):
        if only and case["id"] not in only:
            continue
        tap = Tap()
        run = extract.ai_provider(llm.Llm(cfg, db, transport=tap, names=lambda conn, name=case["name"]: {name: "学生-000000"}))
        try:
            out = run({"原文": case["text"], "已有背景事实": case["existing"]})
        except llm.LlmError as ex:
            print(case["id"], "失败：", ex, "\n原文回答：", getattr(tap, "content", None))
            continue
        sent = json.dumps(tap.sent, ensure_ascii=False)
        assert case["name"] not in sent and "13812345678" not in sent, "去标识没有生效"
        (DATA / f"{case['id']}.json").write_text(json.dumps({"id": case["id"], "model": cfg.model("extract_facts"),
                                                             "response": tap.content}, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
        print(case["id"], json.dumps(out, ensure_ascii=False)[:600])


if __name__ == "__main__":
    main(set(sys.argv[1:]))
