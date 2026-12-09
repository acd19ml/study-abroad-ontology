#!/usr/bin/env python3
"""compare-artifacts 技能自带的对比工具，只用标准库，不依赖其他技能。

子命令：
  artifact-diff    两个已挖掘的 db 产物对比：配对、逐节点差异、结构/关系/数量变化；--html 生成最新标准报告
  artifact-merge   合并模型两个方向的节点对应判断，写成 artifact-diff 的对照文件
  artifact-report  把已有 diff.json 按最新标准重新渲染成单文件 HTML
  artifact-check   交付前的验收检查；有未通过的项时退出码为 1

所有输出 JSON 到标准输出；--md 另写一份 Markdown 摘要。除 artifact-check 外，退出码恒为 0。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifact_diff  # noqa: E402  与命令同一目录，单独安装本技能时也能找到
import standard_report  # noqa: E402
import artifact_check  # noqa: E402


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def emit(result: dict, md_path: str | None, md_text: str | None) -> None:
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if md_path and md_text is not None:
        Path(md_path).write_text(md_text, encoding="utf-8")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows 管道的默认编码不是 UTF-8
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="compare.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("artifact-diff", help="无版本记录的两个 db 产物对比；纯描述，退出码恒为 0")
    sp.add_argument("db_a", help="旧库")
    sp.add_argument("db_b", help="新库")
    sp.add_argument("--node-table", help="节点表名；默认自动识别（有 class_code 和 code 列的表）")
    sp.add_argument("--rel-table", help="关系表名；默认自动识别（有 source_metagraph_id 和 target_metagraph_id 列的表）")
    sp.add_argument("--mapping", help="对照文件：节点的人工或模型对应关系")
    sp.add_argument("--summary", help="写进 HTML 报告开头的结论（纯文本或简单 Markdown）")
    sp.add_argument("--ignore", action="append", default=[], metavar="路径", help="不算差异的路径前缀，可重复")
    sp.add_argument("--html", help="写 HTML 报告到此路径")
    sp.add_argument("--pending", help="把没配上的节点及其候选写到此路径，供模型判断对应")
    sp.add_argument("--json", dest="json_out", help="完整结果写到此路径，不输出到标准输出")
    sp.add_argument("--md", help="另写一份 Markdown 摘要到此路径")
    for k, v in artifact_diff.DEFAULTS.items():
        sp.add_argument("--" + k.replace("_", "-"), type=type(v), help=f"默认 {v}")

    sp = sub.add_parser("artifact-merge", help="合并模型两个方向的节点对应判断，写成对照文件")
    sp.add_argument("--forward", required=True, action="append", help="正向判断（对新库节点）的 JSON 文件，可重复")
    sp.add_argument("--reverse", required=True, action="append", help="反向判断（对旧库节点）的 JSON 文件，可重复")
    sp.add_argument("--existing", help="已有的对照文件，条目原样保留")
    sp.add_argument("-o", "--out", required=True, help="写出的对照文件")

    sp = sub.add_parser("artifact-report", help="按最新标准把 diff.json 渲染成单文件 HTML")
    sp.add_argument("--diff", required=True, help="artifact-diff 生成的 diff.json")
    sp.add_argument("--old-db", required=True)
    sp.add_argument("--new-db", required=True)
    sp.add_argument("--summary", help="结论 summary.md")
    sp.add_argument("--out", required=True, help="输出 report.html")
    sp.add_argument("--old-label", help="旧库显示名")
    sp.add_argument("--new-label", help="新库显示名")

    sp = sub.add_parser("artifact-check", help="交付前的验收检查；有未通过的项时退出码为 1")
    sp.add_argument("dir", help="输出目录（含 report.html、diff.json、diff.md、summary.md 等）")
    sp.add_argument("--md", help="另写一份 Markdown 摘要到此路径")

    a = p.parse_args(argv)
    if a.cmd == "artifact-check":
        r = artifact_check.check(a.dir)
        emit(r, a.md, artifact_check.md(r))
        return 0 if r["passed"] else 1
    if a.cmd == "artifact-report":
        out = standard_report.build_report(a.diff, a.old_db, a.new_db, a.summary, a.out,
                                           a.old_label, a.new_label)
        print("wrote", out)
        return 0
    if a.cmd == "artifact-merge":
        fw = [x for f in a.forward for x in load_json(f)]
        rv = [x for f in a.reverse for x in load_json(f)]
        ex = artifact_diff.load_mapping(a.existing) if a.existing else []
        out = artifact_diff.merge_matches(fw, rv, ex)
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        c = Counter((m["kind"], m["confidence"]) for m in out[len(ex):])
        print(f"写出 {len(out)} 条（新增 {len(out) - len(ex)}）：" +
              "，".join(f"{k} {cf} {n}" for (k, cf), n in sorted(c.items())))
        return 0

    d = artifact_diff.artifact_diff(a.db_a, a.db_b, a.node_table, a.rel_table,
                                    artifact_diff.load_mapping(a.mapping) if a.mapping else None, a.ignore,
                                    **{k: getattr(a, k) for k in artifact_diff.DEFAULTS})
    lean = {**d, "matching": {"groups": d.get("matching", {}).get("groups", [])}} if "matching" in d else d
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(lean, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.pending:
        Path(a.pending).write_text(json.dumps(artifact_diff.pending(d), ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    if a.html:
        diff_path = Path(a.json_out) if a.json_out else Path(a.html + ".diff.json")
        if not a.json_out:
            diff_path.write_text(json.dumps(lean, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            standard_report.build_report(str(diff_path), a.db_a, a.db_b, a.summary, a.html,
                                         Path(a.db_a).stem, Path(a.db_b).stem)
        finally:
            if not a.json_out:
                Path(diff_path).unlink(missing_ok=True)
    if a.md:
        Path(a.md).write_text(artifact_diff.md(d), encoding="utf-8")
    if not a.json_out:
        emit(d, None, None)
    return 0


if __name__ == "__main__":
    sys.exit(main())