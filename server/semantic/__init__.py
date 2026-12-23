"""语义服务（模块设计 semantic.md；Q-245）：读投影中的语义服务索引，提供 locate、assemble、paths、describe。

B 类：不含业务内容，元素、名称、别名都来自投影。只给定义和可用路径，不读实例。
每个返回都带模型版本；调用方给的版本与已加载的不同时返回缺失，不降到当前版本。
"""
from __future__ import annotations

import math
import re

TERM = "业务术语"
RELATION = "对象关系"
ACTIVITY = "业务活动"
# 能力 -> 展开方式（semantic.md 第 2 节）
EXPAND = {"M1": "definition", "M2": "definition", "M3": "flow", "M4": "rules", "M5": "rules", "M8": "boundary",
          "I1": "instance", "I2": "instance", "I3": "instance", "I4": "instance", "I6": "instance"}
MEMBER_KINDS = ("记录属性", "状态")
# 展开时沿哪些关系取（元模型的关系编号，边的第 3 项）
BELONGS = ("maps_to", "of", "capability", "main_object", "acts_on", "about")
FLOW_OUT = ("role", "confirmed_by", "transitions", "emits", "trigger", "then", "capability", "acts_on", "main_object")
RULES_ON = ("constrains", "enforced_by", "recognizes", "enables")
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
        for nb, tb in self.idx.values():
            for b in nb | tb:
                df[b] = df.get(b, 0) + 1
        self.idf = {b: math.log(len(self.idx) / c) for b, c in df.items()}

    def full_name(self, i: str) -> str:
        """成员写成“对象名.成员名”。"""
        n = self.nodes[i]
        return f"{self.nodes[n['owner']]['name']}.{n['name']}" if n["kind"] in MEMBER_KINDS and n["owner"] else n["name"]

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
            if (kinds is None or self.nodes[i]["kind"] in kinds) and (i not in found or found[i][0] > rank):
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

    def paths(self, from_type: str, to_type: str, version: str | None = None, depth: int = 3) -> dict:
        """两个对象之间经模型关系的候选路径（每步：关系、方向、基数、关系类别）。路径不证明两个实例有关系。"""
        if self._wrong(version):
            return {"version": self.version, "paths": [], "missing": [{"why": "版本不匹配", "asked": version}]}
        steps_from: dict[str, list[tuple[str, dict]]] = {}
        for src, kind, field, _inv, dst in self.edges:
            if self.nodes.get(field, {}).get("kind") != RELATION:
                continue
            card = self.nodes[field]["fields"].get("cardinality")
            steps_from.setdefault(src, []).append((dst, {"relation": field, "direction": "正向", "cardinality": card, "kind": kind}))
            steps_from.setdefault(dst, []).append((src, {"relation": field, "direction": "反向", "cardinality": card, "kind": kind}))
        out, frontier = [], [(from_type, [], {from_type})]
        for _ in range(depth):
            nxt = []
            for at, steps, seen in frontier:
                for to, step in steps_from.get(at, []):
                    if to in seen:
                        continue
                    if to == to_type:
                        out.append({"steps": [*steps, step]})
                    else:
                        nxt.append((to, [*steps, step], seen | {to}))
            if out:
                break
            frontier = nxt
        return {"version": self.version, "paths": out}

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

    # ---------- 按能力展开 ----------

    def assemble(self, seeds: list[str], capability: str, version: str | None = None, budget: int = 60) -> dict:
        """按能力展开：先取回答必需的定义及其依赖，再取可选说明。必需的不受预算限制（不截掉决定结论的条件），
        可选的超出预算时列入 more 供继续展开。缺失分三种：找不到入口、必需依赖缺失、当前未上线。"""
        if self._wrong(version):
            return {"version": self.version, "nodes": {}, "edges": [], "missing": [{"why": "版本不匹配", "asked": version}],
                    "more": []}
        required: list[str] = []
        optional: list[str] = []
        missing: list[dict] = []
        for s in seeds:
            if s not in self.nodes:
                missing.append({"id": s, "why": "找不到入口"})
                continue
            getattr(self, "_" + EXPAND.get(capability, "definition"))(s, required, optional)
        keep = list(dict.fromkeys(required))
        more = []
        for i in dict.fromkeys(optional):
            if i in keep:
                continue
            (keep.append(i) if len(keep) < budget else more.append(i))
        chosen = set(keep)
        for src, field, dst in self.dangling:
            if src in required:
                missing.append({"id": dst, "why": "必需依赖缺失", "from": src, "field": field})
        nodes = self.describe(keep)["items"]
        for i in keep:
            if self.nodes[i]["kind"] == ACTIVITY:
                nodes[i]["released"] = i in self.released
                if i not in self.released:
                    missing.append({"id": i, "why": "当前未上线"})
        edges = [e for e in self.edges if e[0] in chosen and e[4] in chosen]
        out = {"version": self.version, "nodes": nodes, "edges": edges, "missing": missing, "more": more}
        if EXPAND.get(capability) == "boundary":
            out["released"] = sorted(self.released)
        return out

    def _follow(self, start: list[str], kinds: tuple, out: list[str]) -> None:
        """沿出边（指定关系类别）传递闭包。"""
        todo = list(start)
        while todo:
            i = todo.pop()
            for _s, kind, _f, _inv, dst in self.out.get(i, []):
                if kind in kinds and dst not in out:
                    out.append(dst)
                    todo.append(dst)

    def _rules(self, seed, required, optional):
        """规则、前置条件、约束，及其所引用成员和事实的完整口径（经事实再往下取到底）。"""
        required.append(seed)
        required += [e[0] for e in self.inc.get(seed, []) if e[2] in RULES_ON]  # 约束；识别、启用规则
        for _s, kind, field, _i, plan in self.out.get(seed, []):  # 决策场景的方案及选定后执行的活动
            if field == "plans":
                required.append(plan)
                required += [d for _a, _k, f, _b, d in self.out.get(plan, []) if f == "handles"]
        self._follow(list(required), ("条件引用",), required)
        optional += [self.nodes[i]["owner"] for i in required if self.nodes[i]["owner"]]

    def _definition(self, seed, required, optional):
        """定义、所属、标识与成员、事实；术语带上对应的元素；组合、引用、关联到的对象为可选。"""
        required.append(seed)
        heads = [seed] + [d for _s, k, _f, _i, d in self.out.get(seed, []) if _f in BELONGS]
        if self.nodes[seed]["owner"]:
            heads.append(self.nodes[seed]["owner"])
        for h in heads:
            required.append(h)
            required += self.members.get(h, [])
            required += [src for src, k, f, _i, _d in self.inc.get(h, []) if f == "of"]
            optional += [src for src, *_x in self.inc.get(h, []) if self.nodes[src]["kind"] == TERM]
            for src, k, _f, _i, dst in self.out.get(h, []) + self.inc.get(h, []):
                if k in ("组合", "引用", "关联"):
                    optional.append(dst if src == h else src)

    def _flow(self, seed, required, optional):
        """流程位置（所在业务流及前后活动）、执行与确认角色、状态转换、产生的事件及由事件触发的策略。"""
        required.append(seed)
        for src, _kind, field, _inv, _dst in self.inc.get(seed, []):
            if field == "activities":  # 所在业务流：按其活动顺序取前后活动
                required.append(src)
                order = [a["activity"] if isinstance(a, dict) else a for a in self.nodes[src]["fields"].get(field) or []]
                if seed in order:
                    k = order.index(seed)
                    required += [a for a in order[max(k - 1, 0):k + 2] if a != seed and a in self.nodes]
        for _s, _kind, field, _inv, dst in self.out.get(seed, []):
            if field in FLOW_OUT:
                required.append(dst)
                if field in ("emits", "trigger"):  # 事件 -> 由它触发的策略 -> 策略执行的活动
                    for pol, _k2, f2, _i2, _d2 in self.inc.get(dst, []):
                        if f2 == "trigger" and pol != seed:
                            optional.append(pol)
                            optional += [d for _a, _k3, f3, _c, d in self.out.get(pol, []) if f3 == "then"]

    def _boundary(self, seed, required, optional):
        """能力边界：各业务能力的范围与边界；本次发布可用的业务活动另列 released。"""
        required.append(seed)
        required += [i for i, n in self.nodes.items() if n["kind"] == "业务能力"]

    def _instance(self, seed, required, optional):
        self._definition(seed, required, optional)
        self._rules(seed, required, optional)
