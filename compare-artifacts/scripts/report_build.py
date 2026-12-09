"""把 artifact-diff 的 diff.json + 两个库原始行，构建成最终报告的数据载荷。

由 standard_report.py 调用，环境变量：
  MM_BASE     输出目录
  MM_DIFF     diff.json 路径（默认 <MM_BASE>/diff.json）
  MM_OLD_DB   旧库路径
  MM_NEW_DB   新库路径
输出：<MM_BASE>/_diff_view_data.json
"""
import json, sqlite3, os, sys, collections

BASE = os.environ["MM_BASE"]
OLD_DB = os.environ["MM_OLD_DB"]
NEW_DB = os.environ["MM_NEW_DB"]
# 不参与比较的列：业务键本身、库内 id、审计字段
SKIP_COLUMNS = {"class_code", "code", "metagraph_id", "created_by", "creation_date",
                "last_updated_by", "last_update_date", "delete_flag"}

# 数组元素的标识：优先用这几个；都不合适时，用两边每个元素都有且取值各不相同的其他字段
ID_KEYS = ["code", "id", "key", "name"]
MAX_ROWS = 28
MAX_VAL = 200

d = json.load(open(os.environ.get("MM_DIFF") or os.path.join(BASE, "diff.json"), encoding="utf-8"))


def qi(name):
    return '"' + name.replace('"', '""') + '"'


def load(db, table):
    """读节点表的全部内容列。表名取自 diff.json 里认出的节点表，列按库的实际结构。"""
    con = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(db), uri=True)
    names = [r[1] for r in con.execute("PRAGMA table_info(%s)" % qi(table))]
    cols = [c for c in names if c not in SKIP_COLUMNS]
    live = " WHERE delete_flag = 'N'" if "delete_flag" in names else ""
    rows = con.execute("SELECT class_code, code%s FROM %s%s" % (
        "".join(", " + qi(c) for c in cols), qi(table), live)).fetchall()
    con.close()
    out = {}
    for r in rows:
        out["%s:%s" % (r[0], r[1])] = dict(zip(cols, r[2:]))
    return out, cols


_tables = (d.get("tables") or {}).get("node_table") or [None, None]
if not _tables[0] or not _tables[1]:
    sys.exit("diff.json 里没有认出的节点表，先用 artifact-diff 成功跑一次")
A, COLS_A = load(OLD_DB, _tables[0])
B, COLS_B = load(NEW_DB, _tables[1])
COLUMNS = COLS_A + [c for c in COLS_B if c not in COLS_A]

OBJ = {}
for src in (A, B):
    for k, row in src.items():
        OBJ[k] = {"n": row.get("name") or "", "d": (row.get("description") or "")[:240], "c": row.get("category") or ""}


def as_json(v):
    if not isinstance(v, str):
        return None
    s = v.strip()
    if not s or s[0] not in "{[":
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def norm_path(p):
    import re
    p = re.sub(r"\[[^\]]*\]", "[]", p)
    return p


def short(v):
    if v is None:
        return ""
    if not isinstance(v, str):
        v = json.dumps(v, ensure_ascii=False)
    v = v.replace("\n", " ")
    return v if len(v) <= MAX_VAL else v[:MAX_VAL] + "…"


def join_list(items, k=8):
    head = " / ".join(short(x) for x in items[:k])
    return head + ((" … 共 %d 项" % len(items)) if len(items) > k else "")


def compare(pa, pb, path, rows, fmt, depth=0):
    if depth > 12 or len(rows) > 400:
        return
    if (pa is None or pa == "" or pa == [] or pa == {}) and (pb is None or pb == "" or pb == [] or pb == {}):
        return
    if isinstance(pa, (dict, list)) and isinstance(pb, (dict, list)):
        if type(pa) is type(pb):
            structured(pa, pb, path, rows, fmt, depth)
        else:
            rows.append({"p": path, "op": "changed", "b": short(pa), "a": short(pb), "n": 1})
        return
    ja, jb = as_json(pa), as_json(pb)
    if ja is not None or jb is not None:
        va = ja if ja is not None else pa
        vb = jb if jb is not None else pb
        if isinstance(va, (dict, list)) and isinstance(vb, (dict, list)) and type(va) is type(vb):
            if va == vb:
                if pa != pb:
                    fmt[0] += 1
                return
            structured(va, vb, path, rows, fmt, depth)
            return
        if ja is not None and (pb is None or pb == ""):
            structured(ja, type(ja)(), path, rows, fmt, depth)
            return
        if jb is not None and (pa is None or pa == ""):
            structured(type(jb)(), jb, path, rows, fmt, depth)
            return
    if isinstance(pa, str) and isinstance(pb, str):
        if pa == pb:
            return
        rows.append({"p": path, "op": "changed", "b": short(pa), "a": short(pb), "n": 1, "txt": True})
        return
    if pa == pb:
        return
    rows.append({"p": path, "op": "changed", "b": short(pa), "a": short(pb), "n": 1})


def structured(a, b, path, rows, fmt, depth):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            p = "%s.%s" % (path, k) if path else k
            if k not in a:
                rows.append({"p": p, "op": "added", "b": "", "a": short(b[k]), "n": 1})
            elif k not in b:
                rows.append({"p": p, "op": "removed", "b": short(a[k]), "a": "", "n": 1})
            else:
                compare(a[k], b[k], p, rows, fmt, depth + 1)
        return
    if isinstance(a, list) and isinstance(b, list):
        if all(not isinstance(x, (dict, list)) for x in a) and all(not isinstance(x, (dict, list)) for x in b):
            if a == b:
                return
            if not a and b:
                rows.append({"p": path, "op": "added", "b": "", "a": join_list(b), "n": 1})
            elif not b and a:
                rows.append({"p": path, "op": "removed", "b": join_list(a), "a": "", "n": 1})
            else:
                rows.append({"p": path, "op": "changed", "b": join_list(a), "a": join_list(b), "n": 1})
            return
        idk = None
        if a and b and all(isinstance(x, dict) for x in a) and all(isinstance(x, dict) for x in b):
            def usable(cand):
                va = [x.get(cand) for x in a]
                vb = [x.get(cand) for x in b]
                return all(isinstance(v, (str, int, float)) and v != "" for v in va + vb) \
                    and len(set(map(str, va))) == len(va) and len(set(map(str, vb))) == len(vb)
            common = set.intersection(*(set(x) for x in a + b))
            idk = next((c for c in ID_KEYS if c in common and usable(c)), None)
            if idk is None:  # 其余候选里，取两边取值重合最多的：标识的值在两边应当保留下来
                rest = [c for c in common if usable(c)]
                kept = lambda c: len({str(x[c]) for x in a} & {str(x[c]) for x in b})
                idk = min(rest, key=lambda c: (-kept(c), c)) if rest else None
        if idk:
            ma = {str(x[idk]): x for x in a}
            mb = {str(x[idk]): x for x in b}
            for k in sorted(set(ma) | set(mb)):
                p = "%s[%s=%s]" % (path, idk, k)
                if k not in ma:
                    rows.append({"p": p, "op": "added", "b": "", "a": short(mb[k]), "n": 1})
                elif k not in mb:
                    rows.append({"p": p, "op": "removed", "b": short(ma[k]), "a": "", "n": 1})
                else:
                    structured(ma[k], mb[k], p, rows, fmt, depth + 1)
            return
        if a == b:
            return
        n = min(len(a), len(b))
        for i in range(n):
            compare(a[i], b[i], "%s[#%d]" % (path, i), rows, fmt, depth + 1)
        for i in range(n, len(a)):
            rows.append({"p": "%s[#%d]" % (path, i), "op": "removed", "b": short(a[i]), "a": "", "n": 1})
        for i in range(n, len(b)):
            rows.append({"p": "%s[#%d]" % (path, i), "op": "added", "b": "", "a": short(b[i]), "n": 1})
        return
    if a == b:
        if isinstance(a, str) and isinstance(b, str) and a != b:
            fmt[0] += 1
        return
    rows.append({"p": path, "op": "changed", "b": short(a), "a": short(b), "n": 1})


def node_detail(key_a, key_b, status):
    ra, rb = A.get(key_a, {}), B.get(key_b, {})
    cols = ["source_evidence"] if status == "evidence_only" else COLUMNS
    rows, fmt = [], [0]
    for c in cols:
        if c not in ra and c not in rb:
            continue
        compare(ra.get(c), rb.get(c), c, rows, fmt)
    # 合并同路径同值
    agg = {}
    order = []
    for r in rows:
        k = (norm_path(r["p"]), r["op"], r["b"], r["a"])
        if k in agg:
            agg[k]["n"] += 1
        else:
            r["pn"] = k[0]
            agg[k] = r
            order.append(k)
    out = [agg[k] for k in order]
    more = max(0, len(out) - MAX_ROWS)
    return out[:MAX_ROWS], more, fmt[0]


nodes = []
for nd in d["nodes"]:
    st = nd["status"]
    if st not in ("changed", "evidence_only", "only_a", "only_b", "related"):
        continue
    rec = {"cls": nd["cls"], "a": nd.get("a"), "b": nd.get("b"), "st": st, "nm": nd.get("name") or ""}
    if st in ("related", "only_a", "only_b"):
        rec["self"] = OBJ.get(nd.get("a") or nd.get("b"))
    if st in ("changed", "evidence_only"):
        rows, more, fmt = node_detail(nd.get("a"), nd.get("b"), st)
        rec["r"] = rows
        rec["more"] = more
        rec["fmt"] = fmt
        rec["sub"] = len(rows) + more
        if not rows and fmt:
            rec["fmtOnly"] = 1
    if nd.get("pair"):
        rec["why"] = nd["pair"].get("reason") or ""
        rec["conf"] = nd["pair"].get("confidence") or ""
        rec["how"] = nd["pair"].get("source") or ""
    if st == "related":
        rec["side"] = "new" if nd.get("b") else "old"
        rec["links"] = [{"k": l.get("key"), "obj": OBJ.get(l.get("key")),
                         "conf": l.get("confidence"), "reason": l.get("reason")}
                        for l in (nd.get("links") or [])]
    nodes.append(rec)

# 每类聚合：字段变化排行
by_cls = collections.defaultdict(list)
for n in nodes:
    by_cls[n["cls"]].append(n)

summary = []
for o in d["overview"]:
    cls = o["class"]
    ns = by_cls.get(cls, [])
    subst = [n for n in ns if n.get("sub")]
    fmt_only = [n for n in ns if n.get("fmtOnly")]
    path_cnt = collections.Counter()
    samples = {}
    for n in subst:
        seen = set()
        for r in n.get("r", []):
            if r["pn"] in seen:
                continue
            seen.add(r["pn"])
            path_cnt[r["pn"]] += 1
            if r["pn"] not in samples and (r["b"] or r["a"]):
                samples[r["pn"]] = (r["b"], r["a"], r["op"])
    rows = []
    for p, c in path_cnt.most_common(15):
        b, a, op = samples.get(p, ("", "", "changed"))
        rows.append({"p": p, "n": c, "b": b, "a": a, "op": op})
    srows = [r for r in d["structure"].get(cls, {}).get("rows", [])
             if r["status"] in ("only_a", "only_b")]
    summary.append({
        "cls": cls, "old": o["count_a"], "new": o["count_b"], "delta": o["delta"],
        "paired": o["paired"], "sub": len(subst), "fmt": len(fmt_only),
        "changed": o["changed"], "evidence_only": o["evidence_only"],
        "by_key": o.get("by_key", 0), "by_mapping": o.get("by_mapping", 0),
        "by_normalized": o.get("by_normalized", 0),
        "only_a": o["only_a"], "only_b": o["only_b"],
        "rel_a": o["related_a"], "rel_b": o["related_b"],
        "top": rows,
        "struct": srows,
        "struct_counts": {"only_a": sum(1 for r in srows if r["status"] == "only_a"),
                          "only_b": sum(1 for r in srows if r["status"] == "only_b")},
    })

entries = d.get("model_pairs") or []
if not entries:
    diff_dir = os.path.dirname(os.path.abspath(os.environ.get("MM_DIFF") or os.path.join(BASE, "diff.json")))
    mp_path = os.path.join(diff_dir, "mapping.json")
    entries = json.load(open(mp_path, encoding="utf-8")) if os.path.exists(mp_path) else []
pairs = []
for e in entries:
    pairs.append({
        "a": e["a"], "b": e["b"], "kind": e.get("kind", "same"),
        "conf": e.get("confidence", ""), "reason": e.get("reason", ""),
        "oa": OBJ.get(e["a"]), "ob": OBJ.get(e["b"]),
    })

payload = {
    "nodes": nodes,
    "pairs": pairs,
    "summary": summary,
    "relations": d.get("relations", {}).get("rows", []),
    "relstruct": (d.get("relation_structure") or {}).get("rows", []),
    "quality": d.get("quality"),
    "scope": d.get("scope_changes", []),
    "totals": d.get("totals"),
    "names": {"changed": "内容变化", "model_same": "模型判断为同一节点", "evidence_only": "仅证据变化",
              "only_a": "仅旧库", "only_b": "仅新库", "related": "模型判断为不同节点但对应", "unchanged": "无变化"},
}
data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
open(os.path.join(BASE, "_diff_view_data.json"), "w", encoding="utf-8").write(data)
print("rows nodes", len(nodes), "payload MB", round(len(data.encode("utf-8")) / 1e6, 1))