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

    def field_rows(fields):
        for f, d in fields.items():
            kind = m["types"][d["type"]]
            if "enum" in d:
                kind += "：" + "、".join(k if k == v else f"`{k}` {v}" for k, v in d["enum"].items())
            yield f"| `{f}` | {kind} | {'是' if d.get('required') else ''} | {d.get('note', '')} |"

    head = ["| 字段 | 类型 | 必填 | 说明 |", "|---|---|---|---|"]
    out = ["# 元模型：节点、字段和关系", "",
           "由 `model/metamodel.py` 从 [`model/metamodel.yaml`](../../../model/metamodel.yaml) 生成，不手改。"
           "结构和理由见[语义模型架构](../architecture/semantic-model.md)，书写约定见[元模型标准](../../../model/README.md)。", "",
           "## 1. 节点", "", "业务节点共有的字段：", "", *head, *field_rows(m["common"])]
    for cell, meaning in m["cells"].items():
        out += ["", f"### {cell}：{meaning}"]
        for n in (n for n in nodes.values() if n["cell"] == cell):
            facts = [SOURCE[n["source"]]]
            if n.get("id"):
                facts.append(f"编号前缀 `{n['id']}`" + "".join(f"，`{k}: {v}`" for k, v in n.get("when", {}).items()))
            if n.get("owner"):
                facts.append(f"属于{nodes[n['owner']]['name']}")
            out += ["", f"**{n['name']}**（{'；'.join(facts)}）"]
            if n["fields"]:
                out += ["", *head, *field_rows(n["fields"])]
    groups: dict[str, list] = {"同一格内": [], "跨格": []}
    for r in m["relations"]:
        a = {nodes[x]["cell"] for x in r["from"]}
        b = a if r["to"] == "any_ba" else {nodes[x]["cell"] for x in r["to"]}
        groups["同一格内" if len(a | b) == 1 or r["key"] in ("then", "refers") else "跨格"].append(r)
    out += ["", "## 2. 关系", "", "数量指一个起点对应几个终点。“怎样得到”中的代码字体是起点节点在 YAML 中的键，其余为自动得到。"]
    for title, rs in groups.items():
        out += ["", f"### {title}", "", "| 从 | 关系 | 到 | 数量 | 怎样得到 | 说明 |", "|---|---|---|---|---|---|"]
        for r in rs:
            count = str(r["min"]) if r["min"] == r["max"] else f"{r['min']}..{r['max']}"
            how = "、".join(f"`{x}`" for x in r["at"].split("、")) if "at" in r else r["by"]
            extra = "；".join(filter(None, [r.get("note"), "带字段：" + "，".join(f"{k}（{v}）" for k, v in r["fields"].items()) if "fields" in r else None]))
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
