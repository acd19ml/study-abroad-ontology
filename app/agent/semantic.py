"""语义服务：读模型运行的代码（ADR 0003 第 1 节），不含业务内容；只读 model/contexts/*/*.yaml 和 GLOSSARY.md。

提供 6 个查询：定位 search、目录 browse、精确查询 get、关系探索 explore、动作判定 check_action、事实计算 compute_fact。
规则判定和事实计算用模型中的受限表达式（model/expr.py，ADR 0001）。每次返回都带模型版本；查不到时明确返回
“未找到”和最接近的业务能力。不读金标题目和依据链。由评测分支 eval/read-model 的 model/read_eval/semantic.py 提升而来（Q-118）。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
import expr as X  # noqa: E402
import validate as V  # noqa: E402
MODEL = ROOT / "model/contexts"
GLOSSARY = ROOT / "GLOSSARY.md"

TYPE = {"ctx": "限界上下文", "vs": "价值流", "flow": "业务流", "cap": "业务能力", "obj": "业务对象", "fact": "业务事实",
        "rel": "对象关系", "act": "业务活动", "evt": "事件", "rule": "规则", "pol": "策略", "scn": "决策场景",
        "plan": "方案", "role": "角色", "term": "业务术语"}
SECTIONS = ["contexts", "value_streams", "flows", "capabilities", "objects", "facts", "relations", "activities",
            "events", "rules", "policies", "scenes", "roles", "terms"]
TEXT_FIELDS = ["description", "meaning", "condition", "result", "boundary", "rule", "outside",
               "tradeoff", "guidance", "outcome", "effect", "when", "note", "scope", "when_empty", "when_missing"]
# 字段到关系类别（关系探索按类别过滤）
FIELD_KIND = {"applies_to": "约束", "trigger": "触发", "then": "触发", "emits": "触发", "source": "触发",
              "rejudge_on": "触发", "of": "所属", "flow": "所属", "capability": "所属", "value_stream": "所属",
              "main_object": "所属", "inputs": "输入输出", "outputs": "输入输出", "by": "状态转换",
              "maps_to": "术语", "executes": "角色", "confirms": "角色", "chooses": "角色", "chosen_by": "角色",
              "role": "角色", "confirmed_by": "角色", "initiated_by": "角色", "recorded_by": "角色", "plans": "包含", "facts": "包含",
              "via_tool": "触发",
              "activities": "包含", "flows": "包含", "start": "状态", "end": "状态"}
# 被指向端展示反向关系时的字段名（C35）
INV_LABEL = {"capability": "所属能力", "inputs": "输入", "outputs": "输出", "main_object": "主对象", "trigger": "触发条件",
             "then": "执行", "rejudge_on": "据此重新判定", "applies_to": "约束", "recorded_by": "录入角色",
             "chosen_by": "选定角色", "initiated_by": "发起角色", "maps_to": "对应术语", "of": "所属对象", "by": "引起状态转换", "emits": "产生",
             "role": "执行角色", "confirmed_by": "确认角色", "activities": "包含", "flows": "包含", "value_stream": "所属价值流",
             "flow": "所属业务流", "plans": "包含", "via_tool": "选定后执行"}
# 已有专门组合的反向关系（读取时另有更完整的展示），不在“指向本元素的元素”中重复
INV_SHOWN = {"业务活动": ("applies_to", "then", "via_tool", "by", "activities"), "业务对象": ("of",),
             "角色": ("role", "confirmed_by", "chosen_by"), "事件": ("emits",),
             "决策场景": ("result",), "方案": ("result",)}  # 识别、启用规则另以识别条件、适用条件展示
STOP = ["能不能", "是不是", "可不可以", "什么", "怎么", "怎样", "如何", "可以", "这个", "那个", "一下", "哪些", "哪个",
        "需要", "现在", "已经", "还是", "还没", "吗", "呢", "吧", "啊", "我", "你", "他", "她", "的", "了", "要", "会",
        "还", "是", "有", "在", "和", "就", "都", "先", "把", "给", "帮", "让", "被", "对", "从", "到", "里", "说"]


def model_version() -> str:
    """最近的 model-v* 标签加短哈希（ADR 0003 第 4 节），如 model-v0.1+5d49745；还没打标签时为 model-v0+短哈希。"""
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    try:
        tag = git("describe", "--tags", "--abbrev=0", "--match", "model-v*") or "model-v0"
        dirty = git("status", "--porcelain", "model/contexts")
        return f"{tag}+{git('rev-parse', '--short', 'HEAD')}" + ("+工作区改动" if dirty else "")
    except Exception:
        return "未知"


def bigrams(text: str) -> set[str]:
    text = text or ""
    for w in STOP:
        text = text.replace(w, " ")
    out = set()
    for seg in re.split(r"[\s，。、？！：；“”‘’（）()\[\]【】,.?!:;/\"'·]+", text):
        if not seg:
            continue
        for m in re.findall(r"[A-Za-z]+\d*|\d+", seg):  # 英文词、数字整体作为一个词
            out.add(m.lower())
        cjk = re.sub(r"[A-Za-z0-9]+", " ", seg)
        for part in cjk.split():
            if len(part) == 1:
                out.add(part)
            out.update(part[i:i + 2] for i in range(len(part) - 1))
    return out


def _strings(x):
    """递归取出元素中的全部文字。"""
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


class Model:
    def __init__(self):
        self.el: dict[str, dict] = {}        # id -> 元素（含成员 obj/成员名）
        self.kind: dict[str, str] = {}       # id -> 类型中文名
        self.parent: dict[str, str] = {}     # 成员、方案 -> 所属元素
        self.maps: list[dict] = []           # 映射边（maps.yaml，没有 ID；白皮书 v4.1，5.1）
        for f in sorted(MODEL.glob("*/*.yaml")):
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            self.maps += data.get("maps") or []
            for sec in SECTIONS:
                for e in data.get(sec) or []:
                    V.normalize(e)  # 取值带编号时还原成名称列表（ADR 0002）
                    self._add(e)
                    for p in e.get("plans") or []:
                        self._add(p, parent=e["id"])
        self._derive_inverse()
        self.obj_by_name = {e["name"]: i for i, e in self.el.items() if self.kind[i] == "业务对象"}
        self.rel_by_name = {e["name"]: i for i, e in self.el.items() if self.kind[i] == "对象关系"}
        self._members()
        self.alias: dict[str, list[str]] = {}
        for i, e in self.el.items():
            if self.kind[i] == "业务术语":
                names = [e["name"]] + list(e.get("aliases") or [])
                self.alias.setdefault(i, []).extend(e.get("aliases") or [])
                if e.get("maps_to"):
                    self.alias.setdefault(e["maps_to"], []).extend(names)
        self.term_for: dict[str, list[str]] = {}  # 元素 -> 对应的业务术语名（定义只在 GLOSSARY）
        for i, e in self.el.items():
            if self.kind[i] == "业务术语" and isinstance(e.get("maps_to"), str):
                self.term_for.setdefault(e["maps_to"], []).append(e["name"])
        self.by_name: dict[str, list[str]] = {}  # 元素名、术语名、别名 -> 元素（用于识别文字中点名的模型元素）
        for i, e in self.el.items():
            if "/" in i or not e.get("name"):
                continue
            tgt = e.get("maps_to") if self.kind[i] == "业务术语" and e.get("maps_to") in self.el else i
            for n in [e["name"]] + list(self.alias.get(i, [])):
                if tgt not in self.by_name.setdefault(n, []):
                    self.by_name[n].append(tgt)
        # (对象名, 关联对象名)：表达式中的关系引用“对象.关联对象”，情境中传记录列表。
        # 一对一的一侧也按列表传（最多一条），因为表达式用“存在”判断它，写法与一对多相同。
        self.colls: set[tuple[str, str]] = set()
        for i, r in self.el.items():
            if self.kind[i] == "对象关系":
                a, b = self.el.get(r["from"], {}).get("name"), self.el.get(r["to"], {}).get("name")
                if a and b:
                    self.colls.add((a, b))
                    self.colls.add((b, a))
        self.facts_by_ref = {f"{self.el[f['of']]['name']}.{f['name']}": f for i, f in self.el.items()
                             if self.kind[i] == "业务事实" and self.kind.get(f["of"]) == "业务对象"}
        self._index()
        self._edges()
        self.version = model_version()

    # ---------- 加载 ----------

    def _add(self, e: dict, parent: str | None = None) -> None:
        i = e["id"]
        self.el[i] = e
        self.kind[i] = TYPE.get(i.split(".")[0], "其他")
        if parent:
            self.parent[i] = parent

    def _members(self) -> None:
        """记录属性、状态、业务事实挂在对象名下，供“对象名.成员名”解析。"""
        self.member: dict[tuple[str, str], str] = {}  # (对象名, 成员名) -> 元素 id 或 成员 id
        for oid, o in list(self.el.items()):
            if self.kind[oid] != "业务对象":
                continue
            for a in o.get("attributes") or []:
                mid = f"{oid}/{a['name']}"
                self.el[mid], self.kind[mid], self.parent[mid] = a, "记录属性", oid
                self.member[(o["name"], a["name"])] = mid
            st = o.get("states")
            if st:
                mid = f"{oid}/状态"
                self.el[mid] = {"name": "状态", "values": st["values"], "initial": st.get("initial"),
                                "transitions": st.get("transitions"), "note": st.get("note")}
                self.kind[mid], self.parent[mid] = "状态", oid
                self.member[(o["name"], "状态")] = mid
                for v in st["values"]:
                    sid = f"{oid}/{v}"
                    self.el[sid] = {"name": v, "meaning": f"{o['name']}的状态之一"}
                    self.kind[sid], self.parent[sid] = "状态", oid
            ids = o.get("identity") or []
            for k in ([p for alt in ids for p in alt] if ids and all(isinstance(x, list) for x in ids) else ids):
                self.member.setdefault((o["name"], k), f"{oid}#{k}")
        for fid, f in self.el.items():
            if self.kind[fid] == "业务事实":
                owner = self.el.get(f["of"], {})
                if self.kind.get(f["of"]) == "业务对象":
                    self.member[(owner["name"], f["name"])] = fid
                else:  # 关系上的事实（是否要提醒）：挂到关系两端的对象上
                    for end in ("from", "to"):
                        o = self.el.get(owner.get(end), {})
                        if o:
                            self.member.setdefault((o["name"], f["name"]), fid)

    def resolve(self, concept: str) -> str | None:
        """“对象名.成员名” -> 元素/成员 id；对象名、关系名本身也可解析。"""
        if concept in self.obj_by_name:
            return self.obj_by_name[concept]
        if concept in self.rel_by_name:
            return self.rel_by_name[concept]
        if "." in concept:
            o, m = concept.split(".", 1)
            return self.member.get((o.strip(), m.strip()))
        return None

    def members_of(self, obj_name: str) -> list[str]:
        return sorted({m for (o, m) in self.member if o == obj_name})

    def text_of(self, i: str) -> str:
        e = self.el[i]
        parts = [str(e.get(k, "")) for k in TEXT_FIELDS if e.get(k)]
        if isinstance(e.get("post"), dict):
            parts.append(str(e["post"].get("effect", "")))
        if e.get("pre") and e["pre"] != "—":
            parts.append("前置：" + str(e["pre"]))
        if e.get("values"):
            parts.append("取值：" + "、".join(map(str, e["values"])))
        return "；".join(p for p in parts if p)

    def _index(self) -> None:
        self.idx = {}
        for i, e in self.el.items():
            if "#" in i:
                continue
            name = e.get("name", "")
            if self.kind[i] in ("记录属性", "状态") and i in self.parent:
                name = f"{self.el[self.parent[i]]['name']}.{name}"
            self.idx[i] = (bigrams(name + " " + " ".join(self.alias.get(i, []))), bigrams(self.text_of(i)))
        import math
        df: dict[str, int] = {}
        for nb, tb in self.idx.values():
            for b in nb | tb:
                df[b] = df.get(b, 0) + 1
        n = len(self.idx)
        self.idf = {b: math.log(n / c) for b, c in df.items()}

    # ---------- 关系图 ----------

    def _edges(self) -> None:
        self.out: dict[str, list[tuple[str, str, str]]] = {}  # src -> [(类别, 标签, dst)]
        self.inc: dict[str, list[tuple[str, str, str]]] = {}
        ids = set(self.el)

        def add(src, kind, label, dst):
            if (dst == src and not label.startswith("rel.")) or dst not in ids:
                return
            self.out.setdefault(src, []).append((kind, label, dst))
            self.inc.setdefault(dst, []).append((kind, label, src))

        def walk(src, v, field):
            if isinstance(v, str):
                if v in ids:
                    add(src, FIELD_KIND.get(field, "引用"), field, v)
            elif isinstance(v, list):
                for x in v:
                    walk(src, x, field)
            elif isinstance(v, dict):
                for k, x in v.items():
                    walk(src, x, k)

        concept_re = re.compile("(" + "|".join(sorted(map(re.escape, self.obj_by_name), key=len, reverse=True)) + r")\.([^\s，。；、=（）()]+(?: [A-Za-z一-鿿]+)?)")
        for i, e in self.el.items():
            if self.kind[i] in ("记录属性", "状态") or "#" in i:
                continue
            if self.kind[i] == "对象关系":
                kind = {"composition": "组合", "reference": "引用", "association": "关联"}.get(e.get("kind"), "关联")
                add(e["from"], kind, f"{i}（{e['name']}）", e["to"])
                continue
            for k, v in e.items():
                if k in ("refs", "id", "plans") or (k == "attributes"):
                    continue
                walk(i, v, k)
            for p in e.get("plans") or []:
                add(i, "包含", "plans", p["id"])
            # 受限表达式中引用的概念
            for f in ("check", "expr", "pre_check"):
                if e.get(f) is not None:
                    for ref, _ in X.refs(e[f]):
                        mid = self.resolve(ref)
                        if mid and "#" not in mid:
                            add(i, "条件引用", f, mid)
            # 条件、口径文字中的“对象名.成员名”
            for m in concept_re.finditer(self.text_of(i)):
                mid = self.member.get((m.group(1), m.group(2).strip())) or self.member.get((m.group(1), m.group(2).split(" ")[0]))
                if mid and "#" not in mid:
                    add(i, "条件引用", "条件", mid)

    # ---------- 展示 ----------

    def label(self, i: str) -> str:
        if i not in self.el:
            return i
        n = self.el[i].get("name", "")
        if i in self.parent and self.kind[i] in ("记录属性", "状态"):
            n = f"{self.el[self.parent[i]]['name']}.{n}"
        return f"{i}（{n}）"

    def short(self, i: str, n: int = 90) -> dict:
        e = self.el[i]
        d = {"id": i, "类型": self.kind[i], "名称": e.get("name")}
        own = self.owner(i)
        if own:
            d["所属"] = own
        t = self.text_of(i)
        if t:
            d["摘要"] = t[:n] + ("…" if len(t) > n else "")
        return d

    def _derive_inverse(self):
        """模型中关系只写一端（白皮书 5.3，C35）；这里反推另一端，供读取时展示和沿边展开。"""
        acts = [i for i in self.el if self.kind[i] == "业务活动"]
        # BA-L2（v4.1）：识别、启用规则挂回决策场景和方案；方案 → 逻辑工具的映射边换算成业务活动（一对一推出）
        for i, r in [(i, r) for i, r in self.el.items() if self.kind[i] == "规则" and r.get("use") in ("recognize", "enable")]:
            if r.get("result") in self.el:
                self.el[r["result"]].setdefault("recognized_by" if r["use"] == "recognize" else "enabled_by", []).append(i)
        for m in self.maps:
            if m.get("kind") == "plan_tool" and m.get("from") in self.el:
                to = m["to"] if isinstance(m["to"], list) else [m["to"]]
                self.el[m["from"]]["via_tool"] = ["act." + t.split(".", 1)[1] for t in to]
        for i in [i for i in self.el if self.kind[i] == "业务流"]:
            for a in self.el[i].get("activities") or []:
                if a in self.el:
                    self.el[a]["flow"] = i
        for i in [i for i in self.el if self.kind[i] == "业务对象"]:
            self.el[i]["facts"] = [f for f in self.el if self.kind[f] == "业务事实" and self.el[f].get("of") == i]
        for i in [i for i in self.el if self.kind[i] == "角色"]:
            e = self.el[i]
            e["executes"] = [a for a in acts if self.el[a].get("role") == i]
            e["confirms"] = [a for a in acts if self.el[a].get("confirmed_by") == i]
            e["chooses"] = [p for p in self.el if self.kind[p] == "方案" and self.el[p].get("chosen_by") == i]
        for i in [i for i in self.el if self.kind[i] == "事件"]:
            src = []
            for a in acts:
                em = (self.el[a].get("post") or {}).get("emits") or []
                if i in ([em] if isinstance(em, str) else em):
                    src.append(a)
            self.el[i]["source"] = src

    def owner(self, i: str) -> str | None:
        e = self.el[i]
        if i in self.parent:
            return self.label(self.parent[i])
        for k in ("capability", "flow", "of", "applies_to"):
            if e.get(k) in self.el:
                return self.label(e[k])
        return None

    def envelope(self, body: dict) -> dict:
        return {"模型版本": self.version, **body}

    def _nearest_caps(self, q: set[str], k: int = 3) -> list[dict]:
        caps = [i for i in self.el if self.kind[i] == "业务能力"]
        sc = sorted(caps, key=lambda i: -len(q & bigrams(self.el[i]["name"] + self.text_of(i))))
        return [{"id": i, "名称": self.el[i]["name"], "范围": self.el[i].get("description"),
                 "边界": self.el[i].get("boundary"), "出处": self.el[i].get("refs")} for i in sc[:k]]

    # ---------- 查询 1：定位 ----------

    def score(self, q: set[str], nb: set[str], tb: set[str]) -> float:
        """检索打分：命中的二元词按 idf 加权求和，名称中的加倍。"""
        return sum(self.idf.get(b, 0) * (2 if b in nb else 1) for b in q & (nb | tb))

    def example_member(self) -> str:
        """从模型取一个有状态的对象作示例，供提示文字和工具描述使用，代码里不写业务名称。"""
        for i, e in sorted(self.el.items()):
            if self.kind[i] == "业务对象" and e.get("states"):
                return f"{e['name']}.状态"
        return "对象名.成员名"

    def examples(self) -> dict:
        """工具描述中的示例，全部取自模型（ADR 0003 第 2 节：工具描述在运行时读取模型）。"""
        def first(kind, cond=lambda e: True):
            return next((i for i, e in sorted(self.el.items()) if self.kind[i] == kind and cond(e)), None)
        obj = first("业务对象", lambda e: e.get("attributes"))
        act = first("业务活动")
        fact = first("业务事实")
        terms = [e["name"] for i, e in sorted(self.el.items()) if self.kind[i] == "业务术语"][:2]
        return {"terms": terms, "act": act, "obj": obj, "member": self.example_member(),
                "fact": f"{self.el[self.el[fact]['of']]['name']}.{self.el[fact]['name']}" if fact else "对象名.事实名"}

    def search(self, query: str, types: list[str] | None = None, limit: int = 8) -> dict:
        q = bigrams(query)
        scored = []
        for i, (nb, tb) in self.idx.items():
            if types and self.kind[i] not in types:
                continue
            s = self.score(q, nb, tb)
            if s:
                scored.append((round(s, 1), i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        top = scored[:limit]
        if not top or top[0][0] < 4:
            return self.envelope({"结果": "未找到", "说明": f"业务模型中没有与“{query}”匹配的元素。下面是最接近的业务能力及其边界；"
                                  "如果问题落在边界之外，应回答不提供或未覆盖。也可以用 browse 从业务能力往下找。",
                                  "最接近的业务能力": self._nearest_caps(q)})
        return self.envelope({"结果": [{**self.short(i), "匹配度": s} for s, i in top],
                              "提示": f"用 get 读取元素全文；成员（如 {self.example_member()}）的 id 形如 对象ID/成员名。"})

    # ---------- 查询 2：目录导航 ----------

    def browse(self, id: str | None = None) -> dict:
        if not id:
            vs = [e for i, e in self.el.items() if self.kind[i] == "价值流"]
            caps = [{"id": i, "名称": e["name"], "范围": e.get("description"), "边界": e.get("boundary")}
                    for i, e in self.el.items() if self.kind[i] == "业务能力"]
            return self.envelope({"价值流": [{"id": v["id"], "名称": v["name"], "业务流": [self.label(f) for f in v["flows"]]} for v in vs],
                                  "业务能力": caps})
        if id not in self.el:
            return self.envelope({"结果": "未找到", "说明": f"没有编号为 {id} 的元素"})
        k = self.kind[id]
        if k == "业务能力":
            acts = [self.label(i) for i, e in self.el.items() if self.kind[i] == "业务活动" and e.get("capability") == id]
            return self.envelope({"业务能力": self.label(id), "边界": self.el[id].get("boundary"), "业务活动": acts or "未展开（只登记边界）"})
        if k == "业务流":
            f = self.el[id]
            return self.envelope({"业务流": self.label(id), "主对象": self.label(f["main_object"]),
                                  "业务活动": [self.label(a) for a in f["activities"]]})
        if k == "业务对象":
            name = self.el[id]["name"]
            return self.envelope({"业务对象": self.label(id), "成员": self.members_of(name),
                                  "关系": [f"{self.label(s)} —[{l}]→ {self.label(d)}" for s, (kk, l, d) in
                                         [(id, x) for x in self.out.get(id, []) if x[1].startswith("rel.")] +
                                         [(x[2], (x[0], x[1], id)) for x in self.inc.get(id, []) if x[1].startswith("rel.")]]})
        return self.get(id)

    # ---------- 查询 3：精确查询 ----------

    def _render(self, v):
        if isinstance(v, str):
            return self.label(v) if v in self.el else v
        if isinstance(v, list):
            return [self._render(x) for x in v]
        if isinstance(v, dict):
            return {k: (x if k == "refs" else self._render(x)) for k, x in v.items()}
        return v

    def get(self, id: str) -> dict:
        if id not in self.el and "/" in id and id.split("/")[0] in self.el:
            alt = self.resolve(f"{self.el[id.split('/')[0]].get('name')}.{id.split('/', 1)[1]}")
            if alt and alt in self.el:
                id = alt
        if id not in self.el:
            r = self.search(id, limit=5)
            return self.envelope({"结果": "未找到", "说明": f"没有编号为 {id} 的元素；按文字匹配的候选见下", "候选": r.get("结果")})
        e = dict(self.el[id])
        body = {"id": id, "类型": self.kind[id]}
        if id in self.parent:
            body["所属"] = self.label(self.parent[id])
        if self.kind[id] == "业务术语":
            e["定义"] = glossary_def(e["name"])
        # 关系只写一端（白皮书 5.3，C35）：读取被指向的一端时列出指向它的元素；已在下面专门组合的不重复列出
        inv = {}
        for _k, lab, src in self.inc.get(id, []):
            if lab.startswith("rel.") or lab in INV_SHOWN.get(self.kind[id], ()):
                continue
            key = f"{self.kind[src]}（{INV_LABEL.get(lab, lab)}）"
            if self.label(src) not in inv.setdefault(key, []):
                inv[key].append(self.label(src))
        if self.kind[id] == "角色":
            rec = [self.label(a) for a in self.el if self.kind[a] == "记录属性" and self.el[a].get("recorded_by") == id]
            if rec:
                inv["记录属性（录入角色）"] = rec
        if inv:
            e["指向本元素的元素"] = inv
        if self.kind[id] == "业务对象":
            e["facts"] = [self.label(f) for f in e.get("facts") or []]
            e["对象关系"] = [f"{self.label(s)} —[{l}]→ {self.label(d)}" for s, l, d in
                         [(id, x[1], x[2]) for x in self.out.get(id, []) if x[1].startswith("rel.")] +
                         [(x[2], x[1], id) for x in self.inc.get(id, []) if x[1].startswith("rel.")]]
        if self.kind[id] == "业务活动":
            e["约束本活动的规则"] = [{"规则": self.label(r), "条件": x.get("condition"), "结果": x.get("result"), "说明": x.get("description")}
                                for r, x in self.el.items() if self.kind[r] == "规则" and x.get("applies_to") == id]
            trans = []
            for o in (i for i in self.el if self.kind[i] == "业务对象"):
                for t in (self.el[o].get("states") or {}).get("transitions") or []:
                    if t.get("by") == id:
                        trans.append({"对象": self.label(o), "从": t.get("from") or "（新建）", "到": t.get("to"), "条件": t.get("when")})
            if trans:
                e["本活动引起的状态转换"] = trans
            outs = {self.label(o): self.el[o].get("description") for o in e.get("outputs") or []
                    if o in self.el and self.kind[o] == "业务对象" and self.el[o].get("description")}
            if outs:
                e["输出对象说明"] = outs
            plans = [p for p in self.el if self.kind[p] == "方案" and id in (self.el[p].get("via_tool") or [])]
            if plans:
                e["选定后执行本活动的方案"] = [{"方案": self.label(p), "所属决策场景": self.label(self.parent.get(p)),
                                         "选定角色": self.label(self.el[p].get("chosen_by")),
                                         "判断指引": self.el[p].get("guidance")} for p in plans]
            e["触发本活动的策略"] = [self.label(p) for p, x in self.el.items() if self.kind[p] == "策略" and x.get("then") == id]
            emits = (e.get("post") or {}).get("emits") or []
            emits = [emits] if isinstance(emits, str) else emits
            follow = []
            for ev in emits:
                for p, x in self.el.items():
                    trig = x.get("trigger")
                    trig = trig if isinstance(trig, list) else [trig]
                    if self.kind[p] == "策略" and ev in trig:
                        follow.append({"事件": self.label(ev), "策略": self.label(p), "然后": self.label(x.get("then")),
                                       "说明": x.get("description") or x.get("note")
                                       or ((self.el.get(x.get("then"), {}).get("post") or {}).get("effect") or "")[:160] or None,
                                       "出处": x.get("refs")})
            if follow:
                e["本活动产生的事件触发的策略"] = follow
        if id in self.term_for:
            e["术语定义"] = {t: glossary_def(t) for t in self.term_for[id]}
        if id in self.parent and self.el[self.parent[id]].get("description"):
            e["所属对象说明"] = self.el[self.parent[id]]["description"]
        if self.kind[id] == "记录属性":
            writers = [(a, x) for a, x in self.el.items() if self.kind[a] == "业务活动"
                       and id in {self.resolve(t) for t in ((x.get("post") or {}).get("attributes") or [])}]
            if writers:
                e["写入本属性的活动"] = [{"活动": self.label(a), "执行角色": self.label(x.get("role")), "效果": (x.get("post") or {}).get("effect"),
                                     "约束该活动的规则": [self.label(r) for r, y in self.el.items()
                                                    if self.kind[r] == "规则" and y.get("applies_to") == a]}
                                    for a, x in writers]
        mentioned = []
        for q in re.findall(r"“([^”]+)”", " ".join(_strings(self.el[id]))):
            for m in self.by_name.get(q, []):
                if m != id and all(x.get("元素") != self.label(m) for x in mentioned):
                    item = {"元素": self.label(m)}
                    if m in self.term_for:
                        item["术语定义"] = {t: glossary_def(t) for t in self.term_for[m]}
                    mentioned.append(item)
        if mentioned:
            e["文字中提到的模型元素"] = mentioned
        if self.kind[id] == "规则" and isinstance(e.get("check"), dict) and "among" in e["check"]:
            e["判定方式"] = f"系统计算（用 compute_fact，fact 传本规则编号，situation 传 “{e['check']['among']}”: 记录列表，每条带 id）"
            e["判定需要的概念"] = self.needs(e.pop("check"))
        for f, how in (("check", "系统判定（用 check_action）"), ("expr", "系统计算（用 compute_fact）"),
                       ("pre_check", "系统判定（用 check_action）")):
            if e.get(f) is not None:
                e["判定方式"] = how
                e["判定需要的概念"] = self.needs(e[f])
                e.pop(f)
        # BA-L2（v4.1）：识别条件、适用条件写在规则上，读取决策场景、方案时一并展示
        if self.kind[id] == "决策场景":
            rs = [self.el[r] for r in e.get("recognized_by") or []]
            e["识别条件"] = "；".join(r.get("condition") or "" for r in rs) or None
            chk = [r["check"] for r in rs if r.get("check") is not None]
            if chk:
                e["判定方式"] = "系统判定（用 check_action）"
                e["判定需要的概念"] = sorted({c for x in chk for c in self.needs(x)})
        if self.kind[id] == "方案":
            e["适用条件"] = "；".join(self.el[r].get("condition") or "" for r in e.get("enabled_by") or []) or None
        if self.kind[id] == "规则" and "判定方式" not in e:
            e["判定方式"] = "AI 理解（只有文字，按条件文字引用）"
        if e.get("params"):
            e["参数"] = {f"参数.{k}": {"取值": v.get("values"), "由谁提供": v.get("by")} for k, v in e.pop("params").items()}
        e.pop("id", None)
        if "refs" in e:
            e["出处"] = e.pop("refs")
        body.update(self._render(e))
        return self.envelope(body)

    # ---------- 查询 4：关系探索 ----------

    def explore(self, id: str, direction: str = "both", kinds: list[str] | None = None, depth: int = 1) -> dict:
        if id not in self.el:
            return self.envelope({"结果": "未找到", "说明": f"没有编号为 {id} 的元素"})
        depth = max(1, min(int(depth or 1), 2))
        lines, seen, frontier = [], {id}, [id]
        for _ in range(depth):
            nxt = []
            for n in frontier:
                if direction in ("both", "out"):
                    for k, l, d in self.out.get(n, []):
                        if kinds and k not in kinds:
                            continue
                        lines.append(f"{self.label(n)} —[{k}:{l}]→ {self.label(d)}")
                        if d not in seen:
                            seen.add(d); nxt.append(d)
                if direction in ("both", "in"):
                    for k, l, s in self.inc.get(n, []):
                        if kinds and k not in kinds:
                            continue
                        lines.append(f"{self.label(s)} —[{k}:{l}]→ {self.label(n)}")
                        if s not in seen:
                            seen.add(s); nxt.append(s)
            frontier = nxt
        lines = list(dict.fromkeys(lines))
        cut = len(lines) > 60
        return self.envelope({"起点": self.label(id), "方向": direction, "深度": depth, "关系": lines[:60],
                              **({"说明": f"共 {len(lines)} 条，只列前 60 条；可按 kinds 过滤"} if cut else {}),
                              "关系类别": sorted({x for x in FIELD_KIND.values()} | {"组合", "引用", "关联", "条件引用"}),
                              "注意": "模型只说明哪类东西与哪类东西相关，不含具体的业务数据；具体数据用 list_instances、get_instance 读取。"})

    # ---------- 查询 5：动作判定 ----------

    def is_coll(self, ref: str) -> bool:
        o, _, m = ref.partition(".")
        return (o.strip(), m.strip()) in self.colls

    def norm_key(self, k: str) -> str:
        """接受“对象ID/成员名”和对象名少写空格的写法，统一成“对象名.成员名”。"""
        if "/" in k and k.split("/")[0] in self.el and self.kind[k.split("/")[0]] == "业务对象":
            return f"{self.el[k.split('/')[0]]['name']}.{k.split('/', 1)[1]}"
        o, dot, m = k.partition(".")
        if dot and o not in self.obj_by_name and o != "参数":
            for name in self.obj_by_name:
                if name.replace(" ", "") == o.replace(" ", ""):
                    return f"{name}.{m}"
        return k

    def allowed(self, k: str):
        mid = self.resolve(k)
        e = self.el.get(mid) if mid else None
        return list(e["values"]) if e and e.get("values") else None

    def _norm(self, d: dict, bad: list, params: dict | None = None) -> dict:
        out = {}
        for k0, v in d.items():
            k = self.norm_key(k0)
            if k == "id":
                out[k] = v
                continue
            if k.startswith("参数."):
                vals = ((params or {}).get(k[3:]) or {}).get("values")
            elif self.is_coll(k):
                if not isinstance(v, list):
                    bad.append(f"{k}（集合，应传记录列表，没有记录传 []）")
                    continue
                out[k] = [self._norm(it, bad) if isinstance(it, dict) else it for it in v]
                continue
            elif self.resolve(k) is None:
                bad.append(k0)
                continue
            else:
                if v is None and self.kind.get(self.resolve(k)) == "业务事实":
                    continue  # 业务事实由口径算出，没有“未录入”；传 null 只能是不知道，按缺少信息处理
                vals = self.allowed(k)
            if isinstance(v, bool) and vals and {"是", "否"} <= set(vals):
                v = "是" if v else "否"
            if vals and v is not None and not isinstance(v, (list, dict)) and v not in vals:
                bad.append(f"{k0} 的值“{v}”不在取值 {vals} 中")
                continue
            out[k] = v
        return out

    def _sit(self, situation, params: dict | None = None):
        bad: list[str] = []
        given = self._norm(situation or {}, bad, params)
        return X.Situation3(given, self.facts_by_ref), bad

    def needs(self, ex) -> list[str]:
        """表达式需要的情境概念；集合写成“对象.关联对象：[{关联对象.属性, ...}]”。"""
        top, inner = set(), {}
        for r, sc in X.refs(ex):
            owner = next((c for c in reversed(sc) if r.split(".")[0] == c.split(".", 1)[1]), None)
            if owner:
                inner.setdefault(owner, set()).add(r)
            elif not self.is_coll(r):
                top.add(r)
        for r, sc in X.refs(ex):
            if not sc and self.is_coll(r):
                inner.setdefault(r, set())
        out = sorted(top)
        for c in sorted(inner):
            fields = sorted(inner[c])
            out.append(f"{c}（集合，传记录列表）：[{{{', '.join(fields)}}}]" if fields else f"{c}（集合，传记录列表；只看有没有记录）")
        return out

    def _bad(self, bad):
        return self.envelope({"判定": "无法判定", "说明": "情境中有模型里不存在、写法或取值不对的概念：" + "；".join(bad),
                              "可用概念示例": {o: self.members_of(o) for o in {b.split('.')[0] for b in bad} if o in self.obj_by_name}})

    def check_action(self, target: str, situation: dict | None = None) -> dict:
        if target not in self.el or self.kind[target] not in ("业务活动", "业务对象"):
            r = self.search(target, types=["业务活动"], limit=5)
            return self.envelope({"判定": "未找到", "说明": f"“{target}”不是模型中的业务活动或业务对象。系统中没有对应活动的操作，"
                                  "不能执行；请对照能力边界说明。", "候选活动": r.get("结果"),
                                  "最接近的业务能力": self._nearest_caps(bigrams(target))})
        e = self.el[target]
        allp = dict(e.get("params") or {})
        for r in self.el.values():
            if r.get("applies_to") == target:
                allp.update(r.get("params") or {})
        sit, bad = self._sit(situation, allp)
        if bad:
            return self._bad(bad)
        objs = {target} if self.kind[target] == "业务对象" else set()
        if self.kind[target] == "业务活动":
            for a in (e.get("post") or {}).get("attributes") or []:
                o = self.obj_by_name.get(str(a).split(".")[0])
                if o:
                    objs.add(o)
        checks = []
        if e.get("pre_check") is not None:
            checks.append(("前置条件", f"{target}#前置", "前置条件", e["pre_check"], "deny_if_false", e.get("pre"), e.get("refs"), {}))
        ai_rules = []
        for rid, r in self.el.items():
            if self.kind[rid] != "规则" or not (r.get("applies_to") == target or r.get("applies_to") in objs):
                continue
            if r.get("check") is not None and "among" not in r["check"]:
                checks.append(("规则", rid, r["name"], r["check"], r["result"], r.get("condition"), r.get("refs"), r.get("params") or {}))
            elif r.get("result") != "allow" or r.get("check") is None:
                ai_rules.append({"id": rid, "名称": r["name"], "条件": r.get("condition"), "结果": r.get("result"),
                                 "说明": r.get("description"), "出处": r.get("refs"), "判定方式": "AI 理解"})
        rank = {"允许": 0, "提示": 1, "转人工": 2, "拒绝": 3}
        verdict, items, missing = "允许", [], set()
        for kind, cid, name, ex, result, text, refs, params in checks:
            sit.missing = set()
            val = X.holds3(ex, sit)
            fired = None if val is None else ((not val) if result == "deny_if_false" else val)
            res = "deny" if result == "deny_if_false" else result
            by_ai = [f"参数.{k}" for k, v in params.items() if v.get("by") == "AI 理解"]
            item = {"类别": kind, "id": cid, "名称": name, "条件": text, "出处": refs,
                    "判定方式": "系统判定，输入由 AI 理解（" + "、".join(by_ai) + "）" if by_ai else "系统判定"}
            if kind == "规则":
                item["说明"] = self.el[cid].get("description")
            if fired is None:
                item["结果"] = "缺少信息，无法判定"
                item["需要补充"] = sorted(sit.missing)
                missing |= sit.missing
            elif fired:
                v = {"deny": "拒绝", "escalate": "转人工", "flag": "提示"}.get(res, res)
                item["结果"] = f"命中：{v}"
                if rank.get(v, 0) > rank[verdict]:
                    verdict = v
            else:
                item["结果"] = "未命中"
            items.append(item)
        if missing and verdict in ("允许", "提示"):
            verdict = "需要补充信息"
        body = {"判定对象": self.label(target), "判定": verdict}
        if self.kind[target] == "业务活动":
            body["执行角色"] = self.label(e.get("role"))
            if e.get("confirmed_by"):
                body["确认角色"] = self.label(e["confirmed_by"])
            if e.get("capability"):
                body["能力边界"] = self.el[e["capability"]].get("boundary")
        if missing:
            body["需要补充"] = {"概念": sorted(missing),
                            "说明": "按题目给出的情境补充后再调用；题目说明未录入的记录属性传 null，不知道的不要传。题目没有给出的，回答时说明还需要什么信息。"}
        body.update({"系统判定": items, "只能由 AI 理解的规则": ai_rules, "使用的情境": sit.given})
        scenes = self.match_scenes(sit.given)
        if scenes:
            body["命中的决策场景"] = scenes
            body["决策场景说明"] = "多条路可选：只列出方案、适用条件和由谁选定，不替人选择。"
        return self.envelope(body)

    # ---------- 查询 6：事实计算 ----------

    def compute_fact(self, fact: str, situation: dict | None = None) -> dict:
        r = self.el.get(fact)
        if r and self.kind[fact] == "规则" and isinstance(r.get("check"), dict) and "among" in r["check"]:
            return self._order(fact, situation or {})
        fid = fact if fact in self.el and self.kind[fact] == "业务事实" else self.resolve(fact)
        if not fid or self.kind.get(fid) != "业务事实":
            r = self.search(fact, types=["业务事实"], limit=5)
            return self.envelope({"结果": "未找到", "说明": f"“{fact}”不是模型中的业务事实", "候选": r.get("结果")})
        f = self.el[fid]
        if f.get("expr") is None:
            return self.envelope({"业务事实": self.label(fid), "结果": "无法计算", "说明": "该事实的口径只有文字，没有受限表达式",
                                  "口径": f.get("rule"), "出处": f.get("refs")})
        sit, bad = self._sit(situation)
        if bad:
            return self._bad(bad)
        v = X.value_of3(f["expr"], sit)
        body = {"业务事实": self.label(fid), "口径": f.get("rule"), "缺少数据时": f.get("when_missing"), "出处": f.get("refs"),
                "判定方式": "系统计算"}
        if v is None:
            body.update({"结果": "缺少信息，无法计算", "需要补充": sorted(sit.missing),
                         "说明": "按题目给出的情境补充后再调用；题目说明未录入的记录属性传 null，不知道的不要传。"})
        else:
            body["结果"] = v
        body["使用的情境"] = sit.given
        scenes = self.match_scenes(sit.given)
        if scenes:
            body["命中的决策场景"] = scenes
        return self.envelope(body)

    def _order(self, rid: str, situation: dict) -> dict:
        r, ex = self.el[rid], self.el[rid]["check"]
        items = situation.get(ex["among"])
        body = {"计算规则": self.label(rid), "规则": r.get("result"), "出处": r.get("refs"), "判定方式": "系统计算"}
        if not isinstance(items, list) or not all(isinstance(i, dict) and "id" in i for i in items):
            body.update({"结果": "无法计算", "说明": f"situation 需要 “{ex['among']}”: 记录列表，每条带 id 和下列概念",
                         "需要的概念": self.needs(ex)})
            return self.envelope(body)
        bad: list[str] = []
        items = [self._norm(i, bad) for i in items]
        if bad:
            return self._bad(bad)
        sit = X.Situation({}, self.facts_by_ref)
        try:
            v = X.order_of(ex, items, sit)
        except (X.ExprError, TypeError) as e:
            body.update({"结果": "无法计算", "说明": str(e), "需要的概念": self.needs(ex)})
            return self.envelope(body)
        body["结果"] = v if v != "未定义" else "未定义（需求没有规定这种情况怎么处理，交人判断）"
        inc = [i["id"] for i in items if X.holds(ex.get("include") or {"all": []}, sit, [i])]
        body["参与排序"] = inc
        body["不参与排序"] = [i["id"] for i in items if i["id"] not in inc]
        return self.envelope(body)

    def match_scenes(self, given: dict) -> list[dict]:
        """对场景识别规则求值，列出命中的决策场景和候选方案（白皮书 v4.1，5.6）。规则只给候选，不替人选择。"""
        out = []
        for sid, s in self.el.items():
            if self.kind[sid] != "决策场景":
                continue
            rules = [self.el[r] for r in s.get("recognized_by") or [] if self.el[r].get("check") is not None]
            hit = [r for r in rules if X.holds3(r["check"], X.Situation3(given, self.facts_by_ref))]
            if not hit:
                continue

            def cond(p, k):
                xs = [self.el[r].get("condition") for r in self.el[p["id"]].get(k) or []]
                return "；".join(x for x in xs if x) or None
            out.append({"id": sid, "名称": s["name"], "识别条件": "；".join(r.get("condition") or "" for r in hit),
                        "识别规则": [r["id"] for r in hit], "出处": s.get("refs"),
                        "方案": [{"id": p["id"], "名称": p["name"], "适用条件": cond(p, "enabled_by"),
                                "取舍": p.get("tradeoff"), "选定方式": p.get("selection"), "由谁选定": self.label(p.get("chosen_by")),
                                "判断指引": p.get("guidance"),
                                "选定后的活动": "、".join(self.label(a) for a in p.get("via_tool") or []) or None,
                                "系统外办理": p.get("outside"),
                                "状态": p.get("status"), "出处": p.get("refs")} for p in s.get("plans") or []]})
        return out


def glossary_def(term: str) -> str | None:
    text = GLOSSARY.read_text(encoding="utf-8")
    m = re.search(r"\*\*" + re.escape(term) + r"\*\*[:：]\s*\n(.+?)(?:\n\n|\Z)", text, flags=re.S)
    return m.group(1).strip() if m else None


M = Model()


_known: list[str] = []


def known_ids() -> list[str]:
    """服务中的全部编号：元素，以及“元素/属性名”形式的记录属性。按长度从长到短，供 ids_in 先匹配长的。"""
    if not _known:
        ids = list(M.el)
        for i in list(M.el):
            for a in M.el[i].get("attributes") or []:
                if isinstance(a, dict) and "name" in a:
                    ids.append(f"{i}/{a['name']}")
        _known.extend(sorted(ids, key=len, reverse=True))
    return _known


def ids_in(text: str) -> list[str]:
    """文字中出现的元素编号，按服务中已知的编号匹配（属性名可能含空格，不能用正则截取）。按出现位置排序。"""
    found, taken = [], []
    for i in known_ids():
        for m in re.finditer(re.escape(i), text):
            if any(s <= m.start() < e for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), i))
    out = []
    for _, i in sorted(found):
        if i not in out:
            out.append(i)
    return out
