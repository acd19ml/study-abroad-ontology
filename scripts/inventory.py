"""生成各模块的清单：uv run python scripts/inventory.py [--check]。不带 --check 时写入文档，带上时只核对。"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs/design/implementation/generated/inventory.md"


def gaps(app, check: bool) -> list[str]:
    """核对清单，返回对不上的说明；check 为假时把清单写入文档。"""
    from server.gate import inventory
    found, wrong = inventory.build(app, app.openapi(), yaml.safe_load((ROOT / "config/technical.yaml").read_text(encoding="utf-8")), ROOT)
    wrong += inventory.modules((ROOT / "docs/design/architecture/backend.md").read_text(encoding="utf-8"), found, ROOT / "server")
    text = inventory.render(found)
    if not check:
        OUT.write_text(text, encoding="utf-8")
    elif not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
        wrong.append("清单与代码不一致，运行 uv run python scripts/inventory.py")
    return wrong


def main() -> int:
    from server.main import create_app
    wrong = gaps(create_app(llm_client=None), "--check" in sys.argv)
    print("\n".join(wrong) or f"已核对 {OUT.relative_to(ROOT)}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
