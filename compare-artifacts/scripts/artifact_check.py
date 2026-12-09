"""交付前的验收检查（compare.py artifact-check 的实现）。只用标准库。

只检查每次运行都可能不同、而且能由机器判断的项；页面固有的功能由脚本测试保证，页面在浏览器里的样子由 agent
按 references/browser-check.md 检查。读取输出目录里的固定文件：
  report.html  diff.json  diff.md  summary.md  mapping.json  pending.json  matches/forward-*.json  matches/reverse-*.json
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

MAX_BYTES = 30 * 1024 * 1024
SECTIONS = ["结论", "总览", "字段值变化统计", "字段值变化明细"]
MIN_CONCL, MAX_CONCL = 3, 6
SMALL = 10  # 小于这个数的整数不核对出处：多半是条目序号、类的个数这类自己数出来的数


def _cls(key: str) -> str:
    return str(key).split(":", 1)[0]


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _numbers(text: str) -> set[str]:
    """文字里的整数和百分数，去掉千分位逗号。"""
    return {m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?%?", text)}


def _conclusions(text: str) -> list[str]:
    """和报告的读法一致：非空、不以 # 开头的行各是一条结论。"""
    return [s.strip() for s in text.splitlines() if s.strip() and not s.strip().startswith("#")]


def check(out_dir: str) -> dict:
    d = Path(out_dir)
    checks = []

    def add(cid, name, ok, detail=""):
        checks.append({"id": cid, "name": name, "ok": bool(ok), "detail": detail})

    report = d / "report.html"
    diff, diff_md = _load(d / "diff.json"), (d / "diff.md")
    summary = (d / "summary.md").read_text(encoding="utf-8") if (d / "summary.md").is_file() else None
    mapping = _load(d / "mapping.json") or []
    pending = _load(d / "pending.json") or {}
    html = report.read_text(encoding="utf-8") if report.is_file() else ""

    # 1. 报告是单个自包含文件，体积在上限内
    if not html:
        add("report_file", "报告存在、自包含、体积 ≤30MB", False, "找不到 report.html")
    else:
        external = re.findall(r'<(?:script|link|img|iframe)[^>]+(?:src|href)=["\'](?:https?:)?//[^"\']+', html)
        size = report.stat().st_size
        add("report_file", "报告存在、自包含、体积 ≤30MB", not external and size <= MAX_BYTES,
            f"{size / 1024 / 1024:.1f} MB" + (f"；引用了外部资源 {len(external)} 处" if external else ""))

    # 2. 四个板块都在，内嵌数据能解析
    payload = None
    if html:
        m = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
        try:
            payload = json.loads(m.group(1).replace("<\\/", "</")) if m else None
        except ValueError:
            payload = None
        missing = [s for s in SECTIONS if not re.search(r"<h2[^>]*>\s*" + re.escape(s), html)]
        add("report_sections", "四个板块齐全、页面数据完整", not missing and payload is not None,
            ("缺少板块：" + "、".join(missing) if missing else "") + ("；内嵌数据无法解析" if payload is None else ""))

    # 3. 报告用的是这次的 diff.json
    if diff is None:
        add("report_uses_diff", "报告的数量与 diff.json 一致", False, "找不到 diff.json")
    elif payload is not None:
        keys = ("count_a", "count_b", "paired", "changed", "evidence_only", "only_a", "only_b")
        ta, tb = payload.get("totals") or {}, diff.get("totals") or {}
        bad = [f"{k}: 报告 {ta.get(k)} / diff {tb.get(k)}" for k in keys if ta.get(k) != tb.get(k)]
        add("report_uses_diff", "报告的数量与 diff.json 一致", not bad, "；".join(bad))

    # 4. diff.json 是带着对照文件重跑的结果
    if diff is not None and mapping:
        p = diff.get("pairing") or {}
        used = (p.get("by") or {}).get("mapping", 0) + p.get("related", 0)
        expect = len(mapping) - len(p.get("mapping_issues") or [])
        add("diff_has_mapping", "diff.json 用上了对照文件", used == expect,
            f"对照文件可用 {expect} 条，diff 里用上 {used} 条")

    # 5. 没有跨类对应
    cross = [f"{m['a']} → {m['b']}" for m in mapping if _cls(m.get("a")) != _cls(m.get("b"))]
    if payload is not None:
        cross += [f"{x.get('a')} → {x.get('b')}（报告）" for x in payload.get("pairs") or []
                  if x.get("a") and x.get("b") and _cls(x["a"]) != _cls(x["b"])]
    add("no_cross_class", "没有跨类对应", not cross, "；".join(cross[:5]))

    # 6. 结论条数和格式，且已写进报告
    if summary is None:
        add("summary_format", "结论 3–6 条纯文本，已写进报告", False, "找不到 summary.md")
    else:
        lines = _conclusions(summary)
        md = [s for s in summary.splitlines() if re.match(r"\s*(#|[-*+]\s|\||>)", s) or "**" in s or "`" in s]
        cards = html.count('class="ccard"')
        problems = []
        if not MIN_CONCL <= len(lines) <= MAX_CONCL:
            problems.append(f"{len(lines)} 条")
        if md:
            problems.append("有 Markdown 标记：" + md[0].strip()[:40])
        if html and cards != len(lines):
            problems.append(f"报告里有 {cards} 条，summary.md 有 {len(lines)} 条")
        add("summary_format", "结论 3–6 条纯文本，已写进报告", not problems, "；".join(problems))

        # 7. 结论里的数字都有出处
        sources = _numbers(diff_md.read_text(encoding="utf-8")) if diff_md.is_file() else set()
        kinds = Counter(m.get("kind") for m in mapping)
        confs = Counter(m.get("confidence") for m in mapping)
        sources |= {str(len(mapping))} | {str(v) for v in kinds.values()} | {str(v) for v in confs.values()}
        unknown = sorted(n for n in _numbers(summary)
                         if n not in sources and (n.endswith("%") or float(n) >= SMALL))
        add("summary_numbers", "结论里的数字都能在 diff.md 或 mapping.json 里找到", not unknown,
            ("找不到出处：" + "、".join(unknown[:10])) if unknown else "")

    # 8. 待判断的节点每条都判断过
    fw_keys = {x["key"] for x in pending.get("forward") or []}
    rv_keys = {x["key"] for x in pending.get("reverse") or []}
    if fw_keys or rv_keys:
        seen_fw, seen_rv = set(), set()
        for f in sorted((d / "matches").glob("forward-*.json")):
            seen_fw |= {x.get("b") for x in _load(f) or []}
        for f in sorted((d / "matches").glob("reverse-*.json")):
            seen_rv |= {x.get("a") for x in _load(f) or []}
        miss_fw, miss_rv = fw_keys - seen_fw, rv_keys - seen_rv
        add("matching_complete", "待判断的节点每条都判断过", not miss_fw and not miss_rv,
            f"正向漏 {len(miss_fw)} 条，反向漏 {len(miss_rv)} 条" if miss_fw or miss_rv else
            f"正向 {len(fw_keys)} 条、反向 {len(rv_keys)} 条")
        add("mapping_exists", "已生成对照文件", (d / "mapping.json").is_file(), "")

    return {"dir": str(d), "passed": all(c["ok"] for c in checks), "checks": checks}


# 未通过时回到 SKILL.md 的哪一步补做
STEP = {"report_file": 5, "report_sections": 5, "report_uses_diff": 5, "diff_has_mapping": 4,
        "no_cross_class": 3, "matching_complete": 3, "mapping_exists": 3, "summary_format": 4, "summary_numbers": 4}


def md(r: dict) -> str:
    L = [f"# 验收检查：{'全部通过' if r['passed'] else '有未通过的项'}", ""]
    L += [f"- {'通过' if c['ok'] else '未通过'}：{c['name']}" + (f"（{c['detail']}）" if c["detail"] else "")
          + ("" if c["ok"] else f"。回到第 {STEP[c['id']]} 步") for c in r["checks"]]
    return "\n".join(L) + "\n"
