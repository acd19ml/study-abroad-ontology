"""按最新报告标准生成单文件 HTML。

用法：
  python standard_report.py --diff <diff.json> --old-db <旧库> --new-db <新库> \
      [--summary <summary.md>] [--out <report.html>] [--old-label <名>] [--new-label <名>]

步骤：
  1. report_build.py 从 diff.json + 两个库原始行重建逐字段差异，写 _diff_view_data.json；
  2. report_render.py 把载荷渲染成最终 report.html。
"""
import argparse
import os
import subprocess
import sys


def build_report(diff, old_db, new_db, summary, out, old_label=None, new_label=None):
    here = os.path.dirname(os.path.abspath(__file__))
    base = os.path.dirname(os.path.abspath(out))
    os.makedirs(base, exist_ok=True)
    old_label = old_label or os.path.basename(old_db)
    new_label = new_label or os.path.basename(new_db)

    env = {
        **os.environ,
        "MM_BASE": base,
        "MM_DIFF": os.path.abspath(diff),
        "MM_OLD_DB": os.path.abspath(old_db),
        "MM_NEW_DB": os.path.abspath(new_db),
    }
    subprocess.run([sys.executable, os.path.join(here, "report_build.py")], env=env, check=True)

    env.update({
        "MM_DATA": os.path.join(base, "_diff_view_data.json"),
        "MM_OUT": os.path.abspath(out),
        "MM_OLD_LABEL": old_label,
        "MM_NEW_LABEL": new_label,
    })
    if summary:
        env["MM_SUMMARY"] = os.path.abspath(summary)
    subprocess.run([sys.executable, os.path.join(here, "report_render.py")], env=env, check=True)
    return os.path.abspath(out)


def main() -> int:
    p = argparse.ArgumentParser(description="生成最新标准的差异报告")
    p.add_argument("--diff", required=True, help="artifact-diff 的 diff.json")
    p.add_argument("--old-db", required=True)
    p.add_argument("--new-db", required=True)
    p.add_argument("--summary", help="结论 summary.md")
    p.add_argument("--out", required=True, help="输出 report.html")
    p.add_argument("--old-label", help="旧库显示名，默认取文件名")
    p.add_argument("--new-label", help="新库显示名，默认取文件名")
    a = p.parse_args()
    out = build_report(a.diff, a.old_db, a.new_db, a.summary, a.out, a.old_label, a.new_label)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())