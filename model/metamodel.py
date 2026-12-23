"""读取元模型 model/metamodel.yaml，核对它自身，并生成可读的表格 docs/design/generated/metamodel.md。

用法：
    python3 model/metamodel.py          # 重新生成
    python3 model/metamodel.py --check  # 只核对生成结果与仓库中的文件一致
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "model/metamodel.yaml"
OUT = ROOT / "docs/design/generated/metamodel.md"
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
    explained = {k for k, n in nodes.items() if "definition" in n}
    for k in explained:
        out += [f"节点 {k} 缺少说明 {x}" for x in ("include_when", "exclude", "example") if not nodes[k].get(x)]
    for owner, fields in [("common", m["common"]), *((k, nodes[k]["fields"]) for k in explained)]:
        for f, d in fields.items():
            needed = ["meaning", "example"] + ([] if d.get("required") else ["when_empty"])
            out += [f"{owner}.{f} 缺少说明 {x}" for x in needed if not d.get(x)]
            out += [f"{owner}.{f} 的取值 {v} 缺少说明" for v, e in d.get("enum", {}).items()
                    if not (isinstance(e, dict) and e.get("meaning"))]
    keys = [r["key"] for r in m["relations"]]
    out += [f"关系编号重复：{k}" for k in sorted({k for k in keys if keys.count(k) > 1})]
    for r in m["relations"]:
        ends = r["from"] + ([] if r["to"] == "any_ba" else r["to"])
        out += [f"关系 {r['key']} 指向未定义的节点 {x}" for x in ends if x not in nodes]
        if r["max"] != "n" and r["min"] > r["max"]:
            out.append(f"关系 {r['key']} 的数量不合法")
        if ("at" in r) == ("by" in r):
            out.append(f"关系 {r['key']} 应写明 at 或 by 之一")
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

    def field_rows(fields, explained):
        for f, d in fields.items():
            kind = m["types"][d["type"]]
            if "enum" in d:
                kind += "：" + "、".join(label(v, e) for v, e in d["enum"].items())
            if not explained:
                yield f"| `{f}` | {kind} | {required(d)} | {cell(d.get('note') or d.get('meaning', ''))} |"
                continue
            how = [d.get("how"), d.get("not_here") and "**不写在这里**：" + d["not_here"], d.get("when_empty") and "**不填**：" + d["when_empty"]]
            yield (f"| `{f}` | {kind} | {required(d)} | {cell(d['meaning'])} | {cell('<br>'.join(x for x in how if x))} | {cell(d['example'])} |")

    def field_table(fields, explained):
        if not fields:
            return []
        head = (["| 字段 | 类型 | 必填 | 含义 | 怎样写 | 例子 |", "|---|---|---|---|---|---|"] if explained
                else ["| 字段 | 类型 | 必填 | 说明 |", "|---|---|---|---|"])
        rows = ["", *head, *field_rows(fields, explained)]
        for f, d in fields.items():
            if explained and "enum" in d:
                rows += ["", f"`{f}` 的取值：", "", *(f"- {label(v, e)}：{e['meaning']}。" for v, e in d["enum"].items())]
        return rows

    def relation_table(key):
        rs = [r for r in m["relations"] if key in r["from"] and "meaning" in r]
        if not rs:
            return []
        return ["", "从它出发的关系：", "", "| 关系 | 到 | 含义 | 容易混淆 | 例子 |", "|---|---|---|---|---|",
                *(f"| {r['name']} | {names(r['to'])} | {r['meaning']} | {r.get('not_here', '')} | {r['example']} |" for r in rs)]

    out = ["# 元模型：节点、字段和关系", "",
           "由 `model/metamodel.py` 从 [`model/metamodel.yaml`](../../../model/metamodel.yaml) 生成，不手改。"
           "结构和理由见[语义模型架构](../architecture/semantic-model.md)，书写约定见[元模型标准](../../../model/README.md)。", "",
           "## 1. 节点", "", "业务节点共有的字段：", *field_table(m["common"], True)]
    for c, meaning in m["cells"].items():
        out += ["", f"### {c}：{meaning}"]
        for key, n in ((k, n) for k, n in nodes.items() if n["cell"] == c):
            facts = [SOURCE[n["source"]]]
            if n.get("id"):
                facts.append(f"编号前缀 `{n['id']}`" + "".join(f"，`{k}: {v}`" for k, v in n.get("when", {}).items()))
            if n.get("owner"):
                facts.append(f"属于{nodes[n['owner']]['name']}")
            out += ["", f"#### {n['name']}", "", "；".join(facts) + "。"]
            explained = "definition" in n
            if explained:
                out += ["", f"- **定义**：{n['definition']}。", f"- **怎样判断**：{n['include_when']}。",
                        f"- **不包括**：{n['exclude']}。", f"- **例子**：{n['example']}。"]
            out += field_table(n["fields"], explained)
            if explained:
                out += relation_table(key)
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
            extra = "；".join(filter(None, [r.get("note") or r.get("meaning"), "带字段：" + "，".join(f"{k}（{v}）" for k, v in r["fields"].items()) if "fields" in r else None]))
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
