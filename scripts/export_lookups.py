"""把归因中确认过的“没有查到定义”写成定义检索评测集的条目（语义服务设计 5.6）：uv run python scripts/export_lookups.py。DATABASE_URL 指向数据库。

只打印，由人核对没有真实资料、标准答案正确后，加入 evals/retrieval/queries.yaml。
"""
import os
import sys
from pathlib import Path

import psycopg
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.main import create_app  # noqa: E402
from server.observe import draft, export  # noqa: E402

if __name__ == "__main__":
    app = create_app(llm_client=None, ask=None)
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        found = export.lookups(c, draft.leaking(app.state.registry, c))
    known = {x["q"] for x in yaml.safe_load((Path(__file__).resolve().parents[1] / "evals/retrieval/queries.yaml").read_text(encoding="utf-8"))["queries"]}
    new = [x for x in found if x["q"] not in known]
    print(yaml.safe_dump(new, allow_unicode=True, sort_keys=False, default_flow_style=None) if new else "没有新的条目")
