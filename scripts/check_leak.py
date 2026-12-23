"""泄题检查（docs/design/architecture.md 第 4 节，白皮书 10.7）：答题方能看到的内容里不得出现金标。

查两样：金标题号；金标题目、结论、要点中连续 10 个字以上的原文片段。
范围：server/、web/ 下的代码与投影，以及问 AI 加载后的工具描述与系统提示（内容取自模型，要按实际生成的文字查）。
"""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
N = 10


def golden_fragments():
    frags = set()
    for f in (ROOT / "evals/golden").glob("dev-*.yaml"):
        for q in yaml.safe_load(f.read_text(encoding="utf-8"))["questions"]:
            texts = [q.get("question") or "", q.get("conclusion") or ""] + [str(x) for x in q.get("must_include") or []]
            for t in texts:
                t = re.sub(r"\s+", "", t)
                frags.update(t[i:i + N] for i in range(0, max(0, len(t) - N + 1)))
    # BA-L1 本身是答题方可读的知识：同样出现在模型源中的片段不算泄题（工单 04：投影进入 server/ 后，模型名称与金标措辞重合）。
    # GLOSSARY.md 是 BA-L1 术语的定义处，投影的语义服务索引收入其定义（Q-245 第 3 项），同样不算。
    sources = sorted((ROOT / "model/contexts").rglob("*.yaml")) + [ROOT / "GLOSSARY.md"]
    model = re.sub(r"\s+", "", "".join(f.read_text(encoding="utf-8") for f in sources))
    return {f for f in frags if f not in model}


def main():
    sys.path.insert(0, str(ROOT))
    from server.ask_ai import tools
    from server.main import PROJECTION
    from server.projection import Projection
    from server.semantic import Semantic
    p = Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
    semantic = Semantic(p.semantic_index(), p.version, released=set(p.activities()))
    specs = tools.build(p, semantic, "", None)  # 只生成描述，不连库
    sources = {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8")
               for root in ("server", "web") if (ROOT / root).exists()
               for p in sorted((ROOT / root).rglob("*")) if p.suffix in (".py", ".ts", ".tsx", ".md", ".txt", ".json")
               and not {"node_modules", "dist", "__pycache__"} & set(p.parts)}
    sources["工具描述（加载后）"] = "\n".join(map(str, specs))
    sources["系统提示（加载后）"] = tools.system_prompt(p, semantic)([])
    frags, hits = golden_fragments(), []
    for name, text in sources.items():
        for m in re.finditer(r"GS-\d{3}", text):
            hits.append(f"{name}: 题号 {m.group(0)}")
        flat = re.sub(r"\s+", "", text)
        found = sorted({flat[i:i + N] for i in range(len(flat) - N + 1)} & frags)
        hits += [f"{name}: 金标原文片段「{x}」" for x in found[:5]]
    for h in hits:
        print(h)
    print(f"泄题 {len(hits)} 处")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
