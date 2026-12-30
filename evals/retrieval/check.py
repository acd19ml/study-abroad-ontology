"""定义检索的评测（语义服务设计 5.6，Q-335）：EMBED_MODEL=var/models/bge-small-zh-v1.5 uv run python evals/retrieval/check.py [--accept]

改了定义的文字、别名、向量模型或检索方法后运行。列出每个没有找到的说法、原因和改法；以前找得到、现在找不到的，返回失败。
--accept：把这次找到的说法记为以后比较的基准（found.txt）。
"""
import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server.semantic import Semantic  # noqa: E402
from server.semantic.vectors import Encoder  # noqa: E402

HERE = Path(__file__).parent
FOUND = HERE / "found.txt"
HOW = {"literal": "字面相同", "paraphrase": "说法不同", "describe": "描述"}


def queries() -> list[dict]:
    return yaml.safe_load((HERE / "queries.yaml").read_text(encoding="utf-8"))["queries"]


def load(encoder) -> Semantic:
    d = json.loads((ROOT / "server/projection/data/projection.json").read_text(encoding="utf-8"))
    return Semantic(d["semantic"], d["version"], encoder=encoder)


def halves(qs: list[dict]) -> dict[str, str]:
    """同一类说法按哈希排序后交替分成两半：调整时只看 dev，结论看 test。"""
    out = {}
    for how in {q["how"] for q in qs}:
        same = sorted((q for q in qs if q["how"] == how), key=lambda q: hashlib.md5(q["q"].encode()).digest())
        out |= {q["q"]: ("dev", "test")[i % 2] for i, q in enumerate(same)}
    return out


def main() -> int:
    from server.observe.lookup import CAUSES, cause
    sem, qs = load(Encoder.from_env()), queries()
    if unknown := {w for q in qs for w in q["want"] if w not in sem.nodes}:
        print("评测集中的编号在业务语义模型中没有：" + "、".join(sorted(unknown)))
        return 1
    part, found, missed = halves(qs), [], []
    for q in (q for q in qs if q["want"]):
        got = [c["id"] for c in sem.locate(q["q"])["candidates"]]
        (found if set(got) & set(q["want"]) else missed).append(q)
    for how, name in HOW.items():
        print(f"{name}：找到 {sum(q['how'] == how for q in found)}/{sum(q['how'] == how and bool(q['want']) for q in qs)}")
    print(f"留出的一半：找到 {sum(part[q['q']] == 'test' for q in found)}/{sum(part[q['q']] == 'test' and bool(q['want']) for q in qs)}\n")
    names = {x["key"]: x for x in CAUSES}
    for q in missed:
        why = names[cause(sem, q["want"], [{"keyword": q["q"], "kinds": None, "found": []}], set(), None)]
        print(f"没有找到“{q['q']}”，应为“{sem.full_name(q['want'][0])}”。{why['name']} → {why['does']}")
    if "--accept" in sys.argv:
        FOUND.write_text("\n".join(sorted(q["q"] for q in found)) + "\n", encoding="utf-8")
    before = set(FOUND.read_text(encoding="utf-8").splitlines()) if FOUND.exists() else set()
    lost = sorted(before & {q["q"] for q in missed})
    if lost:
        print("\n以前找得到，现在找不到：" + "、".join(lost))
    return bool(lost)


if __name__ == "__main__":
    raise SystemExit(main())
