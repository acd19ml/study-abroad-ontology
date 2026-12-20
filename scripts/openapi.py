"""输出后端的 OpenAPI（前端据此生成类型，web/package.json 的 gen:api）。不连数据库。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.main import create_app  # noqa: E402

print(json.dumps(create_app("postgresql://unused/none").openapi(), ensure_ascii=False, indent=1))
