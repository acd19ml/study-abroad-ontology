"""问题类型（模块设计 observe.md 3.6）：由回答用到的模型元素所属的业务能力得出。B 类，不含业务内容。

元素归到哪项能力由业务语义模型决定；查询时计算，不保存，模型改了划分后全部时段用同一口径。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import yaml

LIMITS = Path(__file__).resolve().parents[2] / "config" / "ask-limits.yaml"
DEFAULT = "default"

# 一次提问的类型：先取回答用到的元素，没有的取读到的全部元素；最多的一项，相同的取先读到的
JOIN = """
            LEFT JOIN LATERAL (
              SELECT %(areas)s::jsonb ->> (n.node->>'id') AS topic FROM jsonb_array_elements(r.detail->'graph'->'nodes') WITH ORDINALITY n(node, pos)
              WHERE r.kind = 'ask' AND %(areas)s::jsonb ? (n.node->>'id')
              GROUP BY 1 ORDER BY count(*) FILTER (WHERE (n.node->>'used')::boolean) DESC, count(*) DESC, min(n.pos) LIMIT 1) k ON true
            LEFT JOIN run_attribution a ON a.run_id = r.id"""
TOPIC = "coalesce(a.topic, k.topic)"


def limit(field: str) -> str:
    """这一问的类型的标准，SQL。"""
    return f"coalesce(%(limits)s::jsonb #>> ARRAY[{TOPIC}, '{field}'], %(limits)s::jsonb #>> ARRAY['{DEFAULT}', '{field}'])::numeric"


def _most(found: list[str]) -> str | None:
    count = Counter(found)
    return min(count, key=lambda k: (-count[k], k)) if count else None


class Topics:
    def __init__(self, semantic, limits: dict | None = None):
        self.limits = limits or yaml.safe_load(LIMITS.read_text(encoding="utf-8"))
        nodes = semantic.nodes
        self.capabilities = [i for i, n in nodes.items() if n["kind"] == "业务能力"]
        near: dict[str, list[str]] = {}
        for e in semantic.edges:
            near.setdefault(e[0], []).append(e[4])
            near.setdefault(e[4], []).append(e[0])
        direct = {i: c for i, n in nodes.items() if (c := n["fields"].get("capability"))}
        self.of = {i: i for i in self.capabilities} | direct
        for i in nodes:
            if i not in self.of and (c := _most([direct[x] for x in near.get(i, []) if x in direct])):
                self.of[i] = c
        for i, n in nodes.items():
            if i not in self.of and n["owner"] in self.of:
                self.of[i] = self.of[n["owner"]]
        released = {direct[i] for i in semantic.released if i in direct}
        self.choices = [i for i in self.capabilities if i in released] or self.capabilities  # 归因时可以选的

    def args(self) -> dict:
        return {"areas": json.dumps(self.of), "limits": json.dumps(self.limits)}
