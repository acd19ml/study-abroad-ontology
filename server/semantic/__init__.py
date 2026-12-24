"""语义服务（模块设计 semantic.md；Q-245）：读投影中的语义服务索引，提供 locate、describe；元素间的关系由调用方沿 out、inc 读取。

B 类：不含业务内容，元素、名称、别名都来自投影。只给定义，不读实例。
每个返回都带模型版本；调用方给的版本与已加载的不同时返回缺失，不降到当前版本。
"""
from __future__ import annotations

import math
import re

TERM = "业务术语"
MEMBER_KINDS = ("记录属性", "状态")
ROLE, PERMISSION, INTERFACE = "系统角色", "权限", "接口"
ASIDE = (PERMISSION, INTERFACE)  # 与业务活动同名，指明类别时才检索
# 检索时去掉的通用问句用词（沿用原型的一份，按金标消费效果选定）
STOP = ["能不能", "是不是", "可不可以", "什么", "怎么", "怎样", "如何", "可以", "这个", "那个", "一下", "哪些", "哪个",
        "需要", "现在", "已经", "还是", "还没", "吗", "呢", "吧", "啊", "我", "你", "他", "她", "的", "了", "要", "会",
        "还", "是", "有", "在", "和", "就", "都", "先", "把", "给", "帮", "让", "被", "对", "从", "到", "里", "说"]


def bigrams(text: str) -> set[str]:
    """英文词、数字整体为一个词；中文按相邻两字，单字段保留单字。"""
    text = text or ""
    for w in STOP:
        text = text.replace(w, " ")
    out = set()
    for seg in re.split(r"[\s，。、？！：；“”‘’（）()\[\]【】,.?!:;/\"'·]+", text):
        if not seg:
            continue
        out.update(m.lower() for m in re.findall(r"[A-Za-z]+\d*|\d+", seg))
        for part in re.sub(r"[A-Za-z0-9]+", " ", seg).split():
            out.add(part) if len(part) == 1 else out.update(part[i:i + 2] for i in range(len(part) - 1))
    return out


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)


class Semantic:
    def __init__(self, index: dict, version: str, released: set[str] | frozenset = frozenset()):
        self.nodes: dict[str, dict] = index["nodes"]
        self.edges: list = index["edges"]
        self.version = version
        self.released = set(released)
        self.dangling: list = index.get("dangling", [])
        self.out: dict[str, list] = {}
        self.inc: dict[str, list] = {}
        for e in self.edges:
            self.out.setdefault(e[0], []).append(e)
            self.inc.setdefault(e[4], []).append(e)
        self.members: dict[str, list[str]] = {}
        for i, n in self.nodes.items():
            if n["owner"]:
                self.members.setdefault(n["owner"], []).append(i)
        self.idx = {i: (bigrams(" ".join([self.full_name(i), *n["aliases"]])), bigrams(" ".join(_strings(n["fields"]))))
                    for i, n in self.nodes.items()}
        df: dict[str, int] = {}
        for i, (nb, tb) in self.idx.items():
            if self.nodes[i]["kind"] in ASIDE:
                continue
            for b in nb | tb:
                df[b] = df.get(b, 0) + 1
        self.idf = {b: math.log(sum(n["kind"] not in ASIDE for n in self.nodes.values()) / c) for b, c in df.items()}

    def full_name(self, i: str) -> str:
        """成员写成“对象名.成员名”。"""
        n = self.nodes[i]
        return f"{self.nodes[n['owner']]['name']}.{n['name']}" if n["kind"] in MEMBER_KINDS and n["owner"] else n["name"]

    def roles_for(self, activity: str) -> list[str]:
        """能执行这个业务活动的系统角色的名称：业务活动 → 接口 ← 权限 ← 系统角色。没有接口的为空。"""
        def up(ids, kind):
            return [e[0] for i in ids for e in self.inc.get(i, []) if self.nodes[e[0]]["kind"] == kind]
        found = [e[4] for e in self.out.get(activity, []) if self.nodes[e[4]]["kind"] == INTERFACE]
        return [self.nodes[r]["name"] for r in dict.fromkeys(up(up(found, PERMISSION), ROLE))]

    def _wrong(self, version):
        return version is not None and version != self.version

    def _brief(self, i: str, why: str) -> dict:
        n = self.nodes[i]
        return {"id": i, "kind": n["kind"], "name": n["name"], "owner": n["owner"], "why": why}

    def locate(self, query: str, kinds: list[str] | None = None, version: str | None = None, limit: int = 8) -> dict:
        """按编号、名称、术语与别名定位；歧义时保留全部候选。"""
        if self._wrong(version):
            return {"version": self.version, "candidates": [], "missing": [{"why": "版本不匹配", "asked": version}]}
        q = query.strip()
        found: dict[str, tuple[int, str]] = {}

        def hit(i, rank, why):
            kind = self.nodes[i]["kind"]
            if (kind not in ASIDE if kinds is None else kind in kinds) and (i not in found or found[i][0] > rank):
                found[i] = (rank, why)

        for i, n in self.nodes.items():
            if i == q:
                hit(i, 0, "编号")
            elif self.full_name(i) == q or n["name"] == q:
                hit(i, 1, "名称")
            elif q in n["aliases"]:
                hit(i, 2, f"别名：{q}")
        if not found:  # 自由文字：命中的二元词按 idf 加权，名称中的加倍
            qb = bigrams(q)
            for i, (nb, tb) in self.idx.items():
                score = sum(self.idf.get(b, 0) * (2 if b in nb else 1) for b in qb & (nb | tb))
                if score > 0:
                    hit(i, 10 - score, "文字相近")
        order = sorted(found, key=lambda i: (found[i][0], self.nodes[i]["kind"] == TERM, i))
        return {"version": self.version, "candidates": [self._brief(i, found[i][1]) for i in order[:limit]]}

    def describe(self, refs: list[str], version: str | None = None) -> dict:
        """批量取名称（成员为“对象名.成员名”）、含义与各说明字段、取值标签、来源编号；找不到的列入缺失。"""
        if self._wrong(version):
            return {"version": self.version, "items": {}, "missing": [{"id": r, "why": "版本不匹配"} for r in refs]}
        items, missing = {}, []
        for r in refs:
            n = self.nodes.get(r)
            if n is None:
                missing.append({"id": r, "why": "找不到"})
                continue
            items[r] = {"kind": n["kind"], "name": self.full_name(r), **n["fields"], "refs": n["refs"],
                        **({"values": n["values"]} if "values" in n else {}), **({"aliases": n["aliases"]} if n["aliases"] else {})}
        return {"version": self.version, "items": items, "missing": missing}
