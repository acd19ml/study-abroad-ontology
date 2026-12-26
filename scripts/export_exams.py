"""导出确认过的考题（observe.md 3.4）：uv run python scripts/export_exams.py 目录。DATABASE_URL 指向数据库。"""
import json
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.main import PROJECTION  # noqa: E402
from server.observe import export  # noqa: E402
from server.observe.topics import Topics  # noqa: E402
from server.projection import Projection  # noqa: E402
from server.semantic import Semantic  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("用法：uv run python scripts/export_exams.py 目录")
    p = Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        done = export.write(c, Path(sys.argv[1]), Topics(Semantic(p.semantic_index(), p.version)))
    print(f"已导出 {len(done)} 题。放进评测样本之前，核对没有真实资料。" + "".join(f"\n{x}" for x in done))


if __name__ == "__main__":
    main()
