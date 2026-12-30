"""读取元模型 model/metamodel.yaml，核对它自身，并生成可读的表格 docs/design/implementation/generated/metamodel.md。

violations() 检查模型内容是否符合元模型：只用定义过的字段和关系，类型、数量和终点符合定义；由 validate.py 调用。

用法：
    python3 model/metamodel.py          # 重新生成
    python3 model/metamodel.py --check  # 只核对生成结果与仓库中的文件一致
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expr as X  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "model/metamodel.yaml"
OUT = ROOT / "docs/design/implementation/generated/metamodel.md"
CONTEXTS = ROOT / "model/contexts"
# 模型文件的分节 -> 节点；对象关系是边（relations、maps），规则的节点由 use 决定
SECTIONS = {"contexts": "context", "value_streams": "value_stream", "flows": "flow", "capabilities": "capability",
            "activities": "activity", "events": "event", "objects": "object", "facts": "fact",
            "rules": "rule", "policies": "policy", "scenes": "scene", "terms": "term", "queries": "logical_tool"}
NESTED = {"attributes": "attribute", "states": "state", "plans": "plan", "extension_points": "extension"}  # 写在所属节点里的节点
# 关系的一项写成字典时，终点所在的键
TARGET_KEY = {"emits": "event", "activities": "activity"}
SOURCE = {"authored": "人工编写", "collected": "自动采集"}


def problems(m: dict) -> list[str]:
    """元模型自身的错误：格、类型、节点引用不存在，关系重名，数量不合法，关系没写怎样得到。"""
    out, nodes = [], m["nodes"]
    for k, n in nodes.items():
        if n["cell"] not in m["cells"]:
            out.append(f"节点 {k} 的格 {n['cell']} 未定义")
        if n["source"] not in SOURCE:
            out.append(f"节点 {k} 的来源 {n['source']} 不合法")
        if n.get("owner") and n["owner"] not in nodes:
            out.append(f"节点 {k} 的所属节点 {n['owner']} 未定义")
    for owner, fields in [("common", m["common"]), *((k, n["fields"]) for k, n in nodes.items())]:
        for f, d in fields.items():
            if d["type"] not in m["types"]:
                out.append(f"{owner}.{f} 的类型 {d['type']} 未定义")
            if (d["type"] == "enum") != ("enum" in d):
                out.append(f"{owner}.{f} 的枚举取值与类型不一致")
            if "required" in d and "required_when" in d:
                out.append(f"{owner}.{f} 同时写了 required 和 required_when")
    for k in nodes:
        out += [f"节点 {k} 缺少说明 {x}" for x in ("definition", "include_when", "exclude", "example") if not nodes[k].get(x)]
    for owner, fields in [("common", m["common"]), *((k, n["fields"]) for k, n in nodes.items())]:
        for f, d in fields.items():
            needed = ["meaning", "example"] + ([] if d.get("required") else ["when_empty"])
            out += [f"{owner}.{f} 缺少说明 {x}" for x in needed if not d.get(x)]
            out += [f"{owner}.{f} 的取值 {v} 缺少说明" for v, e in d.get("enum", {}).items()
                    if not (isinstance(e, dict) and e.get("meaning"))]
    keys = [r["key"] for r in m["relations"]]
    out += [f"关系编号重复：{k}" for k in sorted({k for k in keys if keys.count(k) > 1})]
    for r in m["relations"]:
        out += [f"关系 {r['key']} 缺少说明 {x}" for x in ("meaning", "example") if not r.get(x)]
        ends = r["from"] + ([] if r["to"] == "any_ba" else r["to"])
        out += [f"关系 {r['key']} 指向未定义的节点 {x}" for x in ends if x not in nodes]
        if r["max"] != "n" and r["min"] > r["max"]:
            out.append(f"关系 {r['key']} 的数量不合法")
        if ("at" in r) == ("by" in r):
            out.append(f"关系 {r['key']} 应写明 at 或 by 之一")
    return out


def load_model() -> dict[str, list]:
    """全部模型文件按分节合并。"""
    out: dict[str, list] = {}
    for f in sorted(CONTEXTS.rglob("*.yaml")):
        for section, items in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).items():
            out.setdefault(section, []).extend(items or [])
    return out


def _list(v) -> list:
    return v if isinstance(v, list) else [] if v is None else [v]


def _typed(kind: str, v, enum) -> bool:
    if kind in ("text", "key"):
        return isinstance(v, str)
    if kind == "enum":
        return isinstance(v, str) and v in enum
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "map":
        return isinstance(v, dict)
    if kind == "items":
        return isinstance(v, list)
    if kind == "values":
        return isinstance(v, list) and bool(v) and all(isinstance(x, str) or (isinstance(x, dict) and set(x) == {"key", "name"}) for x in v)
    try:  # expr
        X.refs(v)
    except (X.ExprError, KeyError, TypeError, AttributeError):
        return False
    return True


def cited(m: dict, x, where: str = ""):
    """说明文字中的出处编号：(位置, 编号)。出处只写在 refs（Q-334）。"""
    if isinstance(x, dict):
        for k, v in x.items():
            if k != "refs":
                yield from cited(m, v, f"{where}.{k}" if where else str(k))
    elif isinstance(x, list):
        for v in x:
            yield from cited(m, v, where)
    elif isinstance(x, str):
        yield from ((where, r[0]) for r in re.finditer(m["common"]["refs"]["pattern"], x))


def violations(m: dict, data: dict[str, list]) -> list[str]:
    """模型内容不符合元模型的地方。data：分节 -> 元素（load_model 的结果）。"""
    out: list[str] = []
    kinds: dict[str, str] = {}      # 编号 -> 节点
    els: dict[str, dict] = {}
    of_rule = {n["when"]["use"]: k for k, n in m["nodes"].items() if "use" in n.get("when", {})}
    todo: list[tuple[str, str, dict]] = []  # (显示用的编号, 节点, 内容)
    for section, items in data.items():
        if section in ("relations", "maps"):
            continue
        if section not in SECTIONS:
            out.append(f"未知的分节 {section}")
            continue
        for e in items:
            kind = SECTIONS[section]
            if kind == "rule":
                kind = of_rule.get(e.get("use"), "")
                if not kind:
                    out.append(f"{e['id']} 的 use 不合法：{e.get('use')}")
                    continue
            todo.append((e["id"], kind, e))
            for key, sub in NESTED.items():
                for x in _list(e.get(key)):
                    todo.append((x["id"] if "id" in m["nodes"][sub] else f"{e['id']}/{x.get('name', '状态')}", sub, x))
    for i, kind, e in todo:
        kinds[i], els[i] = kind, e
    for i, e in [(i, e) for i, _, e in todo] + [(r.get("id", "（没有编号的关系）"), r) for r in data.get("relations") or []]:
        own = {k: v for k, v in e.items() if k not in NESTED}  # 写在里面的节点另查
        out += [f"{i} 的 {where} 写了出处编号 {ref}：出处只写在 refs" for where, ref in cited(m, own)]
    # “对象名.成员名” -> 终点的节点：属性、状态、业务事实；对象关系的名称和对方对象的名称指向对象
    members: dict[str, str] = {}
    names = {e["name"]: i for i, k, e in todo if k == "object"}
    for i, kind, e in todo:
        if kind in ("attribute", "state"):
            members[f"{els[i.partition('/')[0]]['name']}.{e.get('name', '状态')}"] = kind
        elif kind == "fact" and e.get("of") in els:
            members[f"{els[e['of']]['name']}.{e['name']}"] = "fact"
    ends: dict[str, set] = {i: set() for i in names.values()}
    for r in data.get("relations") or []:
        for a, b in ((r.get("from"), r.get("to")), (r.get("to"), r.get("from"))):
            if a in ends and b in els:
                ends[a] |= {els[b]["name"]} | ({r["name"]} if a == r.get("from") else set())
                for n in ends[a]:
                    members.setdefault(f"{els[a]['name']}.{n}", "object")

    def kind_of(ref, owner: str) -> str | None:
        """关系终点的节点；写成名称的在所属对象内查找。"""
        if not isinstance(ref, str):
            return None
        if ref in kinds:
            return kinds[ref]
        if ref in members:
            return members[ref]
        if owner in ends:
            name = els[owner]["name"]
            head, _, tail = ref.partition(".")
            if not tail:
                return members.get(f"{name}.{ref}")
            return "attribute" if head in ends[owner] and head in names and (
                f"{head}.{tail}" in members or tail in ends[names[head]]) else None
        return None

    def check_items(i, where, spec, items):
        for x in items:
            if not isinstance(x, dict):
                out.append(f"{i} 的 {where} 每项应写成字段")
                continue
            out.extend(f"{i} 的 {where} 多写了 {k}" for k in x if k not in spec)
            out.extend(f"{i} 的 {where} 缺少 {k}" for k, d in spec.items() if d.get("required") and k not in x)
            if "attribute" in spec and "name" in spec and not (x.get("attribute") or x.get("name")):
                out.append(f"{i} 的 {where} 每项要有 name 或 attribute")
            if x.get("attribute") and members.get(x["attribute"]) not in ("attribute", "object", *(["state"] if i.startswith("tool.") else [])):
                out.append(f"{i} 的 {where} 指向的 {x['attribute']} 不是记录属性或引用关系")
            if where == "returns" and x.get("from") and x["from"] not in kinds and x["from"] not in members:
                out.append(f"{i} 的 {where} 来自的 {x['from']} 不存在")
            if x.get("when_check") is not None and not _typed("expr", x["when_check"], None):
                out.append(f"{i} 的 {where}.when_check 不是受限表达式")

    for i, kind, e in todo:
        node = m["nodes"][kind]
        fields = {**(m["common"] if "id" in node else {}), **node["fields"]}
        rels = [r for r in m["relations"] if kind in r["from"] and "at" in r]
        at = {}  # 键 -> 关系；写在 relations、maps 中的另查，写成嵌套节点的不查终点
        for r in rels:
            if r["at"] not in ("relations", "maps.yaml") and "、" not in r["at"]:
                at[r["at"]] = r
        nested = {k for k, sub in NESTED.items() if m["nodes"][sub].get("owner") == kind}
        allowed = set(fields) | set(at) | nested | set(node.get("when", {}))
        flat = {}
        for k, v in e.items():
            if k == "post" and isinstance(v, dict):
                flat.update({f"post.{x}": y for x, y in v.items()})
            else:
                flat[k] = v
        out += [f"{i} 多写了 {k}：{node['name']}没有这个字段" for k in flat if k not in allowed]

        def met(cond):
            """required_when：字段的取值，或关系的终点。"""
            for key, wanted in cond.items():
                if key in fields:
                    v = flat.get(key)
                else:
                    name, _, tail = key.partition(".")
                    r = next(x for x in rels if x["name"] == name)
                    v = next(iter(_list(flat.get(r["at"]))), None)
                    v = els.get(v, {}).get(tail) if tail and v is not None else v
                if v not in wanted:
                    return False
            return True

        for k, d in fields.items():
            v = flat.get(k)
            if k not in flat or v is None or v == "" or v == []:
                if (d.get("required") and (k not in flat or v is None or v == "")) or ("required_when" in d and met(d["required_when"])):
                    out.append(f"{i} 缺少 {k}")
                continue
            if not _typed(d["type"], v, d.get("enum")):
                out.append(f"{i} 的 {k} 应为{m['types'][d['type']]}，实为 {str(v)[:40]}")
            elif "item" in d:
                check_items(i, k, d["item"], v)
        for key, r in at.items():
            targets = _list(flat.get(key))
            low = 1 if "required_when" in r and met(r["required_when"]) else r["min"]
            if len(targets) < low or (r["max"] != "n" and len(targets) > r["max"]):
                out.append(f"{i} 的 {key}（{r['name']}）有 {len(targets)} 个，应为 {low}..{r['max']}")
            for t in targets:
                if key in nested:
                    continue
                if isinstance(t, dict):
                    main = TARGET_KEY.get(r["key"], "")
                    out += [f"{i} 的 {key} 多写了 {k}" for k in t if k != main and k not in r.get("fields", {})]
                    if t.get("when_check") is not None and not _typed("expr", t["when_check"], None):
                        out.append(f"{i} 的 {key} 的 when_check 不是受限表达式")
                    t = t.get(main)
                got = kind_of(t.replace("/", ".") if isinstance(t, str) and t not in kinds and t.partition("/")[0] not in kinds else
                              (t.partition("/")[0] if isinstance(t, str) and r["to"] == "any_ba" else t), i)
                if got is None:
                    out.append(f"{i} 的 {key}（{r['name']}）指向的 {t} 不存在")
                elif r["to"] != "any_ba" and got not in r["to"]:
                    out.append(f"{i} 的 {key}（{r['name']}）指向 {t}，它是{m['nodes'][got]['name']}，应为{'、'.join(m['nodes'][x]['name'] for x in r['to'])}")

    kinds_of_rel = {r["key"]: r for r in m["relations"] if r.get("at") == "relations"}
    rel_fields = {**m["common"], "from": {}, "to": {}, "kind": {}, "cardinality": {}}
    for r in data.get("relations") or []:
        i = r.get("id", "（没有编号的关系）")
        out += [f"{i} 多写了 {k}：对象关系没有这个字段" for k in r if k not in rel_fields]
        out += [f"{i} 缺少 {k}" for k, d in rel_fields.items() if (d.get("required") or not d) and not r.get(k)]
        spec = kinds_of_rel.get(r.get("kind"))
        if spec is None:
            out.append(f"{i} 的 kind 不合法：{r.get('kind')}")
            continue
        for side, allowed in (("from", spec["from"]), ("to", spec["to"])):
            if kinds.get(r.get(side)) not in allowed:
                out.append(f"{i} 的 {side} 指向 {r.get(side)}，{spec['name']}关系应指向{'、'.join(m['nodes'][x]['name'] for x in allowed)}")
    for x in data.get("maps") or []:
        out += [f"方案与逻辑工具的对应 {x.get('from')} 多写了 {k}" for k in x if k not in ("from", "to", "kind")]
        if kinds.get(x.get("from")) != "plan":
            out.append(f"方案与逻辑工具的对应：{x.get('from')} 不是方案")
    return out


def render(m: dict) -> str:
    nodes = m["nodes"]

    def names(xs):
        return "任意业务节点" if xs == "any_ba" else "、".join(nodes[x]["name"] for x in xs)

    def cell(text):
        return str(text).replace("|", "\\|")

    def label(v, e):
        name = e if isinstance(e, str) else e.get("name", v)
        return v if name == v else f"`{v}` {name}"

    def required(d):
        if "required_when" in d:
            return "；".join(f"`{f}` 为" + "、".join("空" if v is None else str(v) for v in vs) + "时"
                            for f, vs in d["required_when"].items())
        return "是" if d.get("required") else ""

    def field_rows(fields):
        for f, d in fields.items():
            kind = m["types"][d["type"]]
            if "enum" in d:
                kind += "：" + "、".join(label(v, e) for v, e in d["enum"].items())
            how = [d.get("how"), d.get("not_here") and "**不写在这里**：" + d["not_here"], d.get("when_empty") and "**不填**：" + d["when_empty"]]
            yield (f"| `{f}` | {kind} | {required(d)} | {cell(d['meaning'])} | {cell('<br>'.join(x for x in how if x))} | {cell(d['example'])} |")

    def field_table(fields):
        if not fields:
            return []
        rows = ["", "| 字段 | 类型 | 必填 | 含义 | 怎样写 | 例子 |", "|---|---|---|---|---|---|", *field_rows(fields)]
        for f, d in fields.items():
            if "item" in d:
                rows += ["", f"`{f}` 每项的组成：", "",
                         *(f"- `{k}`{'（必填）' if x.get('required') else ''}：{x['meaning']}。" for k, x in d["item"].items())]
            if "enum" in d:
                rows += ["", f"`{f}` 的取值：", "", *(f"- {label(v, e)}：{e['meaning']}。" for v, e in d["enum"].items())]
        return rows

    def relation_table(key):
        rs = [r for r in m["relations"] if key in r["from"]]
        if not rs:
            return []
        return ["", "从它出发的关系：", "", "| 关系 | 到 | 含义 | 容易混淆 | 例子 |", "|---|---|---|---|---|",
                *(f"| {r['name']} | {names(r['to'])} | {r['meaning']} | {r.get('not_here', '')} | {r['example']} |" for r in rs)]

    out = ["# 元模型：节点、字段和关系", "",
           "由 `model/metamodel.py` 从 [`model/metamodel.yaml`](../../../../model/metamodel.yaml) 生成，不手改。"
           "结构和理由见[语义模型架构](../../architecture/semantic-model.md)，书写约定见[编写约定](../../../../model/README.md)。", "",
           "## 1. 节点", "", "有编号前缀的节点共有的字段：", *field_table(m["common"])]
    for c, meaning in m["cells"].items():
        out += ["", f"### {c}：{meaning}"]
        for key, n in ((k, n) for k, n in nodes.items() if n["cell"] == c):
            facts = [SOURCE[n["source"]]]
            if n.get("id"):
                facts.append(f"编号前缀 `{n['id']}`" + "".join(f"，`{k}: {v}`" for k, v in n.get("when", {}).items()))
            if n.get("owner"):
                facts.append(f"属于{nodes[n['owner']]['name']}")
            out += ["", f"#### {n['name']}", "", "；".join(facts) + "。"]
            out += ["", f"- **定义**：{n['definition']}。", f"- **怎样判断**：{n['include_when']}。",
                    f"- **不包括**：{n['exclude']}。", f"- **例子**：{n['example']}。"]
            out += field_table(n["fields"]) + relation_table(key)
    groups: dict[str, list] = {"同一格内": [], "跨格": []}
    for r in m["relations"]:
        a = {nodes[x]["cell"] for x in r["from"]}
        b = a if r["to"] == "any_ba" else {nodes[x]["cell"] for x in r["to"]}
        groups["同一格内" if len(a | b) == 1 or r["key"] in ("then", "refers") else "跨格"].append(r)
    out += ["", "## 2. 关系总表", "", "数量指一个起点对应几个终点。“怎样得到”中的代码字体是起点节点在 YAML 中的键，其余为自动得到。"]
    for title, rs in groups.items():
        out += ["", f"### {title}", "", "| 从 | 关系 | 到 | 数量 | 怎样得到 | 说明 |", "|---|---|---|---|---|---|"]
        for r in rs:
            count = str(r["min"]) if r["min"] == r["max"] else f"{r['min']}..{r['max']}"
            how = "、".join(f"`{x}`" for x in r["at"].split("、")) if "at" in r else r["by"]
            extra = "；".join(filter(None, [r["meaning"], "；".join(f"`{k}` 为 {'、'.join(v)} 时必填" for k, v in r.get("required_when", {}).items()), "带字段：" + "，".join(f"{k}（{v}）" for k, v in r["fields"].items()) if "fields" in r else None]))
            out.append(f"| {names(r['from'])} | {r['name']} | {names(r['to'])} | {count} | {how} | {extra} |")
    out += ["", "## 3. 约束", "", *(f"{i}. {c}。" for i, c in enumerate(m["constraints"], 1)), ""]
    return "\n".join(out)


def main() -> None:
    m = yaml.safe_load(SRC.read_text(encoding="utf-8"))
    bad = problems(m)
    if bad:
        sys.exit("元模型有错误：\n" + "\n".join(bad))
    text = render(m)
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            sys.exit(f"{OUT.relative_to(ROOT)} 与元模型不一致，请运行 python3 model/metamodel.py")
        print("元模型表格与元模型一致")
        return
    OUT.write_text(text, encoding="utf-8")
    print(f"已生成 {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
