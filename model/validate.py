#!/usr/bin/env python3
"""业务语义模型校验（白皮书 v4.1 第 5.8 节）与金标依据覆盖率。

不调用大模型，没有费用。用法：
    python3 model/validate.py            # 校验模型；有依据链文件时一并统计覆盖率
    python3 model/validate.py --capability-json FILE   # 另把能力已解锁、未解锁的题写入 FILE（评测按它选题）
退出码：有错误时为 1。
"""
import json
import pathlib
import re
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import expr as X  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODEL = ROOT / "model" / "contexts"
PRD = ROOT / "docs" / "requirements" / "product-requirements-v0.1.md"
QUESTIONS = ROOT / "docs" / "scenarios" / "first-scenario" / "questions.md"
GOLDEN = ROOT / "evals" / "golden" / "dev-v0.3.yaml"
EVIDENCE = ROOT / "evals" / "golden" / "evidence-dev-v0.3.yaml"
CASES = ROOT / "model" / "cases.yaml"
GLOSSARY = ROOT / "GLOSSARY.md"

PREFIX = r"(?:ctx|vs|cap|flow|act|role|obj|rel|fact|rule|pol|evt|term|scope|scn|plan|tool|ext)"
ID_RE = re.compile(rf"^{PREFIX}\.[a-z0-9_]+(?:\.[a-z0-9_]+)?(?:/.+)?$")
SECTIONS = {
    "contexts": "context", "value_streams": "value_stream", "flows": "flow", "capabilities": "capability",
    "activities": "activity", "events": "event", "roles": "role", "objects": "object", "facts": "fact",
    "relations": "relation", "rules": "rule", "policies": "policy", "scenes": "scene", "terms": "term",
}
EDGE_SECTIONS = {"maps"}  # 边没有 ID，不作为元素加载（白皮书 v4.1，5.4）
MAP_KINDS = ("intent_scene", "scene_default", "plan_tool")
RULE_USES = ("constraint", "calculation", "recognize", "enable")
SELECTIONS = ("default", "ai", "human")
edges = []
REQUIRED = {
    "context": ["name", "scope"],
    "value_stream": ["name", "outcome", "flows"],
    "capability": ["name", "description", "boundary"],
    "flow": ["name", "value_stream", "main_object", "activities"],
    "activity": ["name", "capability", "inputs", "outputs", "pre", "post", "role"],
    "role": ["name", "kind"],
    "object": ["name", "identity"],
    "relation": ["name", "from", "to", "kind", "cardinality"],
    "fact": ["name", "of", "values", "rule", "when_missing", "retained"],
    "rule": ["name", "use", "condition", "result"],  # 约束另要求 strength、applies_to（规则完整）
    "policy": ["name", "trigger", "then"],
    "event": ["name", "payload"],
    "term": ["name", "definition"],
    "scene": ["name", "plans"],
    "plan": ["name", "tradeoff", "selection"],
    "extension": ["name", "kind", "serves", "input", "output", "on_failure"],  # 扩展点（白皮书 7.2；Q-211）  # human 时 chosen_by、guidance 必填（角色覆盖）
}

errors, warnings = [], []


def err(check, msg):
    errors.append((check, msg))


KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def split_values(vals):
    """取值写成 [{key, name}] 时，拆成名称列表和 名称→编号（ADR 0002）。照旧写成名称列表的，编号为空。"""
    names, keys = [], {}
    for v in vals or []:
        if isinstance(v, dict):
            names.append(v.get("name"))
            keys[v.get("name")] = v.get("key")
        else:
            names.append(v)
    return names, keys


def normalize(e):
    """读入后把带编号的取值还原成名称列表，编号放在 _keys，业务代码照旧按名称读取。"""
    for a in e.get("attributes") or []:
        if a.get("values"):
            a["values"], a["_keys"] = split_values(a["values"])
    st = e.get("states")
    if st and st.get("values"):
        st["values"], st["_keys"] = split_values(st["values"])
    if (e.get("_type") == "fact" or str(e.get("id", "")).startswith("fact.")) and e.get("values"):
        e["values"], e["_keys"] = split_values(e["values"])


def load():
    els = {}
    for f in sorted(MODEL.rglob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        for sec, items in data.items():
            if sec in EDGE_SECTIONS:
                for x in items or []:
                    edges.append(dict(x, _file=f.name))
                continue
            typ = SECTIONS.get(sec)
            if typ is None:
                err("结构", f"{f.name}: 未知的分节 {sec}")
                continue
            for e in items or []:
                e["_type"], e["_file"] = typ, f.name
                if e["id"] in els:
                    err("结构", f"重复的 ID {e['id']}")
                els[e["id"]] = e
                normalize(e)
                for p in e.get("plans", []) if typ == "scene" else []:
                    p["_type"], p["_file"], p["scene"] = "plan", f.name, e["id"]
                    els[p["id"]] = p
                for x in e.get("extension_points", []) if typ == "object" else []:
                    x["_type"], x["_file"], x["of"] = "extension", f.name, e["id"]
                    if x["id"] in els:
                        err("结构", f"重复的 ID {x['id']}")
                    els[x["id"]] = x
    return els


def iter_ids(v):
    if isinstance(v, str):
        for tok in re.split(r"[\s,，;；]+", v):
            if ID_RE.match(tok):
                yield tok
    elif isinstance(v, list):
        for x in v:
            yield from iter_ids(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            if not k.startswith("_") and k not in ("refs", "id", "maps_to"):  # maps_to 由 check_terms 检查（名称可含空格）
                yield from iter_ids(x)


def member_names(o):
    names = {a["name"] for a in o.get("attributes", [])}
    if o.get("states"):
        names.add("状态")
    return names


def identity_parts(o):
    """标识的组成部分。标识可以是一个列表，也可以是几种备选列表（不同类型的实例各用一种，Q-146）。"""
    ids = o.get("identity") or []
    if ids and all(isinstance(x, list) for x in ids):
        return [p for alt in ids for p in alt]
    return list(ids)


def check_exprs(els):
    """受限表达式（白皮书 5.6、5.8；Q-107）：概念引用可解析；正反例题全部通过；列出仍只有文字的条件和口径。"""
    objs = {e["name"]: e for e in els.values() if e["_type"] == "object"}
    vocab = {}
    for name, o in objs.items():
        v = member_names(o) | set(identity_parts(o))
        vocab[name] = v
    for f in (e for e in els.values() if e["_type"] == "fact"):
        if f["of"] in els and els[f["of"]]["_type"] == "object":
            vocab[els[f["of"]]["name"]].add(f["name"])
    for r in (e for e in els.values() if e["_type"] == "relation"):
        a, b = els.get(r["from"], {}).get("name"), els.get(r["to"], {}).get("name")
        if a in vocab and b in vocab:
            vocab[a].add(b)
            vocab[b].add(a)
    facts_by_ref = {}
    for f in (e for e in els.values() if e["_type"] == "fact"):
        owner = els.get(f["of"], {})
        if owner.get("_type") == "object":
            facts_by_ref[f"{owner['name']}.{f['name']}"] = f

    def resolve(ref, params):
        head, _, tail = ref.partition(".")
        if head == "参数":
            return tail in (params or {})
        return head in vocab and tail in vocab[head]

    fields = [("rule", "check", "condition"), ("fact", "expr", "rule"), ("activity", "pre_check", "pre")]
    text_only = []
    for e in els.values():
        for typ, f, txt in fields:
            if e["_type"] != typ:
                continue
            if f not in e:
                if typ == "activity" and str(e.get("pre", "")).strip() in ("—", "", "None"):
                    continue
                if typ == "rule" and e.get("result") == "allow":
                    continue  # 放行规则不进控制层，由拦截规则和前置条件的正例题覆盖（Q-107）
                if typ == "rule" and e.get("enforced_by"):
                    act = els.get(e["enforced_by"])
                    if act is None or act["_type"] != "activity" or "pre_check" not in act:
                        err("受限表达式", f"{e['id']}.enforced_by 应指向有 pre_check 的活动，实为 {e['enforced_by']}")
                    continue  # 由活动的前置条件执行：规则违反即前置条件不满足（Q-243）
                text_only.append(e["id"])
                continue
            try:
                for ref, _ in X.refs(e[f]):
                    if not resolve(ref, e.get("params")):
                        err("受限表达式", f"{e['id']}.{f} 引用了模型中没有的概念 {ref}")
            except X.ExprError as ex:
                err("受限表达式", f"{e['id']}.{f}：{ex}")
    # 约束按写入后的数据求值：作用于有状态转换的活动、又读到该活动转换的状态（直接或经业务事实）的，
    # 写入后要么恒违反、要么永不触发，应改用 enforced_by 指向活动的前置条件（Q-244）
    def reads(expr, seen):
        out = set()
        for ref, _ in X.refs(expr):
            out.add(ref)
            f = facts_by_ref.get(ref)
            if f is not None and f.get("expr") is not None and ref not in seen:
                seen.add(ref)
                out |= reads(f["expr"], seen)
        return out
    for e in els.values():
        if e["_type"] != "rule" or e.get("use") != "constraint" or "check" not in e:
            continue
        moved = [f"{o['name']}.状态" for o in els.values() if o["_type"] == "object"
                 for t in (o.get("states") or {}).get("transitions", []) if t["by"] in ([a] if isinstance(a := e.get("applies_to"), str) else a or [])]
        try:
            hit = sorted(set(moved) & reads(e["check"], set()))
        except X.ExprError:
            continue
        if hit:
            err("受限表达式", f"{e['id']} 作用于 {e['applies_to']}，又读到它转换的 {hit[0]}：约束按写入后的数据求值，"
                f"会恒违反或永不触发；条件与前置条件相同的改用 enforced_by（Q-244）")
    # 状态转换与策略的条件（Q-231）：有文字条件必有 when_check；策略的 when_check 可为 null（只描述发生了什么变化）
    conds = [(f"{e['id']} {t.get('from')}→{t.get('to')}", t, False)
             for e in els.values() for t in (e.get("states") or {}).get("transitions", []) if t.get("when")]
    conds += [(e["id"], e, True) for e in els.values() if e["_type"] == "policy" and e.get("when")]
    for name, c, nullable in conds:
        if "when_check" not in c or (c["when_check"] is None and not nullable):
            err("受限表达式", f"{name} 有条件 {c['when']}，没有 when_check")
            continue
        if c["when_check"] is None:
            continue
        try:
            for ref, _ in X.refs(c["when_check"]):
                if not resolve(ref, c.get("params")):
                    err("受限表达式", f"{name}.when_check 引用了模型中没有的概念 {ref}")
        except X.ExprError as ex:
            err("受限表达式", f"{name}.when_check：{ex}")
    implemented = {x.get("implements") for x in els.values() if x["_type"] == "extension"}
    by_ext = sorted(set(text_only) & implemented)
    text_only = [t for t in text_only if t not in implemented]
    if by_ext:
        warnings.append(f"由扩展点实现、没有受限表达式的规则或口径（{len(by_ext)}）：" + "，".join(by_ext))
    if text_only:
        warnings.append(f"只有文字、没有受限表达式的条件或口径（{len(text_only)}）：" + "，".join(sorted(text_only)))

    if not CASES.exists():
        warnings.append("正反例题文件不存在，未运行")
        return set()
    cases = yaml.safe_load(CASES.read_text(encoding="utf-8"))["cases"]
    passed, covered = 0, set()
    for c in cases:
        t = els.get(c["target"])
        if t is None:
            err("正反例题", f"{c['id']} 的对象 {c['target']} 不存在")
            continue
        sit = X.Situation(c.get("given") or {}, facts_by_ref)
        try:
            if t["_type"] == "rule" and "check" not in t and t.get("enforced_by"):
                got = t["result"] if not X.holds(els[t["enforced_by"]]["pre_check"], sit) else "不触发"
            elif t["_type"] == "rule" and "among" in t.get("check", {}):
                got = X.order_of(t["check"], c["items"], sit)
            elif t["_type"] == "rule" and t.get("use") == "recognize":
                got = "命中" if X.holds(t["check"], sit) else "不命中"
            elif t["_type"] == "rule":
                got = t["result"] if X.holds(t["check"], sit) else "不触发"
            elif t["_type"] == "fact":
                got = X.value_of(t["expr"], sit)
            elif t["_type"] == "activity" and "transition_from" in c:
                # 状态转换（Q-231）：按（当前状态, 活动）取第一个条件成立的转换，都不成立为“状态不变”
                cands = [x for e in els.values() for x in (e.get("states") or {}).get("transitions", [])
                         if x["by"] == t["id"] and x["from"] == c["transition_from"]]
                got = next((x["to"] for x in cands if x.get("when_check") is None or X.holds(x["when_check"], sit)), "状态不变")
            elif t["_type"] == "activity":
                got = "满足" if X.holds(t["pre_check"], sit) else "不满足"
            elif t["_type"] == "policy":
                got = "登记" if t.get("when_check") is None or X.holds(t["when_check"], sit) else "不登记"
            else:
                err("正反例题", f"{c['id']} 的对象类型 {t['_type']} 不支持")
                continue
        except (KeyError, X.ExprError) as ex:
            err("正反例题", f"{c['id']}：{t['id']} 无法求值（{ex}）")
            continue
        if got == c["expect"]:
            passed += 1
            covered.add(t["id"])
        else:
            err("正反例题", f"{c['id']}（{c.get('source', '')}）：期望 {c['expect']}，算出 {got}")
    with_expr = [e["id"] for e in els.values() for typ, f, _ in fields if e["_type"] == typ and f in e]
    print(f"受限表达式：{len(with_expr)} 个；正反例题 {passed}/{len(cases)} 通过")
    pending = [c["id"] for c in cases if c.get("source") == "待确认"]
    if pending:
        print(f"  其中待业务方确认答案的例题 {len(pending)} 道")
    missing = sorted(set(with_expr) - covered)
    if missing:
        warnings.append(f"没有正反例题的表达式（{len(missing)}）：" + "，".join(missing))
    failed = {c["target"] for c in cases} - covered
    unconfirmed = {c["target"] for c in cases if c.get("source") == "待确认"}
    if unconfirmed:
        print(f"  有待确认例题、暂不算已确认的表达式 {len(unconfirmed)} 个")
    return covered - failed - unconfirmed


EXT_KINDS = ("计算钩子", "外部适配", "大模型调用")


def check_extensions(els):
    """扩展点（白皮书 7.2、7.4；Q-211）：类型、服务的活动、实现的规则、签名可解析；
    有 implements 的扩展点必须说明它实现的规则，没有的必须有 meaning。"""
    objs = {e["name"]: e for e in els.values() if e["_type"] == "object"}
    types = {a["type"] for o in objs.values() for a in o.get("attributes", [])}
    for e in (x for x in els.values() if x["_type"] == "extension"):
        if e.get("kind") not in EXT_KINDS:
            err("扩展点", f"{e['id']} 的类型 {e.get('kind')} 不合法")
        for a in e.get("serves") or []:
            if els.get(a, {}).get("_type") != "activity":
                err("扩展点", f"{e['id']} 服务的 {a} 不是业务活动")
        imp = e.get("implements")
        if imp and els.get(imp, {}).get("_type") not in ("rule", "fact"):
            err("扩展点", f"{e['id']} 实现的 {imp} 不是规则或业务事实")
        if not imp and not e.get("meaning"):
            err("扩展点", f"{e['id']} 没有 implements 时必须写 meaning")
        def check_sig(where, v):
            """类型写法：属性类型、对象、对象的成员、{枚举: [取值]}；[类型] 为多个；{字段: 类型} 为结构（Q-238）。"""
            t = v[0] if isinstance(v, list) and len(v) == 1 else v
            if isinstance(t, dict) and set(t) == {"枚举"}:
                if not (isinstance(t["枚举"], list) and t["枚举"] and all(isinstance(x, str) for x in t["枚举"])):
                    err("扩展点", f"{where} 的枚举取值写法不合法")
                return
            if isinstance(t, dict):
                for fk, fv in t.items():
                    check_sig(f"{where}.{fk}", fv)
                return
            if not isinstance(t, str):
                err("扩展点", f"{where} 的类型写法不合法")
                return
            head, _, tail = t.partition(".")
            ok = t in types or (not tail and head in objs) or (
                tail and head in objs and tail in member_names(objs[head]) | set(identity_parts(objs[head])))
            if not ok:
                err("扩展点", f"{where} 的类型 {t} 不是属性类型、对象或对象的成员")

        for side in ("input", "output"):
            for k, v in (e.get(side) or {}).items():
                check_sig(f"{e['id']}.{side}.{k}", v)


ARCH = ROOT / "docs" / "design" / "architecture.md"


def check_extensions_in_design(els):
    """架构设计第 10 节各业务活动的“扩展点”列，与 BA-L1 中 serves 列出该活动的扩展点一致（Q-211）。"""
    if not ARCH.exists():
        return
    by_act = {}
    for x in (e for e in els.values() if e["_type"] == "extension"):
        for a in x.get("serves") or []:
            by_act.setdefault(a, set()).add(x["name"])
    for line in ARCH.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\| `(act\.[a-z0-9_.]+)` [^|]*\|[^|]*\|[^|]*\|([^|]*)\|$", line)
        if not m:
            continue
        cell = m.group(2).strip()
        got = set() if cell in ("—", "") else {t.strip() for t in re.split(r"[；;]", cell)}
        want = by_act.get(m.group(1), set())
        if got != want:
            err("扩展点", f"架构设计第 10 节 {m.group(1)} 的扩展点 {sorted(got)} 与 BA-L1 {sorted(want)} 不一致")


def check_terms(els):
    """术语与别名（白皮书 5.1、附录 E 的 G2；Q-108）：terms.yaml 的术语在 GLOSSARY.md 中有定义，别名两边一致，
    一个别名只挂在一个术语上，也不与另一个术语的名称相同。"""
    text = GLOSSARY.read_text(encoding="utf-8")
    gloss = {}
    for m in re.finditer(r"^\*\*(.+?)\*\*:\n(.+)\n(?:别名：(.+)\n)?", text, re.M):
        gloss[m.group(1)] = [a.strip() for a in m.group(3).split("、")] if m.group(3) else []
    terms = [e for e in els.values() if e["_type"] == "term" and e.get("status") != "deprecated"]  # 停用的术语已从术语表删去
    owner = {}
    for t in terms:
        if t["name"] not in gloss:
            err("术语", f"{t['id']} {t['name']} 在 GLOSSARY.md 中没有定义")
            continue
        al = t.get("aliases") or []
        if sorted(al) != sorted(gloss[t["name"]]):
            err("术语", f"{t['name']} 的别名与 GLOSSARY.md 不一致：{al} / {gloss[t['name']]}")
        mp = t.get("maps_to")
        if mp:
            eid, _, member = mp.partition("/")
            e = els.get(eid)
            if e is None:
                err("术语", f"{t['name']} 对应的元素 {mp} 不存在")
            elif member and e["_type"] == "object":
                vals = {v for a in e.get("attributes", []) for v in (a.get("values") or [])}
                states = set((e.get("states") or {}).get("values", []))
                if member not in member_names(e) | vals | states:
                    err("术语", f"{t['name']} 对应的 {mp} 不是该对象的成员")
        for a in al:
            if a in gloss:
                err("术语", f"别名“{a}”与术语同名")
            if a in owner:
                err("术语", f"别名“{a}”同时挂在 {owner[a]} 和 {t['name']} 上")
            owner[a] = t["name"]
    print(f"术语：{len(terms)} 条，别名 {len(owner)} 个")


def check_single_source(els):
    """一个事实只写一处（Q-109）。
    属性写入：写入关系只写在活动的 post.attributes；recorded_by 只用于没有已建模活动写入、由角色直接录入的属性。
    叙述重复：不同元素的说明、效果、含义、边界、口径、指引中相同或高度相似的子句，报警告，由人判断归属。"""
    import difflib
    import itertools
    writers = {}
    for a in (e for e in els.values() if e["_type"] == "activity"):
        for x in (a.get("post") or {}).get("attributes") or []:
            writers.setdefault(x, []).append(a["id"])
    for o in (e for e in els.values() if e["_type"] == "object"):
        for at in o.get("attributes") or []:
            ref, rb = f"{o['name']}.{at['name']}", at.get("recorded_by")
            if ref in writers and rb:
                err("一处", f"{ref} 已由 {'、'.join(writers[ref])} 写入，不再写 recorded_by")
            elif ref not in writers and not rb:
                err("属性写入", f"{ref} 没有写入它的活动，也没有 recorded_by")
            elif rb and els.get(rb, {}).get("_type") != "role":
                err("属性写入", f"{ref} 的 recorded_by 应为角色：{rb}")
    fields = ("description", "effect", "meaning", "note", "boundary", "rule", "guidance")
    items = []

    def walk(x, owner):
        if isinstance(x, dict):
            oid = x.get("id") or (f"{owner}/{x['name']}" if owner and "name" in x else owner)
            for k, v in x.items():
                if k in fields and isinstance(v, str):
                    items.extend((oid, c.strip()) for c in re.split(r"[；。;]", v) if len(c.strip()) >= 8)
                elif not k.startswith("_"):
                    walk(v, oid)
        elif isinstance(x, list):
            for v in x:
                walk(v, owner)
    for e in els.values():
        if "/" not in e["id"] and e["_type"] != "plan":
            walk(e, None)
    norm = lambda t: re.sub(r"[（(][^）)]*[）)]|[“”\"，,、 ]", "", t)  # noqa: E731
    dup = []
    for (a, x), (b, y) in itertools.combinations(items, 2):
        if a == b:
            continue
        nx, ny = norm(x), norm(y)
        if len(nx) >= 8 and len(ny) >= 8 and difflib.SequenceMatcher(None, nx, ny).ratio() >= 0.6:
            dup.append(f"{a}「{x[:20]}」~ {b}")
    if dup:
        warnings.append(f"疑似重复的叙述（{len(dup)}，确认各自归属后可接受）：" + "；".join(dup))


COVERAGE = ROOT / "model" / "coverage.yaml"


def iter_refs(x):
    """元素及其内嵌部分（属性、状态转换、方案）中的全部出处。"""
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "refs":
                yield from v or []
            else:
                yield from iter_refs(v)
    elif isinstance(x, list):
        for v in x:
            yield from iter_refs(v)


def load_glossary():
    return {m.group(1): m.group(0) for m in re.finditer(r"^\*\*(.+?)\*\*:\n(?:.+\n?)+", GLOSSARY.read_text(encoding="utf-8"), re.M)}


def norm_anchor(t):
    return re.sub(r'[\s"]', "", t)


def anchor_text(els, gloss, at):
    """锚点所指元素的全文：元素 ID、对象ID/属性名，或 GLOSSARY:术语名。不存在时返回 None。"""
    if at.startswith("GLOSSARY:"):
        return gloss.get(at[9:])
    oid, _, attr = at.partition("/")
    e = els.get(oid)
    if e is None:
        return None
    if attr:
        e = next((a for a in e.get("attributes") or [] if isinstance(a, dict) and a.get("name") == attr), None)
        if e is None:
            return None
    return json.dumps({k: v for k, v in e.items() if not k.startswith("_")}, ensure_ascii=False)


def check_undefined_in_boundary(els):
    """需求尚未定义的事项写在所属业务能力的边界中，并写明所指的事项（白皮书 6.2 M8，Q-112）。"""
    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                yield from walk(v, path + [str(k)])
        elif isinstance(x, list):
            for v in x:
                yield from walk(v, path)
        elif isinstance(x, str) and "未定义" in x:
            yield path
    for e in els.values():
        for path in walk({k: v for k, v in e.items() if not k.startswith("_")}, []):
            if not (e["_type"] == "capability" and path == ["boundary"]):
                err("未定义归属", f"{e['id']}.{'.'.join(path)} 写了“未定义”：写在所属业务能力的边界中，并写明所指的事项")


def check_member_keys(els):
    """成员稳定编号（白皮书 5.4，ADR 0002）：记录属性、状态、枚举取值、留存事实的取值都有编号；
    写法合法；所属范围内唯一；不复用退役编号。"""
    def vals(owner, label, values, keys):
        seen = set()
        for v in values:
            k = keys.get(v)
            if not k:
                err("成员编号", f"{owner} 的{label}取值“{v}”没有编号")
            elif not KEY_RE.match(k):
                err("成员编号", f"{owner} 的{label}取值“{v}”编号写法不合法：{k}")
            elif k in seen:
                err("成员编号", f"{owner} 的{label}取值编号重复：{k}")
            seen.add(k)
    for e in els.values():
        if e["_type"] == "object":
            retired = set(e.get("retired_keys") or [])
            seen = set()
            for a in e.get("attributes") or []:
                k = a.get("key")
                if not k:
                    err("成员编号", f"{e['id']} 的记录属性“{a['name']}”没有编号")
                    continue
                if not KEY_RE.match(k):
                    err("成员编号", f"{e['id']}/{k} 写法不合法")
                if k in seen or k == "status":
                    err("成员编号", f"{e['id']} 内编号重复：{k}")
                if k in retired:
                    err("成员编号", f"{e['id']}/{k} 复用了退役编号")
                seen.add(k)
                if a.get("type") == "枚举":
                    vals(f"{e['id']}/{k}", "", a.get("values") or [], a.get("_keys") or {})
            st = e.get("states")
            if st:
                if st.get("key") != "status":
                    err("成员编号", f"{e['id']} 的状态集合编号应为 status")
                vals(f"{e['id']}/status", "状态", st.get("values") or [], st.get("_keys") or {})
        elif e["_type"] == "fact" and e.get("retained"):
            vals(e["id"], "", e.get("values") or [], e.get("_keys") or {})


def check_identity(els):
    """标识可解析（待办 04 发现的模型缺口）：标识的每个组成部分是本对象的记录属性（有成员编号），
    或经对象关系到达的对象（写对象名称或关系名称），或“经关系到达的对象.其成员或标识部分”。
    这样标识能落到存储（属性列或关系外键），不必另起列名。"""
    objs = {e["name"]: e for e in els.values() if e["_type"] == "object"}
    rels = [e for e in els.values() if e["_type"] == "relation"]

    def neighbours(o):
        out = {}
        for r in rels:
            a, b = els.get(r["from"], {}), els.get(r["to"], {})
            if a.get("id") == o["id"] and b.get("_type") == "object":
                out[b["name"]] = b
                out[r["name"]] = b
            if b.get("id") == o["id"] and a.get("_type") == "object":
                out[a["name"]] = a
        return out

    for name, o in objs.items():
        attrs = {a["name"] for a in o.get("attributes") or []}
        nb = neighbours(o)
        for p in identity_parts(o):
            head, dot, tail = p.partition(".")
            if not dot:
                if p in attrs or (p in nb and nb[p]["id"] != o["id"]):
                    continue
                err("标识可解析", f"{o['id']} 的标识部分“{p}”不是本对象的记录属性，也不是经关系到达的对象")
            else:
                t = nb.get(head)
                if not t:
                    err("标识可解析", f"{o['id']} 的标识部分“{p}”：“{head}”不是经关系到达的对象")
                elif tail not in member_names(t) | set(identity_parts(t)):
                    err("标识可解析", f"{o['id']} 的标识部分“{p}”：“{tail}”不是{head}的成员或标识部分")


def check_capability_scope(els):
    """业务能力的说明就是它的范围（browse 作为“范围”展示），要写明范围，不以“见某术语”的引用代替（C38）。"""
    for e in els.values():
        if e["_type"] == "capability" and re.fullmatch(r"\s*见“[^”]+”\s*(（[^）]*）)?\s*", e.get("description") or ""):
            err("能力范围", f"{e['id']} 的说明只是引用：{e['description']}；写明这个能力包括什么")


def check_prd_coverage(els, prd):
    """PRD 陈述 → 模型位置（白皮书 9.6，Q-110）。只对照 PRD，不对照金标题目：
    范围内的每条 AC、BR 都在 coverage.yaml 中登记；登记的原文短语仍在所指元素中（删改模型不会悄悄丢掉一条陈述）。
    范围：模型元素引用到的用户故事下的全部 AC，以及全部 BR。"""
    if not COVERAGE.exists():
        warnings.append("PRD 覆盖表不存在，未检查")
        return
    cov = yaml.safe_load(COVERAGE.read_text(encoding="utf-8")) or {}
    stmts, cur = set(), None
    for line in prd.split("\n"):
        m = re.match(r"\*\*(US-\d{4})", line)
        if m:
            cur = m.group(1)
        m = re.match(r"- (AC\d+)", line)
        if m and cur:
            stmts.add(f"{cur}-{m.group(1)}")
    brs = set(re.findall(r"^\| (BR-\d+) \|", prd, re.M))
    refs = {str(r) for e in els.values() for r in iter_refs(e)}
    stories = {r[:7] for r in refs if r.startswith("US-")}
    scope = {s for s in stmts if s[:7] in stories} | brs
    for s in sorted(scope - set(cov)):
        err("PRD 覆盖", f"{s} 在范围内，但没有登记在 coverage.yaml")
    for s in sorted(set(cov) - stmts - brs):
        err("PRD 覆盖", f"coverage.yaml 登记的 {s} 在 PRD 中不存在")
    gloss = load_glossary()
    norm = norm_anchor

    def text(at):
        return anchor_text(els, gloss, at)

    gaps = []
    for s, items in cov.items():
        for it in items or []:
            if "at" in it:
                t = text(it["at"])
                if t is None:
                    err("PRD 覆盖", f"{s} 指向的 {it['at']} 不存在")
                elif norm(str(it["p"])) not in norm(t):
                    err("PRD 覆盖", f"{s} 的短语“{it['p']}”已不在 {it['at']} 中：陈述被删改了，确认它仍有归属后再改覆盖表")
            elif "gap" in it:
                gaps.append(s)
            elif "nonmodel" not in it:
                err("PRD 覆盖", f"{s} 的条目缺少 at/gap/nonmodel")
    if gaps:
        warnings.append(f"PRD 陈述中模型尚未表达的部分（{len(gaps)}，见 coverage.yaml 的 gap）：" + "，".join(gaps))


def closure_hints(els):
    """写入闭合（C80 ③，Q-239）：建表对象要有活动创建，记录属性、多对多引用关系要有活动写入；
    写了 maintained_by（如由配置维护）的对象不查；写了 deferred_to 的关系单列为推迟（Q-240）。只作提示：组合成员随所属对象的活动或扩展点输出产生。"""
    import tables as T
    objs = {e["id"]: e for e in els.values() if e["_type"] == "object" and e.get("status", "active") == "active"}
    acts = [e for e in els.values() if e["_type"] == "activity" and e.get("status", "active") == "active"]
    tabled = {i: o for i, o in objs.items() if i.rpartition(".")[2] in T.TABLES and not o.get("maintained_by")}
    written = {x for a in acts for x in (a.get("post") or {}).get("attributes") or []}
    created = {o for a in acts for o in a.get("outputs") or []}
    produced = set()  # 扩展点输出中出现的对象和“对象.成员”
    for o in objs.values():
        for x in o.get("extension_points") or []:
            produced |= set(re.findall(r"[^\s{}\[\]:,'\"]+", json.dumps(x.get("output"), ensure_ascii=False)))
    out = []
    for i, o in tabled.items():
        if i not in created and o["name"] not in produced:
            out.append(f"{o['name']} 没有活动创建")
        for a in o.get("attributes") or []:
            ref = f"{o['name']}.{a['name']}"
            if a.get("status", "active") == "active" and ref not in written and ref not in produced and a["name"] not in produced:
                out.append(f"{ref} 没有活动写入")
    deferred = []
    for r in (e for e in els.values() if e["_type"] == "relation" and e.get("status", "active") == "active"):
        if r.get("cardinality") == "n:m" and r["from"] in tabled and r["to"] in tabled:
            if f"{objs[r['from']]['name']}.{r['name']}" not in written:
                if r.get("deferred_to"):
                    deferred.append(f"“{r['name']}”推迟到{r['deferred_to']}")
                else:
                    out.append(f"多对多关系“{r['name']}”没有活动写入")
    if out:
        warnings.append(f"写入闭合（{len(out)}，补活动、写进后置结果，或写明 maintained_by、deferred_to）：" + "；".join(out))
    if deferred:
        warnings.append(f"写入闭合推迟（{len(deferred)}，写入它们的活动在以后的发布）：" + "；".join(deferred))


def main():
    els = load()
    objs = {e["id"]: e for e in els.values() if e["_type"] == "object"}
    facts = {e["id"]: e for e in els.values() if e["_type"] == "fact"}
    for f in facts.values():
        if f["of"] in objs:
            objs[f["of"]].setdefault("_facts", set()).add(f["name"])
    by_name = {}
    for o in objs.values():
        by_name[o["name"]] = member_names(o) | o.get("_facts", set())
    objs_by_name = {o["name"]: o for o in objs.values()}
    nm_rels = {}  # 对象出发的多对多引用关系，可写在后置属性中（Q-239）
    for r in (e for e in els.values() if e["_type"] == "relation"):
        if r.get("cardinality") == "n:m" and r.get("kind") == "reference" and r.get("from") in objs:
            nm_rels.setdefault(objs[r["from"]]["name"], set()).add(r["name"])

    # 1 结构
    for e in els.values():
        for k in REQUIRED.get(e["_type"], []):
            if k not in e or e[k] in ("", []):
                err("结构", f"{e['id']} 缺少 {k}")
        if not ID_RE.match(e["id"]):
            err("结构", f"ID 格式不符：{e['id']}")
        if e.get("status") not in ("draft", "active", "deprecated"):
            err("结构", f"{e['id']} 状态取值不合法：{e.get('status')}")
        if not e.get("refs"):
            err("结构", f"{e['id']} 缺少 refs（5.3）")

    # 2 引用完整
    for e in els.values():
        for ref in iter_ids(e):
            base, _, member = ref.partition("/")
            tgt = els.get(base)
            if tgt is None:
                err("引用完整", f"{e['id']} 引用了不存在的 {ref}")
            elif tgt.get("status") == "deprecated" and e.get("status") != "deprecated":
                err("引用完整", f"{e['id']} 引用了已废弃的 {ref}")
            elif member and tgt["_type"] == "object":
                ok = member in member_names(tgt) or member in (tgt.get("states") or {}).get("values", [])
                if not ok:
                    err("引用完整", f"{e['id']} 引用了 {base} 上不存在的 {member}")

    # 停用的元素只保留记录，以下检查只看在用的
    retired = {k for k, e in els.items() if e.get("status") == "deprecated"}
    els = {k: e for k, e in els.items() if k not in retired}

    # 3 组合封装
    parent = {}
    for r in els.values():
        if r["_type"] == "relation" and r["kind"] == "composition":
            if r["to"] in parent:
                err("组合封装", f"{r['to']} 被多个对象组合")
            parent[r["to"]] = r["from"]
    def ancestors(o):
        seen = []
        while o in parent:
            o = parent[o]
            if o in seen:
                err("组合封装", f"组合成环：{o}")
                break
            seen.append(o)
        return seen
    # 活动所在的业务流只写在业务流的有序 activities 上（一处，C35），这里反推
    flow_of = {}
    for f in (e for e in els.values() if e["_type"] == "flow"):
        for x in f["activities"]:
            if x in flow_of:
                err("结构", f"{x} 同时列在 {flow_of[x]} 和 {f['id']} 中")
            flow_of[x] = f["id"]
    for a in (e for e in els.values() if e["_type"] == "activity"):
        flow = els.get(flow_of.get(a["id"]))
        if not flow:
            err("结构", f"{a['id']} 不在任何业务流中")
            continue
        for out in a["outputs"]:
            if out in parent:
                chain = ancestors(out)
                if flow["main_object"] not in chain:
                    err("组合封装", f"{a['id']} 改变组合成员 {out}，但所在业务流的主对象 {flow['main_object']} 不是其所属对象 {chain}")
    for f in (e for e in els.values() if e["_type"] == "flow"):
        for k in ("start", "end"):
            v = f.get(k)
            if v:
                o, _, st = v.partition("/")
                if o != f["main_object"] and f["main_object"] not in ancestors(o):
                    err("结构", f"{f['id']} 的 {k} 不在主对象及其组合成员上")
                elif st not in (objs[o].get("states") or {}).get("values", []):
                    err("结构", f"{f['id']} 的 {k} 不是 {o} 的状态")

    # 4 状态闭合
    for o in objs.values():
        st = o.get("states")
        if not st:
            continue
        vals, reach = st["values"], set()
        for t in st["transitions"]:
            if t["by"] not in els:
                err("状态闭合", f"{o['id']} 的转换 {t['from']}→{t['to']} 没有存在的触发活动")
            for s in (t["from"], t["to"]):
                if s is not None and s not in vals:
                    err("状态闭合", f"{o['id']} 的转换用了未定义的状态 {s}")
        frontier = {t["to"] for t in st["transitions"] if t["from"] is None}
        while frontier:
            reach |= frontier
            frontier = {t["to"] for t in st["transitions"] if t["from"] in reach} - reach
        for s in set(vals) - reach:
            err("状态闭合", f"{o['id']} 的状态 {s} 不可达")

    # 5 规则完整
    for a in (e for e in els.values() if e["_type"] == "activity" and "acts_on" in e):  # 作用对象（Q-233）
        if els.get(a["acts_on"], {}).get("_type") != "object":
            err("引用完整", f"{a['id']} 的 acts_on 不是业务对象：{a['acts_on']}")
    for r in (e for e in els.values() if e["_type"] == "rule"):
        use = r.get("use")
        if "kind" in r:
            err("规则完整", f"{r['id']} 仍写 kind；白皮书 v4.1 改为 use（Q-165）")
        if use not in RULE_USES:
            err("规则完整", f"{r['id']} 用途不合法：{use}")
        if use == "constraint":
            for k in ("strength", "applies_to"):
                if not r.get(k):
                    err("规则完整", f"{r['id']} 是约束规则，缺少 {k}")
        if "strength" in r and r["strength"] not in ("normative", "reference"):
            err("规则完整", f"{r['id']} 约束强度不合法")
        if use == "constraint" and r.get("strength") == "normative" and r["result"] not in ("allow", "deny", "escalate", "flag"):
            err("规则完整", f"{r['id']} 规范性约束的结果不合法：{r['result']}")
        if "protects" in r and "scope" not in r:
            err("规则完整", f"{r['id']} 的 protects 只用于逐项约束")
        if "scope" in r:  # 逐项约束（Q-232）：违反的项不写入，活动照常提交
            if use != "constraint" or r["scope"] != "逐项" or r.get("result") != "deny":
                err("规则完整", f"{r['id']} 的 scope 只能是“逐项”，且只用于结果为 deny 的约束")
            elif "check" in r or r["id"] not in {x.get("implements") for x in els.values() if x["_type"] == "extension"}:  # 由扩展点实现的没有检查条件
                given = [k for k, v in (r.get("params") or {}).items() if v.get("by") == "调用方输入"]
                if len(given) != 1 or f"参数.{given[0]}" not in json.dumps(r.get("check"), ensure_ascii=False):
                    err("规则完整", f"{r['id']} 是逐项约束，须有且只有一个调用方输入的参数（项），并在检查条件中引用")
                prot = r.get("protects")  # 保护的对象（Q-237）：只拦写这个对象的那一项；不写则拦该项的全部写入
                if prot is not None and els.get(prot, {}).get("_type") != "object":
                    err("规则完整", f"{r['id']} 的 protects 不是对象：{prot}")
        if use == "recognize" and els.get(r["result"], {}).get("_type") != "scene":
            err("规则完整", f"{r['id']} 是场景识别规则，输出不是决策场景：{r['result']}")
        if use == "enable" and els.get(r["result"], {}).get("_type") != "plan":
            err("规则完整", f"{r['id']} 是方案启用规则，输出不是方案：{r['result']}")
        if use in ("recognize", "enable") and r.get("applies_to"):
            err("规则完整", f"{r['id']} 是 BA-L2 规则，不写作用对象")

    # 决策场景完整（白皮书 v4.1，5.8；C62：方案可写明系统外办理）
    tool_of = {}  # 逻辑工具由业务活动一对一推出：tool.<ctx>.x ↔ act.<ctx>.x
    for a in (e for e in els.values() if e["_type"] == "activity"):
        tool_of["tool." + a["id"].split(".", 1)[1]] = a["id"]
    plan_tools = {}
    for ed in edges:
        k, src, dst = ed.get("kind"), ed.get("from"), ed.get("to")
        if k not in MAP_KINDS:
            err("决策场景完整", f"{ed.get('_file')} 中边的类型不合法：{k}")
            continue
        dst = dst if isinstance(dst, list) else [dst]
        if k == "plan_tool":
            if els.get(src, {}).get("_type") != "plan":
                err("决策场景完整", f"映射边的起点不是方案：{src}")
                continue
            for x in dst:
                if x not in tool_of:
                    err("决策场景完整", f"{src} 映射到的逻辑工具没有对应的业务活动：{x}")
            plan_tools.setdefault(src, []).extend(dst)
    recognized = {r["result"] for r in els.values() if r["_type"] == "rule" and r.get("use") == "recognize"}
    recognized |= {ed.get("to") for ed in edges if ed.get("kind") == "intent_scene" and isinstance(ed.get("to"), str)}
    defaults = {ed.get("from") for ed in edges if ed.get("kind") == "scene_default"}
    for sc in (e for e in els.values() if e["_type"] == "scene"):
        if sc["id"] not in recognized:
            err("决策场景完整", f"{sc['id']} 没有识别它的规则或映射边")
        if len(sc.get("plans") or []) < 2 and sc["id"] not in defaults:
            err("决策场景完整", f"{sc['id']} 少于两个方案，也没有默认方案")
    for p in (e for e in els.values() if e["_type"] == "plan"):
        if p.get("selection") not in SELECTIONS:
            err("决策场景完整", f"{p['id']} 的选定方式不合法：{p.get('selection')}")
        if p.get("selection") == "ai":
            for t in plan_tools.get(p["id"], []):
                lv = els.get(tool_of.get(t), {}).get("execution_level")
                if lv not in ("自动执行", "执行后复核"):
                    err("决策场景完整", f"{p['id']} 由 AI 推荐，但 {tool_of.get(t)} 的执行等级不允许 agent 自主执行：{lv}")
        if p.get("outside") and p["id"] in plan_tools:
            err("决策场景完整", f"{p['id']} 写明系统外办理，又有映射边")
        if not p.get("outside") and p["id"] not in plan_tools:
            err("决策场景完整", f"{p['id']} 没有到逻辑工具的映射边，也没有写明系统外办理")
        for k in ("applies_when", "then"):
            if k in p:
                err("结构", f"{p['id']} 仍写 {k}；白皮书 v4.1 改为方案启用规则和映射边（Q-165）")

    # 6 概念引用、7 事实可判定：文本中的“对象名.成员名”
    names = sorted(by_name, key=len, reverse=True)
    def check_text(owner, text):
        if not isinstance(text, str):
            return
        if re.search(r"\b[a-z]+_[a-z_]+\b", text):
            err("概念引用", f"{owner} 的条件或口径疑似含表名、字段名：{text}")
        for n in names:
            for m in re.finditer(re.escape(n) + r"\.", text):
                rest = text[m.end():]
                if not any(rest.startswith(x) for x in by_name[n]):
                    err("概念引用", f"{owner} 引用了 {n} 上不存在的成员：{n}.{rest[:12]}")
    for e in els.values():
        for k in ("condition", "rule", "pre", "when"):
            check_text(e["id"], e.get(k))
        for t in (e.get("states") or {}).get("transitions", []):
            check_text(e["id"], t.get("when"))
        for x in (e.get("post") or {}).get("attributes", []) if e["_type"] == "activity" else []:
            o, _, m = x.partition(".")
            if o in by_name and m in nm_rels.get(o, set()):
                continue  # 写该对象出发的多对多引用关系（Q-239）
            if o not in by_name or m not in by_name[o]:
                err("概念引用", f"{e['id']} 写入的 {x} 不存在")
        # 删除：后置结果列出活动可能删除的对象（Q-239）
        for x in (e.get("post") or {}).get("removes", []) if e["_type"] == "activity" else []:
            if x not in objs:
                err("引用完整", f"{e['id']} 删除的 {x} 不是业务对象")
        # 固定写入（Q-146）：活动总是写入同一个值，或按引用取值；不由执行者填写，界面不显示为输入项
        post = (e.get("post") or {}) if e["_type"] == "activity" else {}
        for x, v in (post.get("fixed") or {}).items():
            if x not in (post.get("attributes") or []):
                err("属性写入", f"{e['id']} 固定写入的 {x} 不在写入的属性中")
                continue
            o, _, m = x.partition(".")
            if isinstance(v, dict) and "ref" in v:
                ro, _, rm = v["ref"].partition(".")
                if ro not in by_name or rm not in by_name[ro]:
                    err("概念引用", f"{e['id']} 固定写入 {x} 引用的 {v['ref']} 不存在")
            else:
                attr = next((a for a in objs_by_name.get(o, {}).get("attributes", []) if a["name"] == m), {})
                vals = [a["name"] if isinstance(a, dict) else a for a in attr.get("values") or []]
                if vals and v not in vals:
                    err("属性写入", f"{e['id']} 固定写入 {x} 的值 {v} 不是合法取值")

    # 8 角色覆盖
    for a in (e for e in els.values() if e["_type"] == "activity"):
        if a["role"] not in els or els[a["role"]]["_type"] != "role":
            err("角色覆盖", f"{a['id']} 没有有效的执行角色")
        if a.get("confirmed_by") and els.get(a["confirmed_by"], {}).get("_type") != "role":
            err("角色覆盖", f"{a['id']} 的确认角色不是角色：{a['confirmed_by']}")
    # 执行等级（白皮书 6.3、6.9；Q-141、Q-142）
    # agent 执行的活动：由策略触发，或有执行等级（允许由负责的人委托），至少一项；
    # 系统执行的活动：由策略触发，不写执行等级；人执行的活动：执行等级可选，表示 AI 代办时的等级
    LEVELS = ("自动执行", "执行后复核", "执行前确认", "仅人工")
    triggered = {p.get("then") for p in els.values() if p["_type"] == "policy"}
    for r in (e for e in els.values() if e["_type"] == "role"):
        if r.get("kind") not in ("human", "agent", "system"):
            err("结构", f"{r['id']} 的类型不合法：{r.get('kind')}")
    for a in (e for e in els.values() if e["_type"] == "activity"):
        kind = els.get(a["role"], {}).get("kind")
        lv = a.get("execution_level")
        if "initiated_by" in a:
            err("结构", f"{a['id']} 仍有 initiated_by；发起由授权推出，改写执行等级（Q-141）")
        if lv is not None and lv not in LEVELS:
            err("角色覆盖", f"{a['id']} 的执行等级不合法：{lv}")
        if kind == "agent":
            if lv == "仅人工":
                err("角色覆盖", f"{a['id']} 由 agent 执行，执行等级不能是仅人工")
            if not lv and a["id"] not in triggered:
                err("角色覆盖", f"{a['id']} 由 agent 执行，但没有策略触发，也没有执行等级")
        if kind == "system":
            if lv:
                err("角色覆盖", f"{a['id']} 由系统执行，不写执行等级")
            if a["id"] not in triggered:
                err("角色覆盖", f"{a['id']} 由系统执行，但没有策略触发")
    # 事件由哪些活动产生只写在活动的 post.emits 上（一处，C35），这里反推
    emitted = set()
    for a in (e for e in els.values() if e["_type"] == "activity"):
        x = (a.get("post") or {}).get("emits") or []
        emitted |= {x} if isinstance(x, str) else set(x)
    for ev in (e for e in els.values() if e["_type"] == "event"):
        if ev["id"] not in emitted:
            err("引用完整", f"{ev['id']} 没有产生它的业务活动")
    for p in (e for e in els.values() if e["_type"] == "plan"):
        if p.get("selection") != "human" and not p.get("chosen_by"):
            continue
        role = els.get(p.get("chosen_by"), {})
        if p.get("selection") == "human" and not p.get("guidance"):
            err("角色覆盖", f"{p['id']} 由人确认但没有判断指引")
        if role.get("_type") != "role":
            err("角色覆盖", f"{p['id']} 的选定角色不是角色：{p.get('chosen_by')}")
    for po in (e for e in els.values() if e["_type"] == "policy"):
        on = po["trigger"] if isinstance(po["trigger"], list) else [po["trigger"]]
        for x in on:
            if not (x.startswith("定时") or els.get(x, {}).get("_type") == "event"):
                err("结构", f"{po['id']} 的触发既不是事件也不是定时：{x}")
        if els.get(po["then"], {}).get("_type") not in ("activity", "scene"):
            err("结构", f"{po['id']} 要做的事不是业务活动或决策场景")

    # 出处存在
    prd = PRD.read_text(encoding="utf-8")
    qtext = QUESTIONS.read_text(encoding="utf-8")
    for e in els.values():
        for r in e.get("refs", []):
            r = str(r)
            m = re.match(r"^(US-\d{4})(?:-AC(\d+))?$", r)
            if m:
                i = prd.find(f"**{m.group(1)}")
                if i < 0:
                    err("出处", f"{e['id']} 的出处 {r} 在 PRD 中不存在")
                elif m.group(2):
                    j = prd.find("\n**US-", i + 5)
                    if f"AC{m.group(2)}" not in prd[i:j]:
                        err("出处", f"{e['id']} 的出处 {r} 在 PRD 中没有该验收标准")
            elif re.match(r"^BR-\d+$", r) and f"| {r} |" not in prd:
                err("出处", f"{e['id']} 的出处 {r} 在 PRD 中不存在")
            elif re.match(r"^Q-\d+$", r) and f"## {r}：" not in qtext and f"## {r}:" not in qtext:
                err("出处", f"{e['id']} 的出处 {r} 在 questions.md 中不存在")

    # 9 锚点覆盖：按目标能力决定是否适用（白皮书 5.8）；当前目标能力只到读模型（Q-106），不检查
    warnings.append("锚点覆盖：目标能力只到读模型（Q-106），未检查")

    verified = check_exprs(els)
    check_terms(els)
    check_extensions(els)
    check_extensions_in_design(els)
    check_single_source(els)
    check_prd_coverage(els, prd)
    check_capability_scope(els)
    check_member_keys(els)
    check_identity(els)
    check_undefined_in_boundary(els)

    counts = {}
    for e in els.values():
        counts[e["_type"]] = counts.get(e["_type"], 0) + 1
    print("元素数：" + "，".join(f"{k} {v}" for k, v in sorted(counts.items())))

    # 依据覆盖率
    if EVIDENCE.exists():
        gold = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
        gold = gold if isinstance(gold, list) else gold["questions"]
        confirmed = [q["id"] for q in gold if q.get("status") == "confirmed"]
        ev = yaml.safe_load(EVIDENCE.read_text(encoding="utf-8"))["chains"]
        evmap = {c["id"]: c for c in ev}
        covered, gaps = 0, []
        for qid in confirmed:
            c = evmap.get(qid)
            if not c:
                gaps.append(f"{qid} 没有依据链")
                continue
            old = [x for x in c.get("elements", []) if x.partition("/")[0] in retired]
            if old:
                warnings.append(f"依据链引用了停用的元素，由评测会话更新：{qid} {old}")
            bad = [x for x in c.get("elements", []) if x.partition("/")[0] not in els and x not in old]
            if bad:
                err("依据链", f"{qid} 引用了不存在的元素 {bad}")
            if c.get("gap"):
                gaps.append(f"{qid} 缺口（{c['gap']['kind']}）：{c['gap']['note']}")
            elif c.get("elements") and not bad:
                covered += 1
        # 依据链直接引用的元素，加上它们结构上依赖的元素（所属对象、业务流、能力、角色、场景、关系两端）
        used = {x.partition('/')[0] for c in ev for x in c.get("elements", [])}
        frontier = set(used)
        while frontier:
            nxt = set()
            for x in frontier:
                e = dict(els.get(x, {}))
                if e.get("_type") == "activity":
                    e["flow"] = flow_of.get(x)
                if e.get("_type") in ("scene", "plan"):  # 识别、启用它的规则，方案映射到的逻辑工具对应的业务活动（v4.1）
                    nxt |= {r for r, y in els.items() if y["_type"] == "rule" and y.get("result") == x}
                if e.get("_type") == "plan":
                    nxt |= {tool_of[t] for t in plan_tools.get(x, []) if t in tool_of}
                for k in ("of", "flow", "capability", "role", "confirmed_by", "value_stream", "main_object", "scene", "from", "to", "applies_to", "chosen_by", "then", "result"):
                    v = e.get(k)
                    for v in v if isinstance(v, list) else [v]:
                        if isinstance(v, str) and v.partition("/")[0] in els:
                            nxt.add(v.partition("/")[0])
            frontier = nxt - used
            used |= nxt
        unused = sorted(e for e in els if els[e]["_type"] not in ("term", "context") and e not in used)
        print(f"依据覆盖率：{covered}/{len(confirmed)}（{covered / len(confirmed):.0%}）")

        # 能力解锁（白皮书 6.2、9.1；Q-106）。M1–M4、M6–M8 只需 L1、L2；M5 要求依据链中拦截、转人工的规则
        # 和引用的业务事实都写了受限表达式（check）；M9、M10 及读实例、写实例要求锚点和 L3 工具，本项目尚未建。
        caps_known = {f"M{i}" for i in range(1, 11)} | {f"I{i}" for i in range(1, 7)} | {"X1", "X2", "X3"}
        has_anchor_or_tool = any(e["_type"] in ("anchor", "tool") for e in els.values())

        def locked_reason(cap, chain):
            if cap in ("M1", "M2", "M3", "M4", "M6", "M7", "M8"):
                return None
            if cap == "M5":
                need = []
                for x in chain.get("elements", []):
                    e = els.get(x.partition("/")[0], {})
                    if (e.get("_type") == "rule" and e.get("result") in ("deny", "escalate")) or e.get("_type") == "fact":
                        if e["id"] not in verified:
                            need.append(e["id"])
                return f"受限表达式未写、正反例题未通过或答案待确认：{', '.join(sorted(set(need)))}" if need else None
            return None if has_anchor_or_tool else "没有锚点和 L3 工具"

        per_cap, unlocked, locked = {}, [], []
        for qid in confirmed:
            c = evmap.get(qid) or {}
            cl = c.get("capabilities") or []
            if not cl:
                err("能力标注", f"{qid} 没有标注能力")
                continue
            bad = [x for x in cl if x not in caps_known]
            if bad:
                err("能力标注", f"{qid} 能力编号无效 {bad}")
            reasons = []
            for x in cl:
                per_cap[x] = per_cap.get(x, 0) + 1
                r = locked_reason(x, c)
                if r:
                    reasons.append(f"{x} {r}")
            (locked if reasons else unlocked).append((qid, reasons))
        order = sorted(per_cap, key=lambda k: (k[0] != "M", k[0] != "I", int(k[1:])))
        print("能力标注：" + "，".join(f"{k} {per_cap[k]}" for k in order))
        ucov = sum(1 for q, _ in unlocked if not (evmap[q].get("gap")))
        print(f"能力已解锁的题：{len(unlocked)}/{len(confirmed)}；其中依据覆盖 {ucov}/{len(unlocked)}"
              + (f"（{ucov / len(unlocked):.0%}）" if unlocked else ""))
        if "--capability-json" in sys.argv:
            out = pathlib.Path(sys.argv[sys.argv.index("--capability-json") + 1])
            out.write_text(json.dumps({"unlocked": [q for q, _ in unlocked], "locked": dict(locked)}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
        print(f"能力未解锁的题（{len(locked)}）：")
        for q, rs in locked:
            print(f"  {q}：" + "；".join(rs))
        for g in gaps:
            print("  缺口：" + g)
        print(f"没有任何题目用到的元素（{len(unused)}）：" + "，".join(unused))
    else:
        print("依据链文件不存在，未统计覆盖率")

    closure_hints(els)
    for w in warnings:
        print("提示：" + w)
    for c, m in errors:
        print(f"[{c}] {m}")
    print(f"错误 {len(errors)} 条")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
