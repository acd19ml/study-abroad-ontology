"""输出后端的 OpenAPI（前端据此生成类型，web/package.json 的 gen:api）。不连数据库。
--check：据此现生成一份前端类型，与入库的 web/src/gen/api.d.ts 比较，不一致时退出非零（门禁）。"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.main import create_app  # noqa: E402


def check(text: str) -> None:
    with tempfile.TemporaryDirectory() as d:
        spec, types = Path(d) / "openapi.json", Path(d) / "api.d.ts"
        spec.write_text(text, encoding="utf-8")
        subprocess.run(["npx", "openapi-typescript", str(spec), "-o", str(types)], cwd=ROOT / "web", check=True, capture_output=True)
        if types.read_text(encoding="utf-8") != (ROOT / "web/src/gen/api.d.ts").read_text(encoding="utf-8"):
            sys.exit("web/src/gen/api.d.ts 与后端接口不一致：在 web/ 下运行 npm run gen:api 后一起提交")


spec_text = json.dumps(create_app("postgresql://unused/none").openapi(), ensure_ascii=False, indent=1)
if "--check" in sys.argv[1:]:
    check(spec_text)
else:
    print(spec_text)
