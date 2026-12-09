"""无版本记录的产物对比（compare.py artifact-diff 的实现）。只用标准库。

compare-artifacts 技能专用，命令入口是同目录的 compare.py。

两个已挖掘的 db，挖掘时的元模型和 skill 版本都不可考，只能从产物本身对齐，逐节点比较内容。
计算顺序：
  认表 → 节点配对（业务键 → 对照文件 → 规范化 code）→ 没配上的节点分组、预选候选（交给模型判断）
  → 标出口径变化的类（只是说明）→ 结构表（各类的路径与填充率，识别改名和动态键区）→ 逐节点内容差异 → 关系 → 数量总览 → 质量提示。
后一步依赖前一步的配对结果。
"""
from __future__ import annotations

import html
import json
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

DEFAULTS = {
    "min_agreement": 0.9,   # 改名：已配对节点上，旧路径与新路径取值一致的比例下限
    "min_pairs": 5,         # 改名：参与比较的已配对节点数下限
    "min_distinct": 3,      # 改名：旧路径至少有几种不同取值，防止状态、布尔这类值误判
    "scope_overlap": 0.1,   # 口径变化（只作说明）：配上的节点数 / 两边较少一方的节点数，低于此值标为口径变化
    "cand_k": 5,            # 每个没配上的节点最多给模型几个候选
    "cand_common": 0.5,     # 预选候选时，出现在两库超过此比例节点里的词不算
    "dyn_min_keys": 20,     # 动态键区：一个对象位置上至少有多少种不同的键
    "dyn_max_share": 0.2,   # 动态键区：每个键平均出现在多少比例的对象里（越低越像数据而不是字段名）
    "max_entries": 300,     # 每个节点最多保留多少条差异，其余只计数
    "max_value": 2000,      # 每个取值最多保留多少字
    "max_pairs": 5000,      # 识别改名时最多用多少对已配对节点
}
SYSTEM_COLUMNS = {"metagraph_id", "metagraph_rel_id", "source_metagraph_id", "target_metagraph_id",
                  "created_by", "creation_date", "last_updated_by", "last_update_date", "delete_flag"}
ID_FIELDS = ("code", "id", "key", "name")  # 优先用这几个；都不合适时，用两边每个元素都有且取值各不相同的其他字段
STATUS_NAMES = {"changed": "内容有变化", "evidence_only": "只有证据变化", "unchanged": "无变化",
                "only_a": "只在旧库", "only_b": "只在新库", "related": "关联（模型推断）"}
HOW_NAMES = {"key": "业务键相同", "mapping": "对照文件", "normalized": "code 规范化后相同"}
BOUNDARY = [
    "本报告只描述两个库的差异，不判断哪个对：没有版本记录，也没有标准答案可对照。",
    "“只在旧库”只表示新库里找不到，可能是产品代码删了，也可能是这次没挖到，本报告分不出来。",
    "两个库挖掘时用的元模型和 skill 版本不可考，本报告不推测版本。",
    "不同 class_code 的节点不做模型对照：节点类型不同，不可比；跨类节点只按“只在旧库/只在新库”展示。",
]


# ---------- 读取 ----------

def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _connect(db: str) -> sqlite3.Connection:
    if not Path(db).exists():
        sys.exit(f"db 不存在：{db}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _schema(con) -> dict:
    out = {}
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                               "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        out[name] = {c[1]: (c[2] or "").upper() for c in con.execute(f"PRAGMA table_info({_qi(name)})")}
    return out


def detect_tables(schema: dict, node_table=None, rel_table=None) -> tuple:
    """节点表：有 class_code 和 code 列；关系表：有 source_metagraph_id 和 target_metagraph_id 列。"""
    if not node_table:
        c = sorted((t for t, cols in schema.items() if {"class_code", "code"} <= cols.keys()),
                   key=lambda t: ("metagraph_id" not in schema[t], t))
        node_table = c[0] if c else None
    if not rel_table:
        c = sorted(t for t, cols in schema.items() if {"source_metagraph_id", "target_metagraph_id"} <= cols.keys())
        rel_table = c[0] if c else None
    return node_table, rel_table


def _parse(v):
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in ("[", "{"):
            try:
                return json.loads(s)
            except ValueError:
                return v
    return v


def _empty(v) -> bool:
    return v is None or v == [] or v == {} or (isinstance(v, str) and v.strip() in ("", "null"))


def _all_empty(v) -> bool:
    if isinstance(v, dict):
        return all(_all_empty(x) for x in v.values())
    if isinstance(v, list):
        return all(_all_empty(x) for x in v)
    return _empty(v)


def _scalar(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    return str(v).strip()


def _clip(v, n: int):
    if v is None or isinstance(v, (int, float, bool)):
        return v
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= n else s[:n] + f"…（共 {len(s)} 字）"


def load_side(db: str, node_table=None, rel_table=None) -> dict:
    con = _connect(db)
    schema = _schema(con)
    nt, rt = detect_tables(schema, node_table, rel_table)
    side = {"db": db, "schema": schema, "node_table": nt, "rel_table": rt, "blocked": None,
            "nodes": {}, "rels": {}, "dup_keys": [], "empty_keys": 0, "dangling": 0, "dup_rels": 0}
    if nt is None or not {"class_code", "code"} <= schema.get(nt, {}).keys():
        side["blocked"] = "找不到节点表（需要有 class_code 和 code 列）"
        con.close()
        return side
    live = " WHERE delete_flag = 'N'" if "delete_flag" in schema[nt] else ""
    id_to_key = {}
    for r in con.execute(f"SELECT * FROM {_qi(nt)}{live}"):
        r = dict(r)
        if not r.get("class_code") or not r.get("code"):
            side["empty_keys"] += 1
            continue
        k = f"{r['class_code']}:{r['code']}"
        if k in side["nodes"]:
            side["dup_keys"].append(k)
        side["nodes"][k] = {c: _parse(v) for c, v in r.items() if c not in SYSTEM_COLUMNS}
        if "metagraph_id" in r:
            id_to_key[r["metagraph_id"]] = k
    if rt and id_to_key and {"source_metagraph_id", "target_metagraph_id"} <= schema[rt].keys():
        rlive = " WHERE delete_flag = 'N'" if "delete_flag" in schema[rt] else ""
        for r in con.execute(f"SELECT * FROM {_qi(rt)}{rlive}"):
            r = dict(r)
            s, t = id_to_key.get(r["source_metagraph_id"]), id_to_key.get(r["target_metagraph_id"])
            if s is None or t is None:
                side["dangling"] += 1
                continue
            if (s, t) in side["rels"]:
                side["dup_rels"] += 1
            side["rels"][(s, t)] = {c: _parse(v) for c, v in r.items() if c not in SYSTEM_COLUMNS}
    con.close()
    side["dup_keys"] = sorted(set(side["dup_keys"]))
    return side


def _cls(key: str) -> str:
    return key.split(":", 1)[0]


# ---------- 配对 ----------

def norm_code(cls: str, code: str) -> str:
    """去掉类名前缀，忽略大小写和标点：类 X 下的 OrderService_getById 与 X-OrderServiceGetById 相同。"""
    c = code.lower()
    for sep in ("-", "_", ".", ":"):
        if c.startswith(cls.lower() + sep):
            c = c[len(cls) + 1:]
            break
    return re.sub(r"[^0-9a-z一-鿿]", "", c)


def load_mapping(path: str) -> list[dict]:
    """对照文件：JSON 数组或 JSONL，每条 {a, b, kind: same|related, source, confidence, reason}。"""
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    recs = json.loads(text) if text.startswith("[") else [json.loads(x) for x in text.splitlines() if x.strip()]
    out = []
    for m in recs:
        if not m.get("a") or not m.get("b"):
            sys.exit(f"对照文件的每条都要有 a 和 b：{m}")
        out.append({"a": m["a"], "b": m["b"], "kind": m.get("kind", "same"), "source": m.get("source", "未注明"),
                    "confidence": m.get("confidence", "suspect"), "reason": m.get("reason", "")})
    return out


def pair_nodes(a: dict, b: dict, mapping: list[dict]) -> dict:
    ka, kb = set(a["nodes"]), set(b["nodes"])
    pairs = {k: {"b": k, "how": "key"} for k in sorted(ka & kb)}
    used_b = set(ka & kb)
    related, issues = [], []
    for m in mapping:
        if m["a"] not in ka or m["b"] not in kb:
            issues.append({**m, "problem": "键不在库中"})
        elif _cls(m["a"]) != _cls(m["b"]):
            issues.append({**m, "problem": "跨类节点不可比，不使用"})
        elif m["kind"] == "related":
            related.append(m)
        elif m["a"] in pairs or m["b"] in used_b:
            issues.append({**m, "problem": "其中一方已经配上了别的节点"})
        else:
            pairs[m["a"]] = {"b": m["b"], "how": "mapping", "source": m["source"],
                             "confidence": m["confidence"], "reason": m["reason"]}
            used_b.add(m["b"])
    ga, gb = defaultdict(list), defaultdict(list)
    for k in sorted(ka - pairs.keys()):
        ga[(_cls(k), norm_code(_cls(k), k.split(":", 1)[1]))].append(k)
    for k in sorted(kb - used_b):
        gb[(_cls(k), norm_code(_cls(k), k.split(":", 1)[1]))].append(k)
    ambiguous = []
    for nk, la in sorted(ga.items()):
        lb = gb.get(nk)
        if not lb or not nk[1]:
            continue
        if len(la) == 1 and len(lb) == 1:
            pairs[la[0]] = {"b": lb[0], "how": "normalized"}
        else:
            ambiguous.append({"a": la, "b": lb})
    return {"pairs": pairs, "related": related, "ambiguous": ambiguous, "issues": issues}


def _source_types(node: dict) -> set:
    ev = node.get("source_evidence")
    items = ev if isinstance(ev, list) else [ev] if isinstance(ev, dict) else []
    types = {str(e["sourceType"]) for e in items if isinstance(e, dict) and e.get("sourceType")}
    return types or {"未注明"}


def _neighbors(side: dict) -> dict:
    nb = defaultdict(set)
    for s, t in side["rels"]:
        nb[s].add(t)
        nb[t].add(s)
    return nb


def scope_changes(a, b, pr, opts) -> list[dict]:
    """两边 code 几乎不重合的类：很可能是换了一种东西来挖。只作说明，不决定哪些节点交给模型。"""
    ca = Counter(_cls(k) for k in a["nodes"])
    cb = Counter(_cls(k) for k in b["nodes"])
    paired = Counter(_cls(k) for k in pr["pairs"])
    out = []
    for c in sorted(ca.keys() & cb.keys()):
        overlap = paired[c] / min(ca[c], cb[c])
        if overlap >= opts["scope_overlap"]:
            continue
        ta = Counter(t for k in a["nodes"] if _cls(k) == c for t in _source_types(a["nodes"][k]))
        tb = Counter(t for k in b["nodes"] if _cls(k) == c for t in _source_types(b["nodes"][k]))
        out.append({"class": c, "count_a": ca[c], "count_b": cb[c], "paired": paired[c],
                    "overlap": round(overlap, 4), "source_types_a": dict(ta), "source_types_b": dict(tb),
                    "source_changed": set(ta) != set(tb),
                    "related_links": sum(1 for m in pr["related"] if _cls(m["a"]) == c)})
    return out


# ---------- 没配上的节点：分组与候选 ----------


def residue_groups(a, b, pr) -> list[dict]:
    """没配上、也不在对照文件里的节点，分组交给模型判断。
    只把同一个类两边都有剩余的自成一组；不同 class_code 的节点类型不同、不可比，不生成跨类组。"""
    hit_b = {v["b"] for v in pr["pairs"].values()}
    rel_a = {m["a"] for m in pr["related"]}
    rel_b = {m["b"] for m in pr["related"]}
    ra, rb = defaultdict(list), defaultdict(list)
    for k in sorted(a["nodes"]):
        if k not in pr["pairs"] and k not in rel_a:
            ra[_cls(k)].append(k)
    for k in sorted(b["nodes"]):
        if k not in hit_b and k not in rel_b:
            rb[_cls(k)].append(k)
    return [{"group": c, "a": ra[c], "b": rb[c]} for c in sorted(ra.keys() & rb.keys())]


def _words(text: str) -> set:
    """切词：驼峰、下划线、标点处断开；中文取相邻两字。"""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text).lower()
    out = {w for w in re.findall(r"[a-z]{2,}|[0-9]{2,}", text)}
    for run in re.findall(r"[一-鿿]+", text):
        out |= {run} if len(run) == 1 else {run[i:i + 2] for i in range(len(run) - 1)}
    return out


def _texts(key: str, n: dict) -> tuple[str, str]:
    """(用来切词的文字, 用来查“提到对方 code”的全文)。全文含 metadata 里的标量值，截到 4000 字。"""
    code = key.split(":", 1)[1]
    head = " ".join(str(x) for x in (code, n.get("name"), n.get("description")) if not _empty(x))
    meta = " ".join(_flat_simple(n.get("metadata_content")).values()) if isinstance(n.get("metadata_content"), dict) else ""
    return head, (head + " " + meta)[:4000].lower()


def candidates(a, b, pr, groups, opts) -> dict:
    """为每个没配上的节点在同组的另一边预选候选，只是缩小范围，对不对由模型判断。
    依据三样：名称、描述、code 里的共同词（按稀有程度加权）；一方的文字里直接出现了另一方的 code；
    已配上的共同邻居。"""
    import math
    nba, nbb = _neighbors(a), _neighbors(b)
    a2b = {ka: v["b"] for ka, v in pr["pairs"].items()}
    out = {}
    # 词的稀有程度按两个库的全部节点算，组很小时也不失真
    df, total = Counter(), 0
    for side in (a, b):
        for k, n in side["nodes"].items():
            df.update(_words(_texts(k, n)[0]))
            total += 1
    idf = {w: math.log(total / d) for w, d in df.items() if d / total <= opts["cand_common"] and d < total}
    for g in groups:
        words, full, codes = {}, {}, {}
        for side, keys in (("a", g["a"]), ("b", g["b"])):
            nodes = (a if side == "a" else b)["nodes"]
            for k in keys:
                head, blob = _texts(k, nodes[k])
                words[(side, k)], full[(side, k)] = _words(head), blob
                c = k.split(":", 1)[1].lower()
                codes[(side, k)] = c if len(c) >= 4 else None
        vec = {sk: {w: idf[w] for w in ws if w in idf} for sk, ws in words.items()}
        norm = {sk: math.sqrt(sum(x * x for x in v.values())) or 1.0 for sk, v in vec.items()}
        post = defaultdict(list)
        for k in g["b"]:
            for w in vec[("b", k)]:
                post[w].append(k)
        nb_a = {k: {a2b[x] for x in nba.get(k, ()) if x in a2b} for k in g["a"]}
        nb_b = {k: set(nbb.get(k, ())) for k in g["b"]}
        scores = defaultdict(dict)  # (ka, kb) -> 依据
        for ka in g["a"]:
            acc = Counter()
            for w, x in vec[("a", ka)].items():
                for kb in post[w]:
                    acc[kb] += x * vec[("b", kb)][w]
            for kb, dot in acc.items():
                scores[(ka, kb)]["text"] = dot / norm[("a", ka)] / norm[("b", kb)]
            for kb in g["b"]:
                if codes[("b", kb)] and codes[("b", kb)] in full[("a", ka)] or \
                        codes[("a", ka)] and codes[("a", ka)] in full[("b", kb)]:
                    scores[(ka, kb)]["mention"] = True
                shared = nb_a[ka] & nb_b[kb]
                if shared:
                    scores[(ka, kb)]["neighbors"] = sorted(shared)[:5]

        def info(ka, kb, ev):
            sw = sorted(set(vec[("a", ka)]) & set(vec[("b", kb)]), key=lambda w: -idf[w])[:6]
            sc = ev.get("text", 0) + (1 if ev.get("mention") else 0) + 0.2 * min(len(ev.get("neighbors", [])), 3)
            return round(sc, 3), {"score": round(sc, 3), "shared_words": sw, "mentions_code": bool(ev.get("mention")),
                                  "shared_neighbors": ev.get("neighbors", [])}

        by_a, by_b = defaultdict(list), defaultdict(list)
        for (ka, kb), ev in scores.items():
            sc, d = info(ka, kb, ev)
            if sc > 0:
                by_a[ka].append((sc, kb, d))
                by_b[kb].append((sc, ka, d))
        k = opts["cand_k"]
        for ka in g["a"]:
            out[("a", ka)] = [{"key": kb, **d} for sc, kb, d in sorted(by_a[ka], key=lambda x: (-x[0], x[1]))[:k]]
        for kb in g["b"]:
            out[("b", kb)] = [{"key": ka, **d} for sc, ka, d in sorted(by_b[kb], key=lambda x: (-x[0], x[1]))[:k]]
    return out


def matching(a, b, pr, opts) -> dict:
    """待模型判断的清单：forward 是新库节点（各自的候选在旧库），reverse 是旧库节点。每条自成一体，可以切片分批。"""
    groups = residue_groups(a, b, pr)
    cand = candidates(a, b, pr, groups, opts)
    nba, nbb = _neighbors(a), _neighbors(b)

    def brief(side, k, nb, n=400):
        node = side["nodes"][k]
        return {"key": k, "name": _clip(node.get("name"), 200), "description": _clip(node.get("description"), n),
                "source_types": sorted(_source_types(node)), "neighbors": sorted(nb.get(k, ()))[:15]}

    fwd, rev, summary = [], [], []
    for g in groups:
        for k in g["b"]:
            fwd.append({"group": g["group"], **brief(b, k, nbb), "candidates": [
                {**brief(a, c["key"], nba, 200), **{x: y for x, y in c.items() if x != "key"}} for c in cand[("b", k)]]})
        for k in g["a"]:
            rev.append({"group": g["group"], **brief(a, k, nba), "candidates": [
                {**brief(b, c["key"], nbb, 200), **{x: y for x, y in c.items() if x != "key"}} for c in cand[("a", k)]]})
        summary.append({"group": g["group"], "classes_a": sorted({_cls(k) for k in g["a"]}),
                        "classes_b": sorted({_cls(k) for k in g["b"]}), "a": len(g["a"]), "b": len(g["b"]),
                        "a_with_candidates": sum(1 for k in g["a"] if cand[("a", k)]),
                        "b_with_candidates": sum(1 for k in g["b"] if cand[("b", k)])})
    return {"groups": summary, "forward": fwd, "reverse": rev}


def merge_matches(forward: list, reverse: list, existing: list | None = None) -> list[dict]:
    """合并模型两个方向的判断，写成对照文件的条目。
    每条判断 {"a", "b", "kind": "same"|"related", "reason"}。两个方向都选中的标“疑似（两次一致）”，
    只有一个方向选中的标“疑似（不稳定）”。只有两个方向都判为 same、且两边各自只有这一个 same 时才记 same，
    其余记 related。已有对照文件里出现过的节点对原样保留，不覆盖。
    不同 class_code 的节点不做对照：这类判断和已有条目直接丢弃，不写入对照文件。"""
    existing = [m for m in (existing or []) if _cls(m["a"]) == _cls(m["b"])]
    seen = {(m["a"], m["b"]) for m in existing}
    taken_a = {m["a"] for m in existing if m.get("kind", "same") == "same"}
    taken_b = {m["b"] for m in existing if m.get("kind", "same") == "same"}
    got = defaultdict(dict)
    for direction, items in (("forward", forward), ("reverse", reverse)):
        for x in items:
            if not x.get("a") or not x.get("b"):
                continue
            if _cls(x["a"]) != _cls(x["b"]):
                continue
            got[(x["a"], x["b"])][direction] = {"kind": x.get("kind", "related"), "reason": x.get("reason", "")}
    same = {p for p, d in got.items() if len(d) == 2 and all(v["kind"] == "same" for v in d.values())}
    ca, cb = Counter(p[0] for p in same), Counter(p[1] for p in same)
    out = []
    for (ka, kb), d in sorted(got.items()):
        if (ka, kb) in seen:
            continue
        one_to_one = (ka, kb) in same and ca[ka] == 1 and cb[kb] == 1 and ka not in taken_a and kb not in taken_b
        reason = "；".join(f"{'正向' if k == 'forward' else '反向'}：{v['reason']}" for k, v in sorted(d.items()) if v["reason"])
        out.append({"a": ka, "b": kb, "kind": "same" if one_to_one else "related", "source": "model",
                    "confidence": "疑似（两次一致）" if len(d) == 2 else "疑似（不稳定）", "reason": reason})
    return existing + out


# ---------- 结构（路径） ----------

def path_patterns(trees_a: list, trees_b: list, opts) -> tuple[dict, list]:
    """逐层展开，数组下标记为 []；键名像数据的对象（动态键区）记为 <*>。
    返回 ({"a": {模式: 有非空叶子的树编号集合}, "b": ...}, 动态键区列表)。"""
    leaves = {"a": defaultdict(set), "b": defaultdict(set)}
    dynamic = []
    frontier = [("a", i, "", t) for i, t in enumerate(trees_a)] + [("b", i, "", t) for i, t in enumerate(trees_b)]
    while frontier:
        stats = defaultdict(lambda: [0, Counter()])
        for _, _, p, v in frontier:
            if isinstance(v, dict) and p:
                stats[p][0] += 1
                stats[p][1].update(v.keys())
        dyn = set()
        for p, (inst, keys) in stats.items():
            if len(keys) >= opts["dyn_min_keys"] and sum(keys.values()) / len(keys) / inst <= opts["dyn_max_share"]:
                dyn.add(p)
                dynamic.append({"path": p + ".<*>", "keys": len(keys), "objects": inst})
        nxt = []
        for s, i, p, v in frontier:
            if isinstance(v, dict):
                for k, x in v.items():
                    nxt.append((s, i, p + ".<*>" if p in dyn else (f"{p}.{k}" if p else str(k)), x))
            elif isinstance(v, list):
                for x in v:
                    nxt.append((s, i, p + "[]", x))
            elif not _empty(v) and p:
                leaves[s][p].add(i)
        frontier = nxt
    return leaves, dynamic


def _flat_simple(tree, prefix="", out=None) -> dict:
    """只走对象层，取标量叶子；标量数组整体当一个值。用于识别改名。"""
    out = {} if out is None else out
    if isinstance(tree, dict):
        for k, v in tree.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                _flat_simple(v, p, out)
            elif isinstance(v, list):
                if v and all(not isinstance(x, (dict, list)) for x in v):
                    out[p] = json.dumps(sorted(_scalar(x) for x in v), ensure_ascii=False)
            elif not _empty(v):
                out[p] = _scalar(v)
    return out


def detect_renames(a, b, pairs, opts) -> list[dict]:
    """旧库独有的路径，在已配对节点上与新库独有的某条路径取值高度一致，就是改名（或搬家）。"""
    flat_a = {k: _flat_simple(n) for k, n in a["nodes"].items()}
    flat_b = {k: _flat_simple(n) for k, n in b["nodes"].items()}
    paths_a = set().union(*flat_a.values()) if flat_a else set()
    paths_b = set().union(*flat_b.values()) if flat_b else set()
    only_a, only_b = paths_a - paths_b, paths_b - paths_a
    plist = sorted((ka, v["b"]) for ka, v in pairs.items())
    if len(plist) > opts["max_pairs"]:
        plist = sorted(random.Random(0).sample(plist, opts["max_pairs"]))
    index = defaultdict(list)
    for pi, (_, kb) in enumerate(plist):
        for g, v in flat_b[kb].items():
            if g in only_b:
                index[(pi, v)].append(g)
    found, used = [], set()
    for f in sorted(only_a):
        hits, n, distinct = Counter(), 0, set()
        for pi, (ka, _) in enumerate(plist):
            v = flat_a[ka].get(f)
            if v is None:
                continue
            n += 1
            distinct.add(v)
            hits.update(index.get((pi, v), ()))
        if n < opts["min_pairs"] or len(distinct) < opts["min_distinct"]:
            continue
        cands = sorted(((h / n, g) for g, h in hits.items() if h / n >= opts["min_agreement"] and g not in used),
                       key=lambda x: (-x[0], x[1]))
        if not cands or (len(cands) > 1 and cands[0][0] == cands[1][0]):
            continue
        used.add(cands[0][1])
        found.append({"from": f, "to": cands[0][1], "agreement": round(cands[0][0], 4), "pairs": n})
    return found


def structure(nodes_a: dict, nodes_b: dict, renames: dict, opts, group=_cls) -> dict:
    """各组（默认按类）的路径表：旧填充率、新填充率、状态。"""
    ga, gb = defaultdict(list), defaultdict(list)
    for k in sorted(nodes_a):
        ga[group(k)].append(nodes_a[k])
    for k in sorted(nodes_b):
        gb[group(k)].append(nodes_b[k])
    out = {}
    targets = set(renames.values())
    for c in sorted(ga.keys() | gb.keys()):
        leaves, dynamic = path_patterns(ga[c], gb[c], opts)
        na, nb = len(ga[c]), len(gb[c])
        rows = []
        for p in sorted(leaves["a"].keys() | leaves["b"].keys()):
            fa = round(len(leaves["a"].get(p, ())) / na, 4) if na else None
            fb = round(len(leaves["b"].get(p, ())) / nb, 4) if nb else None
            base = p[:-2] if p.endswith("[]") else p
            if p in leaves["a"] and p in leaves["b"]:
                st = "kept"
            elif p in leaves["a"]:
                st = "renamed" if base in renames else "only_a"
            elif base in targets:
                continue  # 改名的目标，已在旧路径那一行说明
            else:
                st = "only_b"
            row = {"path": p, "fill_a": fa, "fill_b": fb, "status": st}
            if st == "renamed":
                row["to"] = renames[base]
            rows.append(row)
        out[c] = {"count_a": na, "count_b": nb, "rows": rows, "dynamic": dynamic}
    return out


# ---------- 逐节点差异 ----------

def _id_field(xa: list, xb: list):
    elems = xa + xb
    if not elems or not all(isinstance(e, dict) for e in elems):
        return None
    common = set.intersection(*({k for k, v in e.items() if isinstance(v, (str, int, float)) and not _empty(v)}
                                for e in elems))

    def unique(lst, f):
        vals = [_scalar(e[f]) for e in lst]
        return len(vals) == len(set(vals))

    ok = [f for f in common if unique(xa, f) and unique(xb, f)]
    for f in ID_FIELDS:
        if f in ok:
            return f
    # 其余候选里，取两边取值重合最多的：标识的值在两边应当保留下来
    def kept(f):
        return len({_scalar(e[f]) for e in xa} & {_scalar(e[f]) for e in xb})
    return min(ok, key=lambda f: (-kept(f), f)) if ok else None


def diff_tree(x, y, path, out: list):
    if _empty(x) and _empty(y):
        return
    if isinstance(x, dict) and isinstance(y, dict):
        for k in sorted(set(x) | set(y), key=str):
            diff_tree(x.get(k), y.get(k), f"{path}.{k}" if path else str(k), out)
        return
    if isinstance(x, list) and isinstance(y, list):
        if all(not isinstance(e, (dict, list)) for e in x + y):
            sx = {_scalar(e) for e in x if not _empty(e)}
            sy = {_scalar(e) for e in y if not _empty(e)}
            if sx != sy:
                out.append({"path": path, "op": "list", "removed": sorted(sx - sy), "added": sorted(sy - sx)})
            return
        f = _id_field(x, y)
        if f:
            mx = {_scalar(e[f]): e for e in x}
            my = {_scalar(e[f]): e for e in y}
            for k in sorted(mx.keys() | my.keys()):
                diff_tree(mx.get(k), my.get(k), f"{path}[{f}={k}]", out)
            return
        for i in range(max(len(x), len(y))):
            diff_tree(x[i] if i < len(x) else None, y[i] if i < len(y) else None, f"{path}[{i}]", out)
        return
    if _empty(x):
        out.append({"path": path, "op": "added", "after": y})
    elif _empty(y):
        out.append({"path": path, "op": "removed", "before": x})
    elif isinstance(x, (dict, list)) or isinstance(y, (dict, list)) or _scalar(x) != _scalar(y):
        out.append({"path": path, "op": "changed", "before": x, "after": y})


def _is_evidence(path: str) -> bool:
    return any(seg in ("evidence", "source_evidence") for seg in re.split(r"[.\[]", path))


def _pattern(path: str) -> str:
    return re.sub(r"\[[^\]]*\]", "[]", path)


def node_entries(x: dict, y: dict, renames: dict, ignore: list[str]) -> list[dict]:
    raw = []
    diff_tree(x, y, "", raw)
    raw = [e for e in raw if not any(e["path"] == p or e["path"].startswith(p + ".") or e["path"].startswith(p + "[")
                                     for p in ignore)]
    added = {e["path"]: e for e in raw if e["op"] == "added"}
    out, consumed = [], set()
    for e in raw:
        to = renames.get(e["path"])
        if e["op"] == "removed" and to and to in added:
            consumed.add(to)
            same = _scalar(e["before"]) == _scalar(added[to]["after"])
            out.append({"path": e["path"], "op": "renamed", "to": to, "before": e["before"],
                        "after": added[to]["after"], "quiet": same})
        else:
            out.append(e)
    out = [e for e in out if not (e["op"] == "added" and e["path"] in consumed)]
    for e in out:
        e["evidence"] = _is_evidence(e["path"])
    return out


def _shape(entries: list[dict], opts) -> tuple[list, int]:
    kept = []
    for e in entries[:opts["max_entries"]]:
        e = dict(e)
        for k in ("before", "after"):
            if k in e:
                e[k] = _clip(e[k], opts["max_value"])
        kept.append(e)
    return kept, len(entries)


def _status(entries: list[dict]) -> str:
    loud = [e for e in entries if not e.get("quiet")]
    if not loud:
        return "unchanged"
    return "evidence_only" if all(e["evidence"] for e in loud) else "changed"


def _brief(n: dict, opts) -> dict:
    return {k: _clip(n.get(k), 400) for k in ("name", "description", "application_code", "category")
            if not _empty(n.get(k))}


def relations(a, b, pairs, renames, ignore, opts) -> tuple[dict, dict]:
    """关系按两端节点配对后比较。返回 (按节点归档的连线差异, 按类对的统计)。"""
    to_b = {ka: v["b"] for ka, v in pairs.items()}
    to_a = {v["b"]: ka for ka, v in pairs.items()}
    per_node = defaultdict(list)
    summary = defaultdict(Counter)
    hit = set()
    for (s, t), ra in sorted(a["rels"].items()):
        sb, tb = to_b.get(s), to_b.get(t)
        pat = f"{_cls(s)} → {_cls(t)}"
        summary[pat]["count_a"] += 1
        changes = []
        if sb is None or tb is None:
            fate = "endpoint_gone"
        elif (sb, tb) in b["rels"]:
            hit.add((sb, tb))
            changes = [e for e in node_entries(ra, b["rels"][(sb, tb)], {}, ignore) if not e["evidence"]]
            fate = "changed" if changes else "kept"
        else:
            fate = "removed"
        summary[pat][fate] += 1
        if fate != "kept":
            shaped, _ = _shape(changes, opts)
            per_node[("a", s)].append({"dir": "out", "other": t, "fate": fate, "changes": shaped})
            per_node[("a", t)].append({"dir": "in", "other": s, "fate": fate, "changes": shaped})
    for (s, t) in sorted(b["rels"]):
        pat = f"{_cls(to_a.get(s, s))} → {_cls(to_a.get(t, t))}"
        summary[pat]["count_b"] += 1
        if (s, t) in hit:
            continue
        summary[pat]["added"] += 1
        for end, other, d in ((s, t, "out"), (t, s, "in")):
            owner = ("a", to_a[end]) if end in to_a else ("b", end)
            per_node[owner].append({"dir": d, "other": other, "fate": "added", "changes": []})
    rows = [{"pattern": p, **{k: c.get(k, 0) for k in
                              ("count_a", "count_b", "kept", "changed", "removed", "endpoint_gone", "added")}}
            for p, c in sorted(summary.items())]
    return per_node, {"rows": rows}


# ---------- 质量 ----------

def quality(side: dict) -> dict:
    by = defaultdict(list)
    for k, n in side["nodes"].items():
        by[_cls(k)].append(n)
    placeholders, empty_struct = [], []
    for c, ns in sorted(by.items()):
        for f in ("name", "name_en", "description"):
            vals = Counter(_scalar(n.get(f)) for n in ns if not _empty(n.get(f)))
            if vals:
                v, cnt = vals.most_common(1)[0]
                if cnt >= 5 and cnt / len(ns) >= 0.2 and len(ns) > 5:
                    placeholders.append({"class": c, "field": f, "value": _clip(v, 80), "count": cnt,
                                         "share": round(cnt / len(ns), 4)})
        hollow = sum(1 for n in ns if isinstance(n.get("metadata_content"), dict)
                     and n["metadata_content"] and _all_empty(n["metadata_content"]))
        if hollow and hollow / len(ns) >= 0.5:
            sample = next(n["metadata_content"] for n in ns if isinstance(n.get("metadata_content"), dict)
                          and n["metadata_content"] and _all_empty(n["metadata_content"]))
            empty_struct.append({"class": c, "count": hollow, "share": round(hollow / len(ns), 4),
                                 "example": _clip(sample, 200)})
    return {"placeholders": placeholders, "empty_structures": empty_struct, "duplicate_keys": side["dup_keys"],
            "empty_keys": side["empty_keys"], "dangling_relations": side["dangling"],
            "duplicate_relations": side["dup_rels"]}


# ---------- 主流程 ----------

def _table_diff(a, b) -> dict:
    def cols(side, t):
        return side["schema"].get(t, {}) if t else {}

    out = {"node_table": [a["node_table"], b["node_table"]], "rel_table": [a["rel_table"], b["rel_table"]]}
    for name, ta, tb in (("node_columns", a["node_table"], b["node_table"]), ("rel_columns", a["rel_table"], b["rel_table"])):
        ca, cb = cols(a, ta), cols(b, tb)
        out[name] = {"only_a": sorted(ca.keys() - cb.keys()), "only_b": sorted(cb.keys() - ca.keys()),
                     "type_changed": [{"column": c, "a": ca[c], "b": cb[c]} for c in sorted(ca.keys() & cb.keys())
                                      if ca[c] != cb[c]]}
    skip = {a["node_table"], a["rel_table"], b["node_table"], b["rel_table"]}
    out["other_tables_only_a"] = sorted(a["schema"].keys() - b["schema"].keys() - skip)
    out["other_tables_only_b"] = sorted(b["schema"].keys() - a["schema"].keys() - skip)
    return out


def artifact_diff(db_a: str, db_b: str, node_table=None, rel_table=None, mapping=None,
                  ignore=(), **overrides) -> dict:
    opts = {**DEFAULTS, **{k: v for k, v in overrides.items() if v is not None}}
    ignore = list(ignore)
    a, b = load_side(db_a, node_table, rel_table), load_side(db_b, node_table, rel_table)
    r = {"a": db_a, "b": db_b, "options": opts, "ignore": ignore, "tables": _table_diff(a, b),
         "blocked": [f"{lab}：{s['blocked']}" for lab, s in (("旧库", a), ("新库", b)) if s["blocked"]]}
    if r["blocked"]:
        return r
    pr = pair_nodes(a, b, mapping or [])
    pairs = pr["pairs"]
    r["pairing"] = {"by": dict(Counter(v["how"] for v in pairs.values())), "ambiguous": pr["ambiguous"],
                    "mapping_issues": pr["issues"], "related": len(pr["related"])}
    r["scope_changes"] = scope_changes(a, b, pr, opts)
    r["matching"] = matching(a, b, pr, opts)
    renames_list = detect_renames(a, b, pairs, opts)
    renames = {x["from"]: x["to"] for x in renames_list}
    r["renames"] = renames_list
    r["structure"] = structure(a["nodes"], b["nodes"], renames, opts)
    r["relation_structure"] = structure({str(k): v for k, v in a["rels"].items()},
                                        {str(k): v for k, v in b["rels"].items()}, {}, opts, group=lambda k: "关系")["关系"] \
        if (a["rels"] or b["rels"]) else None
    rel_nodes, r["relations"] = relations(a, b, pairs, renames, ignore, opts)

    nodes, hot = [], defaultdict(Counter)
    for ka in sorted(a["nodes"]):
        if ka not in pairs:
            continue
        kb = pairs[ka]["b"]
        ent = node_entries(a["nodes"][ka], b["nodes"][kb], renames, ignore)
        st = _status(ent)
        for e in ent:
            if not e.get("quiet") and not e["evidence"]:
                hot[_cls(ka)][_pattern(e["path"])] += 1
        shaped, total = _shape(ent, opts)
        nodes.append({"cls": _cls(ka), "a": ka, "b": kb, "status": st, "how": pairs[ka]["how"],
                      "pair": {k: v for k, v in pairs[ka].items() if k not in ("b", "how")},
                      "name": _clip(b["nodes"][kb].get("name"), 200), "entries": shaped, "total": total,
                      "rels": rel_nodes.get(("a", ka), [])})
    links_a, links_b = defaultdict(list), defaultdict(list)
    for m in pr["related"]:
        info = {"confidence": m["confidence"], "source": m["source"], "reason": m["reason"]}
        links_a[m["a"]].append({"key": m["b"], **info})
        links_b[m["b"]].append({"key": m["a"], **info})
    hit_b = {v["b"] for v in pairs.values()}
    for ka in sorted(a["nodes"].keys() - pairs.keys()):
        nodes.append({"cls": _cls(ka), "a": ka, "b": None, "status": "related" if ka in links_a else "only_a",
                      "name": _clip(a["nodes"][ka].get("name"), 200), "brief": _brief(a["nodes"][ka], opts),
                      "links": links_a.get(ka, []), "entries": [], "total": 0, "rels": rel_nodes.get(("a", ka), [])})
    for kb in sorted(b["nodes"].keys() - hit_b):
        nodes.append({"cls": _cls(kb), "a": None, "b": kb, "status": "related" if kb in links_b else "only_b",
                      "name": _clip(b["nodes"][kb].get("name"), 200), "brief": _brief(b["nodes"][kb], opts),
                      "links": links_b.get(kb, []), "entries": [], "total": 0, "rels": rel_nodes.get(("b", kb), [])})
    r["nodes"] = nodes

    # 模型判断的节点对应：同一 class_code 才收；跨类节点不可比，不做对照。
    model_pairs = []
    for m in pr["related"]:
        na, nb = a["nodes"].get(m["a"], {}), b["nodes"].get(m["b"], {})
        model_pairs.append({
            "a": m["a"], "b": m["b"], "kind": "related",
            "cls_a": _cls(m["a"]), "cls_b": _cls(m["b"]),
            "name_a": _clip(na.get("name"), 200), "name_b": _clip(nb.get("name"), 200),
            "desc_a": _clip(na.get("description"), 240), "desc_b": _clip(nb.get("description"), 240),
            "source": m["source"], "confidence": m["confidence"], "reason": m["reason"]})
    for ka, v in pairs.items():
        if v.get("how") != "mapping":
            continue
        kb = v["b"]
        na, nb = a["nodes"].get(ka, {}), b["nodes"].get(kb, {})
        model_pairs.append({
            "a": ka, "b": kb, "kind": "same",
            "cls_a": _cls(ka), "cls_b": _cls(kb),
            "name_a": _clip(na.get("name"), 200), "name_b": _clip(nb.get("name"), 200),
            "desc_a": _clip(na.get("description"), 240), "desc_b": _clip(nb.get("description"), 240),
            "source": v.get("source", "model"), "confidence": v.get("confidence", ""), "reason": v.get("reason", "")})
    model_pairs.sort(key=lambda x: (x["a"], x["b"]))
    r["model_pairs"] = model_pairs

    ca = Counter(_cls(k) for k in a["nodes"])
    cb = Counter(_cls(k) for k in b["nodes"])
    st = defaultdict(Counter)
    for n in nodes:
        st[n["cls"]][n["status"] if n["status"] != "related" else ("related_a" if n["a"] else "related_b")] += 1
        if n.get("how"):
            st[n["cls"]]["by_" + n["how"]] += 1
    scope = {s["class"] for s in r["scope_changes"]}
    r["overview"] = [{"class": c, "count_a": ca.get(c, 0), "count_b": cb.get(c, 0), "delta": cb.get(c, 0) - ca.get(c, 0),
                      "paired": sum(st[c][k] for k in ("by_key", "by_mapping", "by_normalized")),
                      **{k: st[c].get(k, 0) for k in ("by_key", "by_mapping", "by_normalized", "changed",
                                                       "evidence_only", "unchanged", "only_a", "only_b",
                                                       "related_a", "related_b")},
                      "scope_changed": c in scope}
                     for c in sorted(ca.keys() | cb.keys())]
    tot = {k: sum(row[k] for row in r["overview"]) for k in r["overview"][0] if k not in ("class", "scope_changed")} \
        if r["overview"] else {}
    r["totals"] = tot
    r["hot_paths"] = {c: [{"path": p, "nodes": n} for p, n in cnt.most_common(10)] for c, cnt in sorted(hot.items())}
    r["quality"] = {"a": quality(a), "b": quality(b)}
    return r


def pending(r: dict) -> dict:
    """没配上的节点及其候选，交给模型判断。"""
    return r.get("matching", {"groups": [], "forward": [], "reverse": []})


# ---------- Markdown 摘要（给 agent 读，避免读整份 JSON） ----------

def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def md(r: dict) -> str:
    L = [f"# 产物差异摘要：{r['a']} → {r['b']}", ""]
    t = r["tables"]
    L.append(f"节点表：{t['node_table'][0]} → {t['node_table'][1]}；关系表：{t['rel_table'][0]} → {t['rel_table'][1]}")
    if r["blocked"]:
        return "\n".join(L + ["", "**无法比较**：" + "；".join(r["blocked"])]) + "\n"
    p = r["pairing"]
    L += ["", "## 配对", "", "、".join(f"{HOW_NAMES[k]} {v}" for k, v in p["by"].items()) +
          f"；对照文件中的关联 {p['related']} 条；规范化后有歧义 {len(p['ambiguous'])} 组；对照文件问题 {len(p['mapping_issues'])} 条。"]
    L += ["", "## 数量总览", "", "| 类 | 旧 | 新 | 增减 | 配上 | 内容有变化 | 只有证据变化 | 无变化 | 只在旧库 | 只在新库 | 关联 旧/新 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for o in r["overview"]:
        mark = "（口径变化）" if o["scope_changed"] else ""
        L.append(f"| {o['class']}{mark} | {o['count_a']} | {o['count_b']} | {o['delta']:+d} | {o['paired']} | {o['changed']} | "
                 f"{o['evidence_only']} | {o['unchanged']} | {o['only_a']} | {o['only_b']} | {o['related_a']}/{o['related_b']} |")
    t = r.get("totals") or {}
    if t:
        L.append(f"| **合计** | {t['count_a']} | {t['count_b']} | {t['delta']:+d} | {t['paired']} | {t['changed']} | "
                 f"{t['evidence_only']} | {t['unchanged']} | {t['only_a']} | {t['only_b']} | {t['related_a']}/{t['related_b']} |")
    if r["scope_changes"]:
        L += ["", "## 口径变化的类（说明）", ""]
        for s in r["scope_changes"]:
            L.append(f"- {s['class']}：旧 {s['count_a']}、新 {s['count_b']}，配上 {s['paired']}（{_pct(s['overlap'])}）；"
                     f"证据来源 {s['source_types_a']} → {s['source_types_b']}")
    mg = r["matching"]["groups"]
    if mg:
        L += ["", "## 待模型判断的节点（pending）", "", "| 组 | 旧库的类 | 新库的类 | 旧 | 新 | 旧有候选 | 新有候选 |", "|---|---|---|---|---|---|---|"]
        for g in mg:
            L.append(f"| {g['group']} | {'、'.join(g['classes_a'])} | {'、'.join(g['classes_b'])} | {g['a']} | {g['b']} | "
                     f"{g['a_with_candidates']} | {g['b_with_candidates']} |")
        L.append(f"\n合计：正向（新库节点）{sum(g['b'] for g in mg)} 条，反向（旧库节点）{sum(g['a'] for g in mg)} 条。")
    if r["renames"]:
        L += ["", "## 改名的路径", ""] + [f"- `{x['from']}` → `{x['to']}`（{x['pairs']} 对，一致率 {_pct(x['agreement'])}）"
                                       for x in r["renames"]]
    L += ["", "## 结构变化（每类最多 20 条）", ""]
    for c, s in r["structure"].items():
        rows = [x for x in s["rows"] if x["status"] != "kept"]
        if not rows:
            continue
        L.append(f"### {c}（旧 {s['count_a']}，新 {s['count_b']}）")
        for x in rows[:20]:
            L.append(f"- {x['status']}：`{x['path']}` {_pct(x['fill_a'])} → {_pct(x['fill_b'])}" +
                     (f" → `{x['to']}`" if x.get("to") else ""))
        if len(rows) > 20:
            L.append(f"- ……另有 {len(rows) - 20} 条")
        if s["dynamic"]:
            L.append("- 动态键区：" + "、".join(f"`{d['path']}`" for d in s["dynamic"][:5]))
    if r["hot_paths"]:
        L += ["", "## 变化最多的路径（每类前 5）", ""]
        for c, hp in r["hot_paths"].items():
            L.append(f"- {c}：" + "；".join(f"`{x['path']}` {x['nodes']}" for x in hp[:5]))
    q = r["quality"]
    L += ["", "## 数据质量", ""]
    for side, lab in (("a", "旧库"), ("b", "新库")):
        x = q[side]
        L.append(f"- {lab}：重复键 {len(x['duplicate_keys'])}，悬空关系 {x['dangling_relations']}，"
                 f"占位值 {len(x['placeholders'])} 处，空结构 {len(x['empty_structures'])} 类")
    return "\n".join(L) + "\n"


# ---------- HTML 报告 ----------

def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _summary_html(text: str | None) -> str:
    if not text:
        return ""
    out, in_list = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_e(s[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if s.startswith("#"):
            out.append(f"<h3>{_e(s.lstrip('#').strip())}</h3>")
        elif s:
            out.append(f"<p>{_e(s)}</p>")
    if in_list:
        out.append("</ul>")
    return '<section class="card"><h2>结论</h2>' + "".join(out) + "</section>"


CSS = """
:root{--bg:#faf8f4;--fg:#1f1d1a;--muted:#6b665e;--line:#e3ddd2;--card:#fff;--add:#e6f4ea;--add-fg:#1e6b34;
--del:#fbe9e7;--del-fg:#a3341f;--chg:#fff4dc;--accent:#b4572e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px}h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:0 0 12px}
h3{font-size:15px;margin:16px 0 8px}.sub{color:var(--muted)}.card{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:16px 20px;margin:16px 0}table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}th{color:var(--muted);font-weight:600;background:#f6f3ee}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}code{font:12px/1.4 ui-monospace,Menlo,monospace;word-break:break-all}
.pos{color:var(--add-fg)}.neg{color:var(--del-fg)}.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;
border:1px solid var(--line);background:#f6f3ee;margin-right:6px;white-space:nowrap}.tag.changed{background:var(--chg)}
.tag.only_a{background:var(--del);color:var(--del-fg)}.tag.only_b{background:var(--add);color:var(--add-fg)}
.tag.related{background:#ece6fb;color:#5a3ea8}.tag.warn{background:#fff0d6;color:#8a5a00}
details>summary{cursor:pointer}details.node{border:1px solid var(--line);border-radius:8px;margin:6px 0;background:#fff}
details.node>summary{padding:8px 12px;list-style:none}details.node>summary::-webkit-details-marker{display:none}
details.node[open]>summary{border-bottom:1px solid var(--line);background:#fcfbf8}.body{padding:10px 12px}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px}
select,input[type=search]{font:inherit;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:#fff}
input[type=search]{min-width:240px}.muted{color:var(--muted)}.diff-del{background:var(--del);color:var(--del-fg);text-decoration:line-through}td .val .diff-del,td .val .diff-add{text-decoration:none;border-radius:2px}
.diff-add{background:var(--add);color:var(--add-fg)}.val{white-space:pre-wrap;word-break:break-all;max-height:240px;overflow:auto;
font:12px/1.5 ui-monospace,Menlo,monospace}tr.quiet td{color:var(--muted)}button{font:inherit;padding:6px 14px;border:1px solid var(--line);
border-radius:6px;background:#fff;cursor:pointer}.links li{margin:4px 0}.bar{display:inline-block;height:8px;background:var(--accent);border-radius:4px;vertical-align:middle}
details.card>summary{list-style:none;display:flex;justify-content:space-between;align-items:center;gap:12px}
details.card>summary::-webkit-details-marker{display:none}
details.card>summary::marker{content:""}
details.card>summary h2{margin:0}
.foldhint{font-size:12px;color:var(--muted);white-space:nowrap}
.foldhint::after{content:"点击展开 ▾"}details[open]>summary .foldhint::after{content:"点击收起 ▴"}
.sectools{display:flex;justify-content:flex-end;gap:8px;margin:2px 0 8px}
.sectools button{padding:4px 12px;border:1px solid var(--line);border-radius:6px;background:#fff;cursor:pointer}
.pair{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:8px 0;background:#fff}
.pair .row{display:grid;grid-template-columns:1fr 110px 1fr;gap:10px;align-items:stretch}
.side{border:1px solid var(--line);border-radius:6px;padding:8px 10px;min-width:0}
.side.old{background:#fdf4ee}.side.new{background:#f1f8f3}
.side .lbl{font-size:11px;letter-spacing:.08em;color:var(--muted)}
.side .k{font:12px/1.4 ui-monospace,Menlo,monospace;word-break:break-all;margin-top:2px}
.side .nm{font-weight:600;margin-top:2px;font-size:13px}
.side .ds{color:var(--muted);font-size:12px;margin-top:3px;max-height:4.5em;overflow:hidden}
.mid{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:4px;text-align:center}
.pair .why{font-size:12px;color:var(--muted);margin-top:6px}
"""

JS = r"""
const D = JSON.parse(document.getElementById('data').textContent);
const S = {cls: '', status: 'diff', q: '', ev: false, shown: 100};
const NAMES = D.status_names, HOW = D.how_names;
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const val = v => v === null || v === undefined ? '' : (typeof v === 'string' ? v : JSON.stringify(v));
const MP = D.model_pairs || [];
const PS = {oldCls: '', newCls: '', kind: '', conf: '', q: '', shown: 20};
function pairCls(k) { return String(k || '').split(':')[0]; }
function pairMatch(p) {
  if (PS.oldCls && p.cls_a !== PS.oldCls) return false;
  if (PS.newCls && p.cls_b !== PS.newCls) return false;
  if (PS.kind && p.kind !== PS.kind) return false;
  if (PS.conf === 'two' && p.confidence.indexOf('两次一致') < 0) return false;
  if (PS.conf === 'one' && p.confidence.indexOf('不稳定') < 0) return false;
  if (PS.q) {
    const q = PS.q.toLowerCase();
    if (![p.a, p.b, p.name_a, p.name_b, p.reason].some(x => x && String(x).toLowerCase().includes(q))) return false;
  }
  return true;
}
function pairCard(p) {
  const kind = `<span class="tag ${p.kind}">${p.kind === 'same' ? 'same · 同一节点' : 'related · 对应关系'}</span>`;
  const conf = p.confidence ? `<span class="tag warn">${esc(p.confidence)}</span>` : '';
  const side = (which, key, name, desc) => `<div class="side ${which}"><div class="lbl">${which === 'old' ? '旧库' : '新库'}</div>` +
    `<div class="k">${esc(key)}</div><div class="nm">${esc(name || '')}</div><div class="ds">${esc(desc || '（无描述）')}</div></div>`;
  return `<div class="pair"><div class="row">` + side('old', p.a, p.name_a, p.desc_a) +
    `<div class="mid">${kind}${conf}<div>↔</div></div>` + side('new', p.b, p.name_b, p.desc_b) +
    `</div><div class="why">依据：${esc(p.reason || '（无）')}</div></div>`;
}
function renderPairs() {
  const list = MP.filter(pairMatch);
  document.getElementById('pairs').innerHTML = list.slice(0, PS.shown).map(pairCard).join('') || '<p class="muted">没有符合条件的对应关系。</p>';
  document.getElementById('pcount').textContent = `共 ${list.length} 条，显示 ${Math.min(PS.shown, list.length)} 条`;
  const two = MP.filter(p => (p.confidence || '').indexOf('两次一致') >= 0).length;
  document.getElementById('pairstat').textContent = `· 共 ${MP.length} 条（两次一致 ${two}，只有一侧 ${MP.length - two}）`;
}
function fillPairFilters() {
  const build = (side, label) => {
    const cs = [...new Set(MP.map(p => side === 'a' ? p.cls_a : p.cls_b))].filter(Boolean).sort();
    const cnt = c => MP.filter(p => (side === 'a' ? p.cls_a : p.cls_b) === c).length;
    return `<option value="">${label}</option>` + cs.map(c => `<option value="${esc(c)}">${esc(c)}（${cnt(c)}）</option>`).join('');
  };
  document.getElementById('pold').innerHTML = build('a', '全部旧库类型');
  document.getElementById('pnew').innerHTML = build('b', '全部新库类型');
}
function textDiff(a, b) {
  // 字符级对比：旧值里标出删掉的字，新值里标出新增的字
  if (a.length > 1500 || b.length > 1500) return null;
  const n = a.length, m = b.length, dp = Array.from({length: n + 1}, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const L = [], R = [];
  const put = (arr, k, ch) => { const t = arr[arr.length - 1]; if (t && t[0] === k) t[1] += ch; else arr.push([k, ch]); };
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { put(L, '', a[i]); put(R, '', b[j]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) put(L, 'del', a[i++]); else put(R, 'add', b[j++]);
  }
  while (i < n) put(L, 'del', a[i++]); while (j < m) put(R, 'add', b[j++]);
  const html = arr => arr.map(([k, t]) => k ? `<span class="diff-${k}">${esc(t)}</span>` : esc(t)).join('');
  return [html(L), html(R)];
}
function entryRow(e) {
  const p = `<code>${esc(e.path)}</code>`;
  if (e.op === 'renamed') {
    const note = e.quiet ? '改名，值不变' : '改名，值也变了';
    return `<tr class="${e.quiet ? 'quiet' : ''}"><td>${p} → <code>${esc(e.to)}</code><br><span class="muted">${note}</span></td>` +
      `<td><div class="val">${esc(val(e.before))}</div></td><td><div class="val">${esc(val(e.after))}</div></td></tr>`;
  }
  if (e.op === 'list') {
    return `<tr><td>${p}<br><span class="muted">列表增减</span></td><td><div class="val diff-del">${esc(e.removed.join('\n'))}</div></td>` +
      `<td><div class="val diff-add">${esc(e.added.join('\n'))}</div></td></tr>`;
  }
  if (e.op === 'added') return `<tr><td>${p}<br><span class="muted">新增</span></td><td></td><td><div class="val diff-add">${esc(val(e.after))}</div></td></tr>`;
  if (e.op === 'removed') return `<tr><td>${p}<br><span class="muted">删除</span></td><td><div class="val diff-del">${esc(val(e.before))}</div></td><td></td></tr>`;
  const a = val(e.before), b = val(e.after), hl = typeof e.before === 'string' && typeof e.after === 'string' ? textDiff(a, b) : null;
  if (hl) return `<tr><td>${p}<br><span class="muted">修改</span></td><td><div class="val">${hl[0]}</div></td><td><div class="val">${hl[1]}</div></td></tr>`;
  return `<tr><td>${p}<br><span class="muted">修改</span></td><td><div class="val">${esc(a)}</div></td><td><div class="val">${esc(b)}</div></td></tr>`;
}
const FATE = {removed: '新库没有这条连线', added: '新库新增的连线', changed: '连线内容有变化', endpoint_gone: '另一端节点没配上'};
function body(n) {
  let h = '';
  if (n.pair && n.pair.reason) h += `<p class="muted">配对依据：${esc(n.pair.source)}，${esc(n.pair.confidence)}。${esc(n.pair.reason)}</p>`;
  if (n.brief) h += '<table><tbody>' + Object.entries(n.brief).map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('') + '</tbody></table>';
  if (n.links && n.links.length) h += '<h3>关联（模型推断，未经确认）</h3><ul class="links">' + n.links.map(l =>
    `<li><code>${esc(l.key)}</code> <span class="tag warn">${esc(l.confidence)}</span> <span class="muted">${esc(l.source)}</span><br>${esc(l.reason)}</li>`).join('') + '</ul>';
  const es = n.entries.filter(e => S.ev || !e.evidence);
  if (es.length) {
    h += '<table><thead><tr><th style="width:32%">路径</th><th>旧库</th><th>新库</th></tr></thead><tbody>' + es.map(entryRow).join('') + '</tbody></table>';
    if (n.total > n.entries.length) h += `<p class="muted">另有 ${n.total - n.entries.length} 处差异未列出，见 JSON。</p>`;
  } else if (n.entries.length) h += '<p class="muted">只有证据变化，勾选“显示证据变化”查看。</p>';
  if (n.rels && n.rels.length) h += '<h3>连线</h3><table><tbody>' + n.rels.map(r =>
    `<tr><td>${r.dir === 'out' ? '→' : '←'} <code>${esc(r.other)}</code></td><td>${FATE[r.fate]}</td><td>${r.changes.map(c => `<code>${esc(c.path)}</code>`).join('，')}</td></tr>`).join('') + '</tbody></table>';
  else if (n.rel_count) h += `<p class="muted">另有 ${n.rel_count} 条连线变化未列出，见 diff.json。</p>`;
  return h || '<p class="muted">没有更多内容。</p>';
}
function match(n) {
  if (S.cls && n.cls !== S.cls) return false;
  if (S.status === 'diff' ? ['unchanged', 'evidence_only'].includes(n.status) : (S.status !== 'all' && n.status !== S.status)) return false;
  if (S.q) { const q = S.q.toLowerCase(); if (![n.a, n.b, n.name].some(x => x && String(x).toLowerCase().includes(q))) return false; }
  return true;
}
function head(n) {
  const keys = n.a && n.b ? (n.a === n.b ? `<code>${esc(n.a)}</code>` : `<code>${esc(n.a)}</code> → <code>${esc(n.b)}</code>`) : `<code>${esc(n.a || n.b)}</code>`;
  const cnt = n.status === 'changed' ? `${n.entries.filter(e => !e.quiet && !e.evidence).length}${n.total > n.entries.length ? '+' : ''} 处变化` : '';
  const how = n.how && n.how !== 'key' ? `<span class="tag">${HOW[n.how]}</span>` : '';
  const rel = n.rels && n.rels.length ? `<span class="muted">连线变化 ${n.rels.length}</span>` : '';
  return `<span class="tag ${n.status}">${NAMES[n.status]}</span>${how}${keys} <span class="muted">${esc(n.name || '')}</span> ${cnt} ${rel}`;
}
function render() {
  const list = D.nodes.filter(match), box = document.getElementById('nodes');
  box.innerHTML = list.slice(0, S.shown).map((n, i) => `<details class="node" data-i="${D.nodes.indexOf(n)}"><summary>${head(n)}</summary><div class="body"></div></details>`).join('');
  box.querySelectorAll('details.node').forEach(d => d.addEventListener('toggle', () => {
    if (d.open) d.querySelector('.body').innerHTML = body(D.nodes[+d.dataset.i]);
  }));
  document.getElementById('count').textContent = `共 ${list.length} 个，显示 ${Math.min(S.shown, list.length)} 个`;
  document.getElementById('more').style.display = list.length > S.shown ? '' : 'none';
}
const clsSel = document.getElementById('cls');
[...new Set(D.nodes.map(n => n.cls))].sort().forEach(c => clsSel.insertAdjacentHTML('beforeend', `<option>${esc(c)}</option>`));
clsSel.onchange = e => { S.cls = e.target.value; S.shown = 100; render(); };
document.getElementById('status').onchange = e => { S.status = e.target.value; S.shown = 100; render(); };
document.getElementById('q').oninput = e => { S.q = e.target.value.trim(); S.shown = 100; render(); };
document.getElementById('ev').onchange = e => { S.ev = e.target.checked; render(); };
document.getElementById('more').onclick = () => { S.shown += 200; render(); };
document.getElementById('foldall').onclick = () => { document.querySelectorAll('details.card').forEach(d => { d.open = false; }); };
document.getElementById('openall').onclick = () => { document.querySelectorAll('details.card').forEach(d => { d.open = true; }); };
document.getElementById('pkind').onchange = e => { PS.kind = e.target.value; PS.shown = 20; renderPairs(); };
document.getElementById('pconf').onchange = e => { PS.conf = e.target.value; PS.shown = 20; renderPairs(); };
document.getElementById('pold').onchange = e => { PS.oldCls = e.target.value; PS.shown = 20; renderPairs(); };
document.getElementById('pnew').onchange = e => { PS.newCls = e.target.value; PS.shown = 20; renderPairs(); };
document.getElementById('pq').oninput = e => { PS.q = e.target.value.trim(); PS.shown = 20; renderPairs(); };
document.getElementById('pmore').onclick = () => { PS.shown += 40; renderPairs(); };
document.querySelectorAll('[data-goto]').forEach(a => a.addEventListener('click', ev => {
  ev.preventDefault(); S.cls = a.dataset.goto; S.status = a.dataset.status || 'diff'; clsSel.value = S.cls;
  document.getElementById('status').value = S.status; S.shown = 100; render();
  document.getElementById('detail').scrollIntoView({behavior: 'smooth'});
}));
fillPairFilters();
render();
renderPairs();
"""


def _fold_sections(html: str) -> str:
    """把每个顶层 card 变成可折叠的 details，标题保留，默认展开。"""
    def repl(m):
        attrs = m.group(1).strip()
        body = m.group(2)
        h = re.match(r"\s*<h2[^>]*>(.*?)</h2>", body, re.S)
        title = h.group(1) if h else "详情"
        rest = body[h.end():] if h else body
        return ('<details class="card"%s open><summary><h2>%s</h2><span class="foldhint"></span></summary>'
                '<div>%s</div></details>' % ((" " + attrs) if attrs else "", title, rest))
    return re.sub(r'<section class="card"([^>]*)>([\s\S]*?)</section>', repl, html)


def _num(x, cls_name="", goto=None, status=None) -> str:
    if not x:
        return f'<td class="n muted">{x}</td>'
    inner = f'<a href="#detail" data-goto="{_e(goto)}" data-status="{status}">{x}</a>' if goto else str(x)
    return f'<td class="n {cls_name}">{inner}</td>'


def to_html(r: dict, summary: str | None = None) -> str:
    title = f"产物差异：{Path(r['a']).name} → {Path(r['b']).name}"
    H = [f'<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>{_e(title)}</title><style>{CSS}</style></head><body><main>',
         f'<h1>{_e(title)}</h1><div class="sub">旧库 <code>{_e(r["a"])}</code> → 新库 <code>{_e(r["b"])}</code></div>',
         '<div class="sectools"><button id="foldall" type="button">全部折叠</button><button id="openall" type="button">全部展开</button></div>',
         '<section class="card"><h2>先读这里</h2><ul>' + "".join(f"<li>{_e(x)}</li>" for x in BOUNDARY) + "</ul></section>"]
    if r["blocked"]:
        H.append('<section class="card"><h2>无法比较</h2><p>' + _e("；".join(r["blocked"])) + "</p></section></main></body></html>")
        return _fold_sections("".join(H))
    H.append(_summary_html(summary))

    # 数量总览
    tot = r["totals"]
    H.append('<section class="card"><h2>数量总览</h2><p class="muted">点数字可跳到对应节点。“配上”指两边确认是同一个节点；'
             '“关联”指两边不是同一个节点、但互相对应（例如换了口径），由模型推断。</p><table><thead><tr><th>类</th><th class="n">旧库</th>'
             '<th class="n">新库</th><th class="n">增减</th><th class="n">配上</th><th class="n">内容有变化</th>'
             '<th class="n">只有证据变化</th><th class="n">无变化</th><th class="n">只在旧库</th><th class="n">只在新库</th>'
             '<th class="n">关联 旧/新</th></tr></thead><tbody>')
    for o in r["overview"]:
        c = o["class"]
        flag = ' <span class="tag warn">口径变化</span>' if o["scope_changed"] else ""
        d = o["delta"]
        H.append(f"<tr><td><b>{_e(c)}</b>{flag}</td><td class='n'>{o['count_a']}</td><td class='n'>{o['count_b']}</td>"
                 f"<td class='n {'pos' if d > 0 else 'neg' if d < 0 else 'muted'}'>{d:+d}</td><td class='n'>{o['paired']}</td>"
                 + _num(o["changed"], "", c, "changed") + _num(o["evidence_only"], "", c, "evidence_only")
                 + _num(o["unchanged"], "muted", c, "unchanged") + _num(o["only_a"], "neg", c, "only_a")
                 + _num(o["only_b"], "pos", c, "only_b")
                 + f"<td class='n'>{o['related_a']}/{o['related_b']}</td></tr>")
    if tot:
        H.append(f"<tr><th>合计</th><th class='n'>{tot['count_a']}</th><th class='n'>{tot['count_b']}</th>"
                 f"<th class='n'>{tot['delta']:+d}</th><th class='n'>{tot['paired']}</th><th class='n'>{tot['changed']}</th>"
                 f"<th class='n'>{tot['evidence_only']}</th><th class='n'>{tot['unchanged']}</th><th class='n'>{tot['only_a']}</th>"
                 f"<th class='n'>{tot['only_b']}</th><th class='n'>{tot['related_a']}/{tot['related_b']}</th></tr>")
    p = r["pairing"]
    H.append("</tbody></table><p class='muted'>配对方式：" + "，".join(f"{HOW_NAMES[k]} {v}" for k, v in p["by"].items())
             + (f"；code 规范化后一对多、无法确定的 {len(p['ambiguous'])} 组" if p["ambiguous"] else "")
             + (f"；对照文件中有 {len(p['mapping_issues'])} 条没用上（见 JSON）" if p["mapping_issues"] else "") + "。</p></section>")

    # 口径变化
    if r["scope_changes"]:
        H.append('<section class="card"><h2>口径变化的类</h2><p class="muted">这些类两边的 code 几乎对不上，'
                 '很可能是换了一种东西来挖，不是同一批节点改了内容。</p><table><thead><tr>'
                 '<th>类</th><th class="n">旧库</th><th class="n">新库</th><th class="n">配上</th><th>证据来源 旧 → 新</th>'
                 '<th class="n">关联</th></tr></thead><tbody>')
        for s in r["scope_changes"]:
            H.append(f"<tr><td><b>{_e(s['class'])}</b></td><td class='n'>{s['count_a']}</td><td class='n'>{s['count_b']}</td>"
                     f"<td class='n'>{s['paired']}</td><td>{_e(s['source_types_a'])} → {_e(s['source_types_b'])}</td>"
                     f"<td class='n'>{s['related_links']}</td></tr>")
        H.append("</tbody></table></section>")

    # 模型判断的对应
    H.append('<section class="card" id="pairs-sec"><h2>模型判断的对应 <span id="pairstat" class="muted"></span></h2>'
             '<p class="muted">两边 code 对不上、由模型判断出来的对应。左栏旧库对象，右栏新库对象；'
             'same = 同一个东西换了写法，related = 不是同一个但互相对应。模型推断，未经确认。'
             '不同 class_code 的节点类型不同、不可比，不做对照。</p>'
             '<div class="controls">'
             '<select id="pkind"><option value="">全部类型</option><option value="same">same（同一节点）</option>'
             '<option value="related">related（对应关系）</option></select>'
             '<select id="pconf"><option value="">全部置信度</option><option value="two">两次一致</option>'
             '<option value="one">只有一侧判断</option></select>'
             '<select id="pold"><option value="">全部旧库类型</option></select>'
             '<select id="pnew"><option value="">全部新库类型</option></select>'
             '<input id="pq" type="search" placeholder="搜索 code、名称或依据">'
             '<span id="pcount" class="muted"></span></div><div id="pairs"></div>'
             '<p><button id="pmore">再显示 20 条</button></p></section>')

    # 结构
    H.append('<section class="card"><h2>结构变化</h2><p class="muted">按类列出各个字段路径在两个库里的填充率（有值的节点占比）。'
             '数组下标记为 <code>[]</code>；键名本身是数据的位置（如接口路径、模型名）记为 <code>&lt;*&gt;</code>。'
             '只列有变化的路径。</p>')
    if r["renames"]:
        H.append("<h3>改名的路径</h3><table><thead><tr><th>旧路径</th><th>新路径</th><th>依据</th></tr></thead><tbody>"
                 + "".join(f"<tr><td><code>{_e(x['from'])}</code></td><td><code>{_e(x['to'])}</code></td>"
                           f"<td>{x['pairs']} 个已配对节点中取值一致 {_pct(x['agreement'])}</td></tr>" for x in r["renames"])
                 + "</tbody></table>")
    label = {"only_a": "新库没有", "only_b": "新增", "renamed": "改名", "kept": "填充率变化"}
    for c, s in r["structure"].items():
        rows = [x for x in s["rows"] if x["status"] != "kept" or
                (x["fill_a"] is not None and x["fill_b"] is not None and abs(x["fill_a"] - x["fill_b"]) >= 0.05)]
        if not rows and not s["dynamic"]:
            continue
        counts = Counter(x["status"] for x in rows)
        brief = "，".join(f"{label[k]} {v}" for k, v in counts.items())
        H.append(f"<details><summary><b>{_e(c)}</b> <span class='muted'>旧 {s['count_a']} · 新 {s['count_b']} · {brief}</span></summary>"
                 "<table><thead><tr><th>路径</th><th class='n'>旧库填充率</th><th class='n'>新库填充率</th><th>状态</th></tr></thead><tbody>")
        order = {"only_a": 0, "renamed": 1, "kept": 2, "only_b": 3}
        for x in sorted(rows, key=lambda x: (order[x["status"]], x["path"])):
            st = label[x["status"]] + (f" → <code>{_e(x['to'])}</code>" if x.get("to") else "")
            if x["status"] == "only_a" and not x["fill_a"]:
                st += " <span class='muted'>（旧库也全空）</span>"
            H.append(f"<tr><td><code>{_e(x['path'])}</code></td><td class='n'>{_pct(x['fill_a'])}</td>"
                     f"<td class='n'>{_pct(x['fill_b'])}</td><td>{st}</td></tr>")
        H.append("</tbody></table>")
        if s["dynamic"]:
            H.append("<p class='muted'>动态键区：" + "，".join(f"<code>{_e(d['path'])}</code>（{d['keys']} 种键）" for d in s["dynamic"]) + "</p>")
        hp = r["hot_paths"].get(c)
        if hp:
            H.append("<p class='muted'>变化最多的路径：" + "，".join(f"<code>{_e(x['path'])}</code> {x['nodes']} 个节点" for x in hp[:5]) + "</p>")
        H.append("</details>")
    H.append("</section>")

    # 节点明细
    opts = "".join(f'<option value="{k}">{v}</option>' for k, v in
                   [("diff", "有差异的（默认）")] + list(STATUS_NAMES.items()) + [("all", "全部")])
    H.append('<section class="card" id="detail"><h2>节点明细</h2><div class="controls">'
             '<select id="cls"><option value="">全部节点类型</option></select>'
             f'<select id="status">{opts}</select><input id="q" type="search" placeholder="搜索 code 或名称">'
             '<label><input id="ev" type="checkbox"> 显示证据变化</label><span id="count" class="muted"></span></div>'
             '<div id="nodes"></div><p><button id="more">再显示 200 个</button></p></section>')

    # 关系
    rel = r["relations"]["rows"]
    if rel:
        H.append('<section class="card"><h2>关系</h2><p class="muted">两个库的节点 id 不同，关系先按两端节点的配对换算再比较。</p>'
                 '<table><thead><tr><th>类 → 类</th><th class="n">旧库</th><th class="n">新库</th><th class="n">仍在</th>'
                 '<th class="n">内容有变化</th><th class="n">新库没有</th><th class="n">端点没配上</th><th class="n">新增</th></tr></thead><tbody>')
        for x in rel:
            H.append(f"<tr><td>{_e(x['pattern'])}</td>" + "".join(
                f"<td class='n'>{x[k]}</td>" for k in ("count_a", "count_b", "kept", "changed", "removed", "endpoint_gone", "added")) + "</tr>")
        H.append("</tbody></table>")
        rs = r.get("relation_structure")
        if rs:
            rows = [x for x in rs["rows"] if x["status"] != "kept" or
                    (x["fill_a"] is not None and x["fill_b"] is not None and abs(x["fill_a"] - x["fill_b"]) >= 0.05)]
            if rows:
                H.append("<h3>关系字段</h3><table><thead><tr><th>路径</th><th class='n'>旧库填充率</th><th class='n'>新库填充率</th></tr></thead><tbody>"
                         + "".join(f"<tr><td><code>{_e(x['path'])}</code></td><td class='n'>{_pct(x['fill_a'])}</td>"
                                   f"<td class='n'>{_pct(x['fill_b'])}</td></tr>" for x in rows) + "</tbody></table>")
        H.append("</section>")

    # 质量
    q = r["quality"]
    H.append('<section class="card"><h2>数据质量</h2><p class="muted">这些是单个库自身的问题，不是版本差异。</p>'
             "<table><thead><tr><th></th><th>旧库</th><th>新库</th></tr></thead><tbody>")
    for k, lab in (("duplicate_keys", "重复业务键"), ("dangling_relations", "悬空关系"), ("duplicate_relations", "重复关系"),
                   ("empty_keys", "缺 class_code 或 code 的行")):
        va, vb = q["a"][k], q["b"][k]
        H.append(f"<tr><td>{lab}</td><td>{len(va) if isinstance(va, list) else va}</td><td>{len(vb) if isinstance(vb, list) else vb}</td></tr>")
    H.append("</tbody></table>")
    for side, lab in (("a", "旧库"), ("b", "新库")):
        for x in q[side]["placeholders"]:
            H.append(f"<p><span class='tag warn'>{lab}</span><b>{_e(x['class'])}</b> 的 <code>{_e(x['field'])}</code> "
                     f"有 {x['count']} 个（{_pct(x['share'])}）是同一个值“{_e(x['value'])}”，可能是占位或归类标签，不宜当名称用。</p>")
        for x in q[side]["empty_structures"]:
            H.append(f"<p><span class='tag warn'>{lab}</span><b>{_e(x['class'])}</b> 有 {x['count']} 个（{_pct(x['share'])}）"
                     f"节点的 <code>metadata_content</code> 只有空结构，例如 <code>{_e(x['example'])}</code>。</p>")
    H.append("</section>")

    # 页面数据只嵌入每个节点前 6 条差异，控制单文件体积；完整明细在 diff.json。
    data_nodes = []
    for n in r["nodes"]:
        nn = {k: v for k, v in n.items() if k != "rels"}
        nn["entries"] = list(n.get("entries") or [])[:6]
        nn["rel_count"] = len(n.get("rels") or [])
        data_nodes.append(nn)
    data = {"nodes": data_nodes, "status_names": STATUS_NAMES, "how_names": HOW_NAMES,
            "model_pairs": r.get("model_pairs") or []}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = _fold_sections("".join(H))
    return page + f'</main><script id="data" type="application/json">{blob}</script><script>{JS}</script></body></html>'