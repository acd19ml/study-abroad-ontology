"""从 BA-L1 生成状态转换表与 Mermaid 状态图（实现设计模块详细设计引用，Q-208）。

用法：
    python3 model/states.py          # 重新生成 docs/design/implementation/generated/states.md
    python3 model/states.py --check  # 只核对生成结果与仓库中的文件一致
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CTX = ROOT / "model/contexts/apply"
OUT = ROOT / "docs/design/implementation/generated/states.md"
# 发布 1 的业务活动之外的转换标为“不在发布 1”（与架构设计第 10 节一致）
NOT_R1 = {"act.apply.draft_ps": "发布 2", "act.apply.revise_ps": "发布 2"}


def load():
    objs = yaml.safe_load((CTX / "objects.yaml").read_text())["objects"]
    acts = yaml.safe_load((CTX / "activities.yaml").read_text())["activities"]
    return objs, {a["id"]: a for a in acts}


def render(objs, acts):
    out = ["# 状态机（BA-L1）", "",
           "> 本文件由 `python3 model/states.py` 从 BA-L1 生成，不手改。状态列存状态编号，合法转换由业务活动入口检查（实现设计第 1 节）。", ""]
    for o in objs:
        st = o.get("states")
        if not st:
            continue
        key_of = {v["name"]: v["key"] for v in st["values"]}
        out += [f"## {o['name']}（`{o['id']}`）", "",
                "状态：" + "、".join(f"{v['name']}（`{v['key']}`）" for v in st["values"]) + f"；初始：{st['initial']}。", ""]
        lines = ["stateDiagram-v2"]
        for v in st["values"]:
            lines.append(f"  state \"{v['name']}\" as {v['key']}")
        for t in st["transitions"]:
            a = acts[t["by"]]
            src = "[*]" if t["from"] is None else key_of[t["from"]]
            label = a["name"] + (f"（{NOT_R1[t['by']]}）" if t["by"] in NOT_R1 else "")
            if t.get("when"):
                label += f" [{t['when']}]"
            lines.append(f"  {src} --> {key_of[t['to']]} : {label}")
        out += ["```mermaid", *lines, "```", ""]
        out += ["| 从 | 到 | 业务活动 | 条件 | 出处 | 发布 |", "|---|---|---|---|---|---|"]
        for t in st["transitions"]:
            a = acts[t["by"]]
            out.append(f"| {t['from'] or '（新建）'} | {t['to']} | `{t['by']}` {a['name']} | {t.get('when', '—')} | "
                       f"{', '.join(t.get('refs', []))} | {NOT_R1.get(t['by'], '1')} |")
        out.append("")
        if st.get("description"):
            out += [f"说明：{st['description']}", ""]
    return "\n".join(out)


def main():
    text = render(*load())
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT.relative_to(ROOT)} 与模型不一致，请运行 python3 model/states.py")
            sys.exit(1)
        print("状态机与模型一致")
        return
    OUT.write_text(text)
    print(f"已生成 {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
