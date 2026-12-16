# -*- coding: utf-8 -*-
"""把 _diff_view_data.json 渲染成最终单文件报告。

环境变量：
  MM_BASE      输出目录
  MM_DATA      数据载荷（默认 <MM_BASE>/_diff_view_data.json）
  MM_SUMMARY   结论文件（默认 <MM_BASE>/summary.md）
  MM_OUT       输出 HTML（默认 <MM_BASE>/report.html）
  MM_OLD_LABEL / MM_NEW_LABEL  两侧显示名
"""
import json, os, re

BASE = os.environ["MM_BASE"]
raw = open(os.environ.get("MM_DATA") or os.path.join(BASE, "_diff_view_data.json"), encoding="utf-8").read()
data = raw.replace("</", "<\\/")
out = os.environ.get("MM_OUT") or os.path.join(BASE, "report.html")
payload = json.loads(raw)
OLD_LABEL = os.environ.get("MM_OLD_LABEL", "旧库")
NEW_LABEL = os.environ.get("MM_NEW_LABEL", "新库")

# 结论：读 summary.md，去掉标题行
concl = []
summary_path = os.environ.get("MM_SUMMARY") or os.path.join(BASE, "summary.md")
for line in open(summary_path, encoding="utf-8").read().splitlines() if os.path.exists(summary_path) else []:
    s = line.strip()
    if not s or s.startswith("#"):
        continue
    concl.append(s)

esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def concl_cards():
    jumps = [("#overview-sec", "查看总览"), ("#struct-sec", "查看字段值变化统计"),
             ("#struct-sec", "查看字段值变化统计"), ("#nodes-sec", "查看字段值变化明细"),
             ("#overview-sec", "查看总览")]
    cards = []
    for i, line in enumerate(concl, 1):
        m = re.match(r"^(\d+)[.、]\s*(.*)$", line)
        num = m.group(1) if m else str(i)
        rest = m.group(2) if m else line
        title, body = rest.split("：", 1) if "：" in rest else ("要点", rest)
        parts = [p.strip() for p in re.split(r"[；。]", body) if p.strip()]
        lis = "".join("<li>%s</li>" % esc(p) for p in parts)
        jump = jumps[(int(num) - 1) % len(jumps)] if str(num).isdigit() else jumps[-1]
        cards.append(
            '<div class="ccard"><div class="ch"><span class="no">%s</span>'
            '<span class="ct">%s</span></div><ul>%s</ul>'
            '<div class="jump"><a href="%s">%s</a></div></div>'
            % (esc(num.zfill(2)), esc(title), lis, jump[0], esc(jump[1])))
    return '<div class="conclgrid">' + "".join(cards) + "</div>"


def pct(v):
    return "—" if v is None else "%d%%" % round(v * 100)


def caliber_note():
    t = payload.get("totals") or {}
    pairs = payload.get("pairs") or []
    rel_links = sum(1 for p in pairs if p.get("kind") == "related")
    same = t.get("by_mapping", 0)
    structural = t.get("paired", 0) - same
    s_changed = t.get("changed", 0) - same
    evidence = t.get("evidence_only", 0)
    unchanged = t.get("unchanged", 0)
    rel = t.get("related_a", 0) + t.get("related_b", 0)
    return ('<div class="note">'
            '<b>业务键同一节点</b>：业务键相同或 code 规范化后相同，共 %d 个；逐字段比较后，'
            '内容变化 %d、仅证据变化 %d、无变化 %d（无变化节点不进明细）。<br>'
            '<b>模型判断为同一节点</b> %d 条：仍逐字段比较。'
            '<b>模型判断为不同节点但对应</b> %d 条，涉及旧库 %d 个、新库 %d 个节点。<br>'
            '明细按“来源 × 状态”组合筛选，节点只落一类：业务键同一节点·内容变化 %d、业务键同一节点·仅证据 %d、'
            '模型判断为同一节点 %d、模型判断为不同节点但对应 %d 个节点、仅旧库 %d、仅新库 %d，合计 %d。'
            '图里的“模型判断为不同节点但对应”按节点数，不是 %d 条对应。'
            '置信度筛选按节点汇总：一个节点有多条对应时，全部高=两次一致，全部低=只有一侧，不一致=混合。'
            '</div>'
            % (structural, s_changed, evidence, unchanged, same, rel_links,
               t.get("related_a", 0), t.get("related_b", 0), s_changed, evidence, same, rel,
               t.get("only_a", 0), t.get("only_b", 0),
               s_changed + evidence + same + rel + t.get("only_a", 0) + t.get("only_b", 0),
               rel_links))


def kpi_html():
    t = payload.get("totals") or {}
    pairs = payload.get("pairs") or []
    same = t.get("by_mapping", 0)
    rel_links = sum(1 for p in pairs if p.get("kind") == "related")
    structural = t.get("paired", 0) - same
    s_changed = t.get("changed", 0) - same
    items = [
        ("旧库节点", t.get("count_a", 0), "old"),
        ("新库节点", t.get("count_b", 0), "new"),
        ("业务键同一节点", structural, "paired"),
        ("模型判断为同一节点", same, "same"),
        ("模型判断为不同节点但对应（条）", rel_links, "rel"),
        ("业务键同一节点·内容变化", s_changed, "content"),
        ("业务键同一节点·仅证据", t.get("evidence_only", 0), "evid"),
        ("仅旧库", t.get("only_a", 0), "onlya"),
        ("仅新库", t.get("only_b", 0), "onlyb"),
    ]
    return '<div class="kpis">' + "".join(
        '<div class="kpi %s"><div class="kv">%d</div><div class="kl">%s</div></div>' % (k, v, esc(l))
        for l, v, k in items) + "</div>"


def ov_html():
    sums = payload["summary"]
    scope_cls = {x["class"] for x in (payload.get("scope") or [])}
    sums = sorted(sums, key=lambda s: (0 if s["cls"] in scope_cls else 1,
                                      -(s.get("changed", 0) + s.get("evidence_only", 0)),
                                      s["cls"]))
    tot = payload.get("totals") or {}
    kpi = kpi_html()

    # 差异构成表
    rows2 = []
    for s in sums:
        scope_tag = " <span class=\"tag warn\">口径变化</span>" if s["cls"] in scope_cls else ""
        delta = s["delta"]
        dcls = "pos" if delta > 0 else ("neg" if delta < 0 else "muted")
        dtext = "%+d" % delta if delta else "0"
        rel = "%d / %d" % (s["rel_a"], s["rel_b"]) if (s["rel_a"] or s["rel_b"]) else "—"
        changed = s.get("changed", 0) + s.get("evidence_only", 0)
        rows2.append(
            "<tr class='ovrow' data-c='%s'><td><b>%s</b>%s</td>" % (esc(s["cls"]), esc(s["cls"]), scope_tag) +
            "<td class='n'>%d</td><td class='n'>%d</td><td class='n %s'>%s</td>"
            "<td class='n'>%d</td><td class='n'>%d</td><td class='n'>%d</td><td class='n'>%d</td>"
            "<td class='n'>%s</td></tr>"
            % (s["old"], s["new"], dcls, dtext, s["paired"], changed, s["only_a"], s["only_b"], rel))
    t = payload.get("totals") or {}
    tdelta = t.get("delta", 0)
    tdcls = "pos" if tdelta > 0 else ("neg" if tdelta < 0 else "muted")
    tdtext = "%+d" % tdelta if tdelta else "0"
    table = ("<div class='tablewrap'><table class='ov' id='diffcomp'><thead><tr>"
             "<th>类</th><th class='n'>旧库</th><th class='n'>新库</th><th class='n'>增减</th>"
             "<th class='n'>同一节点</th><th class='n'>实质有变化</th>"
             "<th class='n'>仅在旧</th><th class='n'>仅在新</th><th class='n'>关联 旧/新</th>"
             "</tr></thead><tbody>" + "".join(rows2) +
             "</tbody><tfoot><tr><th>合计</th>"
             "<td class='n'>%d</td><td class='n'>%d</td><td class='n %s'>%s</td>"
             "<td class='n'>%d</td><td class='n'>%d</td><td class='n'>%d</td><td class='n'>%d</td>"
             "<td class='n'>%d / %d</td></tr></tfoot></table></div>"
             % (t.get("count_a", 0), t.get("count_b", 0), tdcls, tdtext,
                t.get("paired", 0), t.get("changed", 0) + t.get("evidence_only", 0),
                t.get("only_a", 0), t.get("only_b", 0),
                t.get("related_a", 0), t.get("related_b", 0)))
    # 逐类卡片（替代宽表）
    mx = max([max(s["old"], s["new"]) for s in sums] + [1])
    cards = []
    for s in sums:
        delta = s["delta"]
        dcls = "pos" if delta > 0 else ("neg" if delta < 0 else "muted")
        rel = "%d/%d" % (s["rel_a"], s["rel_b"]) if (s["rel_a"] or s["rel_b"]) else "—"
        struct = s["paired"] - s.get("by_mapping", 0)
        same = s.get("by_mapping", 0)
        same_chip = '<span class="s-same">模型判断为同一节点 %d</span>' % same if same else ''
        content = max(s.get("changed", 0) - same, 0)
        evidence = s.get("evidence_only", 0)
        cards.append(
            '<article class="cc ovrow" data-c="%s">'
            '<div class="cch"><b>%s</b><span class="cd %s">%+d</span></div>'
            '<div class="ccnum">旧 %d → 新 %d · 业务键同一节点 %d</div>'
            '<div class="ccbars">'
            '<span class="ccbar"><i class="ccfill old" style="width:%.1f%%"></i></span>'
            '<span class="ccbar"><i class="ccfill new" style="width:%.1f%%"></i></span>'
            '</div>'
            '<div class="ccstats"><span class="s-chg">内容变化 %d</span><span class="s-evid">仅证据 %d</span>%s'
            '<span class="s-onlya">仅旧 %d</span><span class="s-onlyb">仅新 %d</span>'
            '<span class="s-rel">模型判断为不同节点但对应 %s</span></div>'
            '</article>' % (esc(s["cls"]), esc(s["cls"]), dcls, delta, s["old"], s["new"], struct,
                            s["old"] / mx * 100, s["new"] / mx * 100, content, evidence, same_chip,
                            s["only_a"], s["only_b"], rel))

    return (kpi +
            '<h3 id="diffcomp-sec">差异构成</h3>'
            '<p class="muted">同一节点 = 业务键/规范化相同 + 模型判断为同一节点；实质有变化 = 内容变化 + 仅证据变化；关联旧/新 = 模型判断为不同节点但对应的节点数，不是对应的条数。增减是库里节点数之差，不等于删除/新增业务对象；标“口径变化”的类，两边的 code 几乎对不上。</p>'
            + table +
            '<details class="ovblock"><summary><b>分类明细</b> <span class="muted">%d 类（点类卡片筛字段和节点）</span></summary>'
            '<div class="clsgrid">' % len(cards) + "".join(cards) + '</div></details>')


def scope_html():
    if not payload.get("scope"):
        return ""
    items = []
    for x in payload["scope"]:
        sa = "、".join("「%s」%d 条" % (k, v) for k, v in (x.get("source_types_a") or {}).items())
        sb = "、".join("「%s」%d 条" % (k, v) for k, v in (x.get("source_types_b") or {}).items())
        items.append("<li><b>%s</b>：旧 %d、新 %d，业务键同一节点 %d；证据来源 %s → %s；模型判断为不同节点但对应 %d 条。</li>" % (
            esc(x["class"]), x["count_a"], x["count_b"], x["paired"], sa or "无", sb or "无", x.get("related_links", 0)))
    return ("<div class='note scopeblock' id='scope-sec'><b>口径提醒</b>：这些类两边 code 几乎对不上，很可能是换了一种东西来挖，不是同一批节点改了内容。"
            "<ul>" + "".join(items) + "</ul></div>")


def path_struct_html():
    blocks = []
    for s in payload["summary"]:
        if not s.get("struct"):
            continue
        rows = "".join(
            "<tr class='structrow' data-p='%s' data-c='%s'><td><code>%s</code></td><td class='n'>%s</td><td class='n'>%s</td><td class='nowrap'>%s</td></tr>" % (
                esc(r["path"]), esc(s["cls"]), esc(r["path"]), pct(r.get("fill_a")), pct(r.get("fill_b")),
                "新库没有" if r["status"] == "only_a" else "新库新增")
            for r in s["struct"])
        added = s.get("struct_counts", {}).get("only_b", 0)
        removed = s.get("struct_counts", {}).get("only_a", 0)
        shown = len(s["struct"])
        blocks.append("<details><summary><b>%s</b> <span class='muted'>新库新增 %d 项 · 新库没有 %d 项（下表列 %d 条）</span></summary>"
                      "<div class='tablewrap'><table><thead><tr><th>字段路径</th><th class='n'>旧库填充率</th><th class='n'>新库填充率</th>"
                      "<th>状态</th></tr></thead><tbody>%s</tbody></table></div></details>" % (esc(s["cls"]), added, removed, shown, rows))
    return ("<h3 id='structpaths-sec'>路径增删与填充率</h3>"
            "<p class='muted'>回答“哪些字段路径新增/消失/填充率变了”，不比较具体值。点一行，字段值变化明细会按该路径筛选。</p>"
            + "".join(blocks))


def struct_html():
    return ("<section class='card' id='struct-sec'><h2>字段值变化统计 <span id='ranktitle' class='muted'></span></h2>"
            "<h3 id='rank-sec'>值变化排行</h3>"
            "<div class='bar' id='chips'></div>"
            "<p class='muted'>回答“同一个字段在多少节点上值变了”。节点数是节点数，不是变化次数；示例只取第一个节点。点一行，字段值变化明细会按该路径筛选。</p>"
            "<div class='tablewrap'><table><thead><tr><th style='width:44%'>字段路径</th><th class='n'>节点数</th><th>旧库值示例</th><th>新库值示例</th></tr></thead><tbody id='rank'></tbody></table></div>"
            "</section>")


HTML = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>差异报告：__OLD_LABEL__ → __NEW_LABEL__</title>
<style>
:root{--bg:#f5f1e8;--fg:#23201b;--muted:#6f675b;--line:#e2d9c9;--card:#fffdf9;--add:#e5f2e9;--add-fg:#1b6a3c;--del:#fbe8e5;--del-fg:#a33520;--chg:#fff3da;--accent:#a4492c;--oldbg:#fdf4ee;--oldline:#e8cdbd;--newbg:#f1f8f3;--newline:#cfe3d6}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.72 "Segoe UI","Microsoft YaHei UI","PingFang SC","Noto Sans SC",sans-serif}
main{max-width:none;margin:0;padding:0;min-width:0}
.shell{max-width:1520px;margin:0 auto;padding:28px 24px 60px;display:grid;grid-template-columns:minmax(0,1fr) 210px;gap:28px;align-items:start}
.toc{position:sticky;top:16px;align-self:start;max-height:calc(100vh - 32px);overflow:auto;font-size:12.5px;line-height:1.55;border-left:1px solid var(--line);padding:2px 6px 2px 14px;scrollbar-width:thin}
.toc a{display:block;color:var(--muted);text-decoration:none;padding:2px 0;border-radius:4px}
.toc>a:not(.sub){font-weight:600;color:#4b453d}
.toc a:hover{color:var(--accent)}
.toc a.sub{padding-left:10px;font-size:12px}
.toc a.active{color:var(--accent);font-weight:600;background:#faf1e8}
.toc a.top{margin-top:8px;font-size:11.5px}
.toc .toctitle{font-weight:600;color:var(--fg);margin-bottom:6px;font-size:12px}
@media(max-width:1100px){.shell{grid-template-columns:1fr}.toc{order:-1;position:static;max-height:none;overflow:visible;border-left:0;border-bottom:1px solid var(--line);padding:0 0 10px;display:flex;flex-wrap:wrap;gap:2px 12px}.toc .toctitle{width:100%}.toc a.sub{padding-left:0;font-size:12px}}
h1{font:600 27px/1.3 Georgia,"Noto Serif SC","Source Han Serif SC","Songti SC",SimSun,serif;margin:0 0 6px;letter-spacing:.3px}
h2{font:600 18px/1.4 Georgia,"Noto Serif SC","Songti SC",SimSun,serif;margin:0 0 10px}
h3{font-size:14px;margin:16px 0 6px}
.sub{color:var(--muted);margin-bottom:18px;font-size:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:16px 0;box-shadow:0 1px 0 rgba(120,100,70,.04)}
.muted{color:var(--muted)}
code{font:12.5px/1.55 "Cascadia Code",Consolas,"Courier New",monospace;background:#efe8da;border-radius:4px;padding:1px 5px;word-break:break-all}
h1,h2,h3{scroll-margin-top:16px}
.node table{table-layout:fixed}
.node table th:first-child,.node table td:first-child{width:40%}
a{color:var(--accent)}
.note{border:1px solid var(--line);border-left:4px solid var(--accent);background:#fffdf7;border-radius:6px;padding:9px 12px;font-size:12.5px;line-height:1.7;color:#4b453d;margin:6px 0 12px}
.note b{color:var(--accent)}
.kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:10px 0 16px}
.kpi{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:#fff}
.kpi .kv{font-size:22px;font-weight:600;line-height:1.2}
.kpi .kl{font-size:12px;color:var(--muted);margin-top:2px}
.kpi.old .kv{color:#93502f}.kpi.new .kv{color:#356b4b}.kpi.chg .kv{color:#59409c}
.kpi.same .kv{color:#2a4f7d}.kpi.rel .kv{color:#6b4ea8}
.kpi.content .kv{color:#6b4ea8}.kpi.evid .kv{color:#5c554b}
.kpi.onlya .kv{color:var(--del-fg)}.kpi.onlyb .kv{color:var(--add-fg)}
.chartgrid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:10px 0 16px}
.chartcard{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#fff}
.chartcard h3{margin:0 0 6px}
.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:12px;color:var(--muted);margin-bottom:8px}
.legend span{display:inline-flex;align-items:center;gap:5px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px}
.sw.old{background:#d9a07f}.sw.new{background:#7fb08e}.sw.chg{background:#8f7bd6}
.sw.paired{background:#7f9fc0}.sw.unchanged{background:#9b958b}
.sw.content{background:#8f7bd6}.sw.evid{background:#7d8fa5}
.sw.same{background:#4f8fc0}
.sw.onlya{background:#e08a7a}.sw.onlyb{background:#7cc09a}.sw.rel{background:#c4b3e8}
.sw.kept{background:#8fb6d9}.sw.removed{background:#e08a7a}.sw.gone{background:#b8b2a7}.sw.added{background:#7cc09a}
.crow{display:grid;grid-template-columns:150px minmax(260px,1fr);gap:10px;align-items:center;margin:6px 0;font-size:12px;cursor:pointer}
.crow:hover{background:#faf5ea}
.clbl{width:auto;flex:none;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--muted)}
@media(max-width:900px){.crow{grid-template-columns:1fr}.clbl{text-align:left}}
.cbars{flex:1;display:flex;flex-direction:column;gap:2px}
.cbars2{flex:1;display:flex;flex-direction:column;gap:3px}
.barline{display:flex;align-items:center;gap:6px}
.sidelbl{width:18px;flex:none;font-size:11px;color:var(--muted);text-align:right}
.barline .cstack{height:11px}
.cbar{position:relative;height:11px;background:#f3eee4;border-radius:2px}
.cfill{display:block;height:100%;border-radius:2px}
.cfill.old{background:#d9a07f}.cfill.new{background:#7fb08e}
.cnum{position:absolute;right:4px;top:-2px;font-size:10.5px;color:#5c554b}
.cstack{flex:1;display:flex;height:14px;border-radius:2px;overflow:hidden;background:#f3eee4}
.seg{display:block;height:100%}
.seg.chg{background:#8f7bd6}.seg.content{background:#8f7bd6}.seg.evid{background:#7d8fa5}.seg.same{background:#4f8fc0}.seg.paired{background:#7f9fc0}.seg.unchanged{background:#9b958b}.seg.onlya{background:#e08a7a}.seg.onlyb{background:#7cc09a}.seg.rel{background:#c4b3e8}
.ctot{width:48px;flex:none;text-align:right;color:var(--muted)}
.ovtable>summary{cursor:pointer;font-size:12.5px;color:var(--muted);margin:4px 0}
.clsgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:10px;margin:8px 0 4px}
.cc{border:1px solid var(--line);border-radius:10px;background:#fff;padding:10px 12px;cursor:pointer}
.cc:hover{background:#faf5ea}
.cch{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.cch b{font-size:14px}
.cd{font:600 12px/1 "Cascadia Code",Consolas,monospace}
.cd.pos{color:var(--del-fg)}.cd.neg{color:var(--add-fg)}
.ccnum{font-size:12px;color:var(--muted);margin:2px 0 5px}
.ccbars{display:flex;flex-direction:column;gap:2px;margin:2px 0 6px}
.ccbar{height:6px;background:#f3eee4;border-radius:2px}
.ccfill{display:block;height:100%;border-radius:2px}
.ccfill.old{background:#d9a07f}.ccfill.new{background:#7fb08e}
.ccstats{display:flex;flex-wrap:wrap;gap:5px}
.ccstats span{font-size:11px;border:1px solid var(--line);border-radius:999px;padding:1px 7px;background:#faf7f0;white-space:nowrap}
.ccstats .s-chg{background:#efe9fb;color:#59409c;border-color:#d9cff2}
.ccstats .s-evid{background:#eef1f5;color:#4d5b6b;border-color:#d8dfe8}
.ccstats .s-olda{background:#fbe8e5;color:var(--del-fg)}
.ccstats .s-onlyb{background:#e5f2e9;color:var(--add-fg)}
.ccstats .s-same{background:#e7f1fb;color:#2a4f7d;border-color:#cfe0f5}
.ccstats .s-rel{background:#f0ecfa;color:#59409c;border-color:#ddd2f2}
.relgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:10px;margin:8px 0}
.relcard{border:1px solid var(--line);border-radius:10px;background:#fff;padding:9px 12px}
.relh{font-size:13.5px;font-weight:600;margin-bottom:3px}
.relmeta{font-size:12px;color:var(--muted);margin-bottom:5px}
.relstats{display:flex;flex-wrap:wrap;gap:5px}
.relstats span{font-size:11px;border:1px solid var(--line);border-radius:999px;padding:1px 7px;background:#faf7f0}
.relstats .s-add{background:#e5f2e9;color:var(--add-fg)}
.relstats .s-kept{background:#e7f1fb;color:#2a4f7d}
.relstats .s-chg{background:#efe9fb;color:#59409c}
.relstats .s-removed{background:#fbe8e5;color:var(--del-fg)}
.relstats .s-gone{background:#f1efe9;color:var(--muted)}
.fillrow{display:grid;grid-template-columns:minmax(180px,1fr) 220px 74px;gap:8px;align-items:center;font-size:12px;margin:5px 0}
.fillrow code{min-width:0;word-break:break-all}
.fillbars{display:flex;flex-direction:column;gap:2px}
.fillbar{height:6px;background:#f3eee4;border-radius:2px}
.fillfill{display:block;height:100%;border-radius:2px;background:#7fb08e}
.fillfill.a{background:#d9a07f}
.nav{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:10px 0 4px}
.viewtoggle{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.viewtoggle button{border:0;background:#fff;padding:4px 10px;font:inherit;font-size:12.5px;cursor:pointer}
.viewtoggle button.on{background:var(--accent);color:#fff}
.viewtoggle button:disabled{opacity:.45;cursor:default}
.fieldchip{display:inline-flex;align-items:center;gap:4px;border:1px solid #d9cff2;background:#f0ecfa;color:#59409c;border-radius:999px;padding:2px 10px;font-size:12px}
.fieldchip button{border:0;background:none;color:#59409c;cursor:pointer;font-size:14px;line-height:1}
#rank tbody tr.rankrow{cursor:pointer}
#rank tbody tr.rankrow:hover{background:#faf5ea}
.structrow{cursor:pointer}
.structrow:hover{background:#faf5ea}
.nowrap{white-space:nowrap}
.ccard .jump{margin-top:8px;font-size:12.5px}
.seg.kept{background:#8fb6d9}.seg.removed{background:#e08a7a}.seg.gone{background:#b8b2a7}.seg.added{background:#7cc09a}
.relsum{margin:8px 0 14px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:#fff}
.relsum .row{display:flex;align-items:center;gap:10px;margin:6px 0}
.relsum .lbl{width:150px;flex:none;font-size:12.5px;color:var(--muted);text-align:right}
.relsum .ctot{width:70px;flex:none;text-align:right;font-size:12px;color:var(--muted)}
.ovblock>summary{cursor:pointer;font-size:13px;color:var(--muted);margin:8px 0 4px}
.tablewrap{overflow-x:auto;margin:8px 0}
#diffcomp{font-size:12.5px;min-width:980px}
#diffcomp tbody tr{cursor:pointer}
#diffcomp tbody tr:hover{background:#faf5ea}
#diffcomp tfoot td,#diffcomp tfoot th{font-weight:600;background:#faf6ec}
.scopeblock{margin-top:14px}.scopeblock ul{margin:6px 0 0;padding-left:18px}
.nav button{padding:4px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;cursor:pointer}
.nav button:disabled{opacity:.45;cursor:default}
.nav input{width:64px;padding:4px 6px;border:1px solid var(--line);border-radius:6px}
@media(max-width:900px){.chartgrid{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(3,1fr)}}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
.chip{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line);background:#fff;border-radius:999px;padding:4px 13px;cursor:pointer;font-size:13px}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.chip.on .c{color:#fff;opacity:.85}.chip .c{color:var(--muted);font-variant-numeric:tabular-nums}
input[type=search],select{padding:6px 11px;border:1px solid var(--line);border-radius:8px;background:#fff;font:inherit;font-size:13.5px}
input[type=search]{min-width:250px}
label{font-size:13.5px;color:var(--muted);display:inline-flex;gap:5px;align-items:center}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{border-bottom:1px solid var(--line);padding:7px 9px;text-align:left;vertical-align:top}
thead th{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600}
th.n,td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.v{word-break:break-all;font-size:13px}
td.pos{color:var(--del-fg)}td.neg{color:var(--add-fg)}
table.ov tbody tr{cursor:pointer}table.ov tbody tr:hover{background:#faf5ea}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11.5px;border:1px solid var(--line);background:#f3ede1;margin-right:5px;white-space:nowrap}
.tag.changed{background:var(--chg)}.tag.only_a{background:var(--del);color:var(--del-fg)}
.tag.only_b{background:var(--add);color:var(--add-fg)}.tag.related{background:#ece6f9;color:#59409c}
.tag.same{background:#e7f1fb;color:#2a4f7d}.tag.conf{background:#fff;border-color:#d8cdb8}
.tag.model_same{background:#e7f1fb;color:#2a4f7d}
.node{border:1px solid var(--line);border-radius:12px;background:var(--card);margin:12px 0;overflow:hidden}
.node.model_same{border-left:4px solid #4f8fc0}
.node.model_rel{border-left:4px solid #c4b3e8}
.node.modelcard .hd .tag.conf{margin-left:6px}
.node>.hd{padding:10px 14px;background:#faf6ec;border-bottom:1px solid var(--line)}
.node .body{padding:6px 14px 12px}
.ins{background:var(--add);color:var(--add-fg);border-radius:2px}
.del{background:var(--del);color:var(--del-fg);border-radius:2px}
.cnt{color:var(--accent);font-size:12px;margin-left:4px}
.why{font-size:12.5px;color:var(--muted);margin:8px 0 0;line-height:1.6}
details>summary{cursor:pointer}
details.card>summary{list-style:none;display:flex;justify-content:space-between;align-items:center;gap:12px}
details.card>summary::-webkit-details-marker{display:none}
details.card>summary::marker{content:""}
details.card>summary h2{margin:0}
.foldhint{font-size:12px;color:var(--muted);white-space:nowrap}
.foldhint::after{content:"点击展开 ▾"}
details[open]>summary .foldhint::after{content:"点击收起 ▴"}
.sectools{display:flex;justify-content:flex-end;gap:8px;margin:2px 0 8px}
.sectools button{padding:4px 12px;border:1px solid var(--line);background:#fff;border-radius:8px;cursor:pointer;font:inherit;font-size:12.5px;color:var(--fg)}
.foot{color:var(--muted);font-size:12px;margin-top:24px}
.pair{border:1px solid var(--line);border-radius:12px;background:var(--card);margin:10px 0;padding:12px 14px}
.pair .row{display:grid;grid-template-columns:1fr 96px 1fr;gap:12px;align-items:stretch}
.side{border:1px solid var(--line);border-radius:9px;padding:9px 11px;min-width:0}
.side.old{background:var(--oldbg);border-color:var(--oldline)}
.side.new{background:var(--newbg);border-color:var(--newline)}
.side .lbl{font-size:11px;letter-spacing:.1em;color:var(--muted);text-transform:uppercase}
.side .k{font:12px/1.5 "Cascadia Code",Consolas,monospace;color:#93502f;margin-top:3px;word-break:break-all}
.side.new .k{color:#356b4b}
.side .nm{font-weight:600;margin-top:2px;font-size:14px}
.side .ds{color:var(--muted);font-size:12.5px;margin-top:4px;max-height:5.2em;overflow:hidden}
.mid{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:6px;text-align:center}
.arrow{font-size:22px;color:var(--accent);line-height:1}
.empty{border:1px dashed var(--line);border-radius:9px;padding:10px;color:var(--muted);font-size:12.5px;text-align:center}
ol.concl{margin:0;padding-left:22px}ol.concl li{margin:6px 0}
.conclgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.ccard{border:1px solid var(--line);border-radius:10px;background:#fff;padding:12px 14px}
.ccard .ch{display:flex;gap:8px;align-items:baseline;margin-bottom:6px}
.ccard .no{font:600 11px/1 "Cascadia Code",Consolas,monospace;color:var(--accent);letter-spacing:.08em}
.ccard .ct{font-weight:600;font-size:14.5px}
.ccard ul{margin:0;padding-left:18px;font-size:13.5px;line-height:1.65}
.ccard li{margin:3px 0}
@media(max-width:900px){.conclgrid{grid-template-columns:1fr}}
@media(max-width:760px){.pair .row{grid-template-columns:1fr}.mid{flex-direction:row}.arrow{transform:rotate(90deg)}td.v{max-width:46vw}}
</style></head><body id="top"><div class="shell"><main>
<h1>差异报告：__OLD_LABEL__ → __NEW_LABEL__</h1>
<div class="sub">旧库 <code>__OLD_LABEL__</code> → 新库 <code>__NEW_LABEL__</code>。本报告按 JSON 结构逐字段比较（键序、空格不同不算差异）。右侧目录可直接跳转。</div>
<div class="sectools"><button id="foldall" type="button">全部折叠</button><button id="openall" type="button">全部展开</button></div>

<section class="card" id="concl"><h2>结论</h2>
  __CONCL__
</section>

<section class="card" id="overview-sec"><h2>总览</h2>
  __CALIBER__
  <h3 id="nodes-overview-sec">节点规模与构成</h3>
  <p class="muted">点类卡片可筛字段和节点。每根柱的分段互不重叠；同一类的旧柱、新柱分别统计，不能相加。KPI 里的“模型判断为不同节点但对应”按对应条数计，类卡片按节点数计，单位不同。</p>
  __OVERVIEW__
  <h3 id="rel-sec">关系规模与状态</h3>
  <p class="muted">关系先按两端节点的业务键对齐、再比较。旧库关系去向（未变/有变化/新库没有/端点未对齐）合计等于旧库关系数；新库关系来源（延续/新增）合计等于新库关系数。两者是两个集合，不混加。</p>
  <div id="relations"></div>
  __STRUCT_PATHS__
  __SCOPE__
</section>



__STRUCT__



<section class="card" id="nodes-sec"><h2>字段值变化明细</h2>
  <p class="muted">按节点看“这个字段在这个节点上旧值→新值”；模型判断为不同节点但对应时，可切换“按对应”看全部对应。节点数和对应条数单位不同，不混加。</p>
  <div class="bar">
    <select id="ncls" title="按原始类型筛选"><option value="">全部类型</option></select>
    <select id="nsource" title="按对应来源筛选"><option value="">全部来源</option></select>
    <select id="nstate" title="按差异状态筛选"><option value="">全部差异状态</option></select>
    <select id="nconf" title="仅模型来源可用；一个节点有多条对应时按全部对应的置信度汇总，全部高=高、全部低=低、不一致=混合" disabled><option value="">全部置信度</option></select>
    <span class="viewtoggle"><button id="viewnode" type="button" class="on">按节点</button><button id="viewpair" type="button" disabled>按对应</button></span>
    <input id="q" type="search" placeholder="搜索 code / 名称 / 依据">
    <label><input id="hidefmt" type="checkbox" checked> 隐藏“仅格式差异”的节点</label>
    <span id="nfieldchip" class="fieldchip" hidden>字段：<code id="nfieldpath"></code><button id="nfieldclear" type="button">×</button></span>
    <span class="muted">每页 10 条</span>
    <span id="nodestat2" class="muted"></span>
  </div>
  <div id="nodes"></div>
  <div class="nav">
    <button id="nfirst" type="button">首页</button>
    <button id="nprev" type="button">上一页</button>
    <span id="npageinfo" class="muted"></span>
    <button id="nnext" type="button">下一页</button>
    <button id="nlast" type="button">末页</button>
    <label>跳到 <input id="njump" type="number" min="1" value="1"> 页 <button id="ngoto" type="button">跳转</button></label>
  </div>
</section>
<div class="foot">只描述差异，不判断哪个对；两个库的元模型和 skill 版本不可考，本报告不推测版本。“仅旧库”只表示新库找不到，可能是代码删了，也可能是这次没挖到，分不出来。<br>
数据来源：ca artifact-diff 生成的 diff.json（配对、结构、关系、质量）+ mapping.json（模型对应）+ 两个库原始行（逐字段比较）。<br>
口径说明：①“内容变化 / 仅证据变化”按 JSON 解析后逐字段比较，数组按元素的标识配对（优先 code/id/key/name），仅键序/空格不同的“格式差异”不计入；②以 JSON 字符串存放的值（包括嵌套的 JSON 字符串）先解析再比较；③不同 class_code 的节点类型不同、不可比，不做模型对照，只按“仅旧库/仅新库”展示；④单值超过 200 字符、每节点超过 28 条差异时聚合展示，未列出的标“另有 N 处”（全页共 __FOOT_MORE__ 处），完整明细见 diff.json。<br>
与 summary/diff.md 的差异：本页按解析后的逐字段比较统计“内容变化 + 仅证据变化”，合计 __FOOT_SUB__；diff.md 的口径是内容变化 __FOOT_CHANGED__ + 仅证据变化 __FOOT_EVID__，两者可能不同；结论文字以 diff.md 口径为准。本页“业务键同一节点”只算业务键相同或 code 规范化（__PAIRED_STRUCT__）；artifact-diff 的同一节点总数 __PAIRED_MM__ 含模型判断为同一节点 __SAME_MODEL__，本页将其与模型判断为不同节点但对应分开。模型对应为模型推断，未经确认。</div>
</main><nav class="toc" aria-label="目录">
<div class="toctitle">目录</div>
<a href="#concl">结论</a>
<a href="#overview-sec">总览</a>
<a class="sub" href="#nodes-overview-sec">节点规模与构成</a>
<a class="sub" href="#diffcomp-sec">差异构成</a>
<a class="sub" href="#rel-sec">关系规模与状态</a>
<a class="sub" href="#relfill-sec">关系字段填充率</a>
<a class="sub" href="#structpaths-sec">路径增删与填充率</a>
<a class="sub" href="#scope-sec">口径提醒</a>
<a href="#struct-sec">字段值变化统计</a>
<a class="sub" href="#rank-sec">值变化排行</a>
<a href="#nodes-sec">字段值变化明细</a>
<a class="top" href="#top">↑ 回到顶部</a>
</nav></div><script type="application/json" id="data">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const S = {cls: '', source: '', state: '', conf: '', field: '', fieldLabel: '', view: 'node', q: '', hideFmt: true, page: 1, pageSize: 10};
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const pct = v => v == null ? '' : Math.round(v * 100) + '%';

function textDiff(a, b) {
  if (a.length > 240 || b.length > 240) return null;
  const n = a.length, m = b.length, dp = Array.from({length:n+1}, () => new Uint16Array(m+1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    dp[i][j] = a[i] === b[j] ? dp[i+1][j+1] + 1 : Math.max(dp[i+1][j], dp[i][j+1]);
  const L = [], R = [];
  const put = (arr, k, ch) => { const t = arr[arr.length-1]; if (t && t[0] === k) t[1] += ch; else arr.push([k, ch]); };
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { put(L, '', a[i]); put(R, '', b[j]); i++; j++; }
    else if (dp[i+1][j] >= dp[i][j+1]) put(L, 'del', a[i++]); else put(R, 'add', b[j++]);
  }
  while (i < n) put(L, 'del', a[i++]);
  while (j < m) put(R, 'add', b[j++]);
  const html = arr => arr.map(([k,t]) => k ? `<span class="${k === 'del' ? 'del' : 'ins'}">${esc(t)}</span>` : esc(t)).join('');
  return [html(L), html(R)];
}
function sideHtml(which, key, obj) {
  const label = which === 'old' ? '旧库 __OLD_LABEL__' : '新库 __NEW_LABEL__';
  if (!obj && !key) return `<div class="side ${which}"><div class="lbl">${label}</div><div class="empty">这边没有对应对象</div></div>`;
  return `<div class="side ${which}"><div class="lbl">${label}</div>` +
    `<div class="k">${esc(key || '')}</div>` +
    `<div class="nm">${esc(obj && obj.n || '')}</div>` +
    `<div class="ds">${esc(obj && obj.d || '（无描述）')}</div></div>`;
}
function emptySide(which) {
  const label = which === 'old' ? '旧库 __OLD_LABEL__' : '新库 __NEW_LABEL__';
  return `<div class="side ${which}"><div class="lbl">${label}</div><div class="empty">这边没有对应对象</div></div>`;
}
function confLabel(c) {
  const s = String(c || '');
  if (s === 'two' || s.indexOf('两次一致') >= 0) return '高置信';
  if (s === 'one' || s.indexOf('不稳定') >= 0) return '低置信';
  if (s === 'mixed') return '混合';
  return s;
}
function confBadge(c) {
  return c ? `<span class="tag conf" title="${esc(c)}">${esc(confLabel(c))}</span>` : '';
}
function modelCard(cls, tagKey, dir, name, conf, body, meta) {
  const m = meta ? ` <span class="muted">${meta}</span>` : '';
  return `<div class="node modelcard ${cls}"><div class="hd"><span class="tag ${tagKey}">${D.names[tagKey] || tagKey}</span>` +
    `${dir} <b>${esc(name || '')}</b> ${confBadge(conf)}${m}</div><div class="body">${body}</div></div>`;
}
function modelSameCard(n) {
  const dir = `<code>${esc(n.a)}</code> → <code>${esc(n.b)}</code>`;
  let meta = '';
  if (n.sub) meta += `${n.sub}${n.more ? '+' : ''} 处差异`;
  let body = `<p class="muted">模型判断为同一节点；依据：${esc(n.why || '（无）')}</p>`;
  if (n.r && n.r.length) {
    body += `<table><thead><tr><th style="width:40%">字段路径</th><th>旧库</th><th>新库</th></tr></thead><tbody>` +
      n.r.map(rowHtml).join('') + `</tbody></table>`;
    if (n.more) body += `<p class="muted">另有 ${n.more} 处差异未列出（见 diff.json）。</p>`;
  }
  return modelCard('model_same', 'model_same', dir, n.nm, n.conf, body, meta);
}
function modelRelatedCard(n) {
  const links = n.links || [];
  const dir = n.a ? `<code>${esc(n.a)}</code> → ${links.length} 个新节点`
    : `${links.length} 个旧节点 → <code>${esc(n.b)}</code>`;
  const rows = links.map(l => {
    const oldKey = n.a || l.k, newKey = n.b || l.k;
    const oldName = n.a ? n.nm : (l.obj && l.obj.n) || '';
    const newName = n.b ? n.nm : (l.obj && l.obj.n) || '';
    return `<tr><td><code>${esc(oldKey)}</code><br><span class="muted">${esc(oldName)}</span></td>` +
      `<td><code>${esc(newKey)}</code><br><span class="muted">${esc(newName)}</span></td>` +
      `<td>${confBadge(l.conf)}</td><td>${esc(l.reason || '（无）')}</td></tr>`;
  }).join('');
  const body = `<p class="muted">模型判断为不同节点但对应；不比较字段。</p>` +
    `<table><thead><tr><th>旧节点</th><th>新节点</th><th>置信度</th><th>依据</th></tr></thead><tbody>${rows}</tbody></table>`;
  return modelCard('model_rel', 'related', dir, n.nm, nodeConf(n), body);
}
function pairCard(p) {
  const dir = `<code>${esc(p.a)}</code> → <code>${esc(p.b)}</code>`;
  const body = `<p class="muted">模型判断为不同节点但对应；不比较字段。依据：${esc(p.reason || '（无）')}</p>`;
  return modelCard('model_rel', 'related', dir, (p.ob && p.ob.n) || (p.oa && p.oa.n) || '', p.conf, body);
}
function confClass(c) { return c && c.indexOf('两次一致') >= 0 ? 'two' : 'one'; }
function rowHtml(r) {
  let L = esc(r.b), R = esc(r.a);
  if (r.op === 'changed' && r.txt) { const hl = textDiff(r.b || '', r.a || ''); if (hl) { L = hl[0]; R = hl[1]; } }
  const n = r.n > 1 ? `<span class="cnt">×${r.n}</span>` : '';
  return `<tr><td><code>${esc(r.p)}</code>${n}</td>` +
    `<td class="v">${r.op === 'added' ? '<span class="muted">—</span>' : L}</td>` +
    `<td class="v">${r.op === 'removed' ? '<span class="muted">—</span>' : R}</td></tr>`;
}
function linkPairs(n) {
  const self = {n: n.nm, d: (n.self && n.self.d) || '', c: ''};
  return (n.links || []).map(l => {
    const oldSide = n.side === 'old' ? {key: n.a, obj: self} : {key: l.k, obj: l.obj};
    const newSide = n.side === 'new' ? {key: n.b, obj: self} : {key: l.k, obj: l.obj};
    const badge = `<span class="tag related">related</span>` + (l.conf ? `<span class="tag conf">${esc(l.conf)}</span>` : '');
    return `<div class="pair"><div class="row">` + sideHtml('old', oldSide.key, oldSide.obj) +
      `<div class="mid">${badge}<div class="arrow">↔</div></div>` + sideHtml('new', newSide.key, newSide.obj) +
      `</div><div class="why">依据：${esc(l.reason || '（无）')}</div></div>`;
  }).join('');
}
function nodeHtml(n) {
  const src = nodeSource(n);
  if (src === 'model_same') return modelSameCard(n);
  if (src === 'model_rel') return modelRelatedCard(n);
  const keys = n.a && n.b ? (n.a === n.b ? `<code>${esc(n.a)}</code>` : `<code>${esc(n.a)}</code> → <code>${esc(n.b)}</code>`) : `<code>${esc(n.a || n.b || '')}</code>`;
  const stKey = nodeTagKey(n);
  const tag = `<span class="tag ${stKey}">${D.names[stKey] || stKey}</span>`;
  let meta = '';
  if (n.st === 'changed' || n.st === 'evidence_only') {
    if (n.sub) meta += `<span class="muted">${n.sub}${n.more ? '+' : ''} 处差异</span> `;
    if (n.fmt) meta += `<span class="muted">· 仅格式差异 ${n.fmt} 处</span> `;
    if (!n.sub && n.fmt) meta += `<span class="muted">· 只有格式差异</span>`;
    if (!n.sub && !n.fmt) meta += `<span class="muted">· 无字段差异</span>`;
  }
  let body = '';
  if (n.how === 'model') {
    body += `<p class="muted">模型判断为同一节点；置信度：${esc(n.conf || '')}。依据：${esc(n.why || '（无）')}</p>`;
  }
  if (n.r && n.r.length) {
    body += `<table><thead><tr><th style="width:40%">字段路径</th><th>旧库</th><th>新库</th></tr></thead><tbody>` + n.r.map(rowHtml).join('') + `</tbody></table>`;
    if (n.more) body += `<p class="muted">另有 ${n.more} 处差异未列出（值相同或过细，见 diff.json）。</p>`;
  } else if (n.st === 'related') {
    body += `<p class="muted" style="margin:2px 0 6px">模型判断的对应关系，两边不是同一个节点：</p>` + linkPairs(n);
  } else if (n.st === 'only_a' || n.st === 'only_b') {
    const key = n.a || n.b;
    body += `<div class="pair"><div class="row">` +
      (n.st === 'only_a' ? sideHtml('old', key, n.self) : emptySide('old')) +
      `<div class="mid"><span class="tag ${n.st}">${D.names[n.st]}</span><div class="arrow">↔</div></div>` +
      (n.st === 'only_b' ? sideHtml('new', key, n.self) : emptySide('new')) + `</div></div>`;
  } else if (n.st === 'changed' || n.st === 'evidence_only') {
    body += `<p class="muted">按 JSON 结构比较没有发现字段差异${n.fmt ? `（只有 ${n.fmt} 处序列化格式差异）` : ''}。</p>`;
  }
  return `<div class="node"><div class="hd">${tag}${keys} <b>${esc(n.nm)}</b> ${meta}</div><div class="body">${body}</div></div>`;
}

function nodeSource(n) {
  if (n.st === 'only_a') return 'only_a';
  if (n.st === 'only_b') return 'only_b';
  if (n.st === 'related') return 'model_rel';
  if (n.how === 'model') return 'model_same';
  return 'key';
}
function nodeTagKey(n) {
  const src = nodeSource(n);
  if (src === 'model_same') return 'model_same';
  if (src === 'model_rel') return 'related';
  return n.st;
}
function nodeState(n) {
  const src = nodeSource(n);
  if (['model_rel', 'only_a', 'only_b'].includes(src)) return 'na';
  if (n.st === 'changed') return 'content';
  if (n.st === 'evidence_only') return 'evidence';
  return 'unchanged';
}
function nodeConf(n) {
  const src = nodeSource(n);
  if (src === 'model_same') return (n.conf || '').indexOf('两次一致') >= 0 ? 'two' : 'one';
  if (src === 'model_rel') {
    const cs = (n.links || []).map(l => l.conf || '');
    if (!cs.length) return '';
    if (cs.every(c => c.indexOf('两次一致') >= 0)) return 'two';
    if (cs.every(c => c.indexOf('不稳定') >= 0)) return 'one';
    return 'mixed';
  }
  return '';
}
function normField(p) { return String(p || '').replace(/\\[\\]/g, ''); }
function nodeBaseMatch(n) {
  const q = S.q.toLowerCase();
  if (S.cls && n.cls !== S.cls) return false;
  if (S.field && !(n.r || []).some(r => normField(r.pn) === normField(S.field))) return false;
  if (S.hideFmt && (n.sub || 0) === 0 && !['only_a', 'only_b', 'related'].includes(n.st)) return false;
  if (q) {
    const hay = [n.a, n.b, n.nm].filter(Boolean).join(' ').toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}
function nodeMatch(n, ignore) {
  if (!nodeBaseMatch(n)) return false;
  if (ignore !== 'source' && S.source && nodeSource(n) !== S.source) return false;
  if (ignore !== 'state' && S.state && nodeState(n) !== S.state) return false;
  if (ignore !== 'conf' && S.conf && nodeConf(n) !== S.conf) return false;
  return true;
}
function filterNodes() {
  return D.nodes.filter(n => nodeMatch(n));
}
function setNodeNav(pages) {
  document.getElementById('npageinfo').textContent = `第 ${S.page} / ${pages} 页`;
  document.getElementById('nfirst').disabled = S.page <= 1;
  document.getElementById('nprev').disabled = S.page <= 1;
  document.getElementById('nnext').disabled = S.page >= pages;
  document.getElementById('nlast').disabled = S.page >= pages;
  const jump = document.getElementById('njump');
  jump.value = S.page; jump.max = pages;
}
function renderNodeList() {
  const list = filterNodes();
  const pages = Math.max(1, Math.ceil(list.length / S.pageSize));
  if (S.page > pages) S.page = pages;
  if (S.page < 1) S.page = 1;
  const start = (S.page - 1) * S.pageSize;
  document.getElementById('nodes').innerHTML = list.slice(start, start + S.pageSize).map(nodeHtml).join('') ||
    '<p class="muted">没有符合条件的节点。</p>';
  document.getElementById('nodestat2').textContent = `共 ${list.length} 个节点，第 ${S.page} / ${pages} 页`;
  setNodeNav(pages);
}
function renderPairList() {
  const list = pairViewList();
  const pages = Math.max(1, Math.ceil(list.length / S.pageSize));
  if (S.page > pages) S.page = pages;
  if (S.page < 1) S.page = 1;
  const start = (S.page - 1) * S.pageSize;
  document.getElementById('nodes').innerHTML = list.slice(start, start + S.pageSize).map(pairCard).join('') ||
    '<p class="muted">没有符合条件的对应关系。</p>';
  document.getElementById('nodestat2').textContent = `共 ${list.length} 条对应，第 ${S.page} / ${pages} 页`;
  setNodeNav(pages);
}
function updateViewControls() {
  const pairBtn = document.getElementById('viewpair');
  const nodeBtn = document.getElementById('viewnode');
  const can = S.source === 'model_rel';
  pairBtn.disabled = !can;
  pairBtn.textContent = `按对应（${D.pairs.filter(p => p.kind === 'related').length}）`;
  if (!can && S.view === 'pair') S.view = 'node';
  pairBtn.classList.toggle('on', S.view === 'pair');
  nodeBtn.classList.toggle('on', S.view !== 'pair');
  document.getElementById('nstate').disabled = S.view === 'pair';
  const chip = document.getElementById('nfieldchip');
  if (S.field && S.view !== 'pair') {
    chip.hidden = false;
    document.getElementById('nfieldpath').textContent = S.field;
  } else {
    chip.hidden = true;
  }
}
function renderNodes() {
  if (S.view === 'pair') renderPairList(); else renderNodeList();
  updateViewControls();
}
function fillNodeClassSelect() {
  const cnt = {};
  for (const n of D.nodes) cnt[n.cls] = (cnt[n.cls] || 0) + 1;
  document.getElementById('ncls').innerHTML = '<option value="">全部类型</option>' +
    Object.keys(cnt).sort().map(c => `<option value="${esc(c)}">${esc(c)}（${cnt[c]}）</option>`).join('');
}
const SOURCE_OPTS = [
  ['key', '业务键/规范化 code 相同（同一节点）'], ['model_same', '模型判断为同一节点'],
  ['model_rel', '模型判断为不同节点但对应'], ['only_a', '仅旧库'], ['only_b', '仅新库'],
];
const STATE_OPTS = [
  ['content', '内容变化'], ['evidence', '仅证据变化'], ['unchanged', '无变化'], ['na', '不比较'],
];
const CONF_OPTS = [['two', '两次一致（高）'], ['one', '只有一侧（低）'], ['mixed', '混合（多条对应置信度不同）']];
function countBy(ignore, keyFn, opts, el, placeholder) {
  const cnt = {};
  for (const n of D.nodes) if (nodeMatch(n, ignore)) { const k = keyFn(n); cnt[k] = (cnt[k] || 0) + 1; }
  const cur = el.value;
  el.innerHTML = `<option value="">${placeholder}</option>` +
    opts.map(([k, label]) => `<option value="${k}">${label}（${cnt[k] || 0}）</option>`).join('');
  el.value = cur;
}
function updateNodeFilterCounts() {
  countBy('source', nodeSource, SOURCE_OPTS, document.getElementById('nsource'), '全部来源');
  countBy('state', nodeState, STATE_OPTS, document.getElementById('nstate'), '全部差异状态');
  const confEl = document.getElementById('nconf');
  confEl.disabled = !['model_same', 'model_rel'].includes(S.source);
  countBy('conf', nodeConf, CONF_OPTS, confEl, '全部置信度');
}
function syncNodeClass() {
  const el = document.getElementById('ncls');
  if (el) el.value = S.cls;
}
function bindClass() {
  document.querySelectorAll('.chip, .ovrow').forEach(c => c.onclick = () => {
    S.cls = c.dataset.c;
    S.page = 1;
    syncNodeClass();
    renderAll();
  });
}
function renderChips() {
  const total = D.nodes.filter(n => (n.sub || 0) > 0).length;
  let h = `<span class="chip ${S.cls === '' ? 'on' : ''}" data-c="">全部<b>${total}</b></span>`;
  for (const s of D.summary) {
    const rel = (s.rel_a || 0) + (s.rel_b || 0);
    const cnt = s.sub ? String(s.sub) : (rel ? 'related' : '0');
    h += `<span class="chip ${S.cls === s.cls ? 'on' : ''}" data-c="${esc(s.cls)}" title="实质差异 ${s.sub} · 模型判断为不同节点但对应节点 ${rel} · 仅旧库 ${s.only_a} · 仅新库 ${s.only_b}">${esc(s.cls)}<span class="c">${cnt}</span></span>`;
  }
  const box = document.getElementById('chips');
  box.innerHTML = h;
  bindClass();
}
function renderRank() {
  const tb = document.getElementById('rank');
  let rows = [];
  if (S.cls) {
    const s = D.summary.find(x => x.cls === S.cls);
    document.getElementById('ranktitle').textContent = `· ${S.cls}`;
    rows = (s ? s.top : []).map(r => ({p: r.p, n: r.n, b: r.b, a: r.a, op: r.op, cls: S.cls, topCls: S.cls}));
  } else {
    document.getElementById('ranktitle').textContent = '· 全部类';
    const agg = new Map();
    for (const n of D.nodes) {
      if (!n.r) continue;
      const seen = new Set();
      for (const r of n.r) {
        if (seen.has(r.pn)) continue;
        seen.add(r.pn);
        const k = r.pn;
        if (!agg.has(k)) agg.set(k, {n: 0, cls: new Map(), b: r.b, a: r.a, op: r.op});
        const x = agg.get(k);
        x.n += 1;
        x.cls.set(n.cls, (x.cls.get(n.cls) || 0) + 1);
      }
    }
    rows = [...agg.entries()].sort((x, y) => y[1].n - x[1].n).slice(0, 30).map(([p, v]) => {
      const sorted = [...v.cls.entries()].sort((x, y) => y[1] - x[1]);
      return {p, n: v.n, b: v.b, a: v.a, op: v.op,
        topCls: sorted[0] ? sorted[0][0] : '',
        cls: sorted.slice(0, 3).map(([c, k]) => c + ':' + k).join(' ')};
    });
  }
  tb.innerHTML = rows.map(r => `<tr class="rankrow" data-p="${esc(r.p)}" data-c="${esc(r.topCls || '')}"><td><code>${esc(r.p)}</code>${S.cls ? '' : `<br><span class="muted">${esc(r.cls || '')}</span>`}</td><td class="n">${r.n}</td>` +
    `<td class="v">${r.op === 'added' ? '<span class="muted">—</span>' : esc(r.b)}</td>` +
    `<td class="v">${r.op === 'removed' ? '<span class="muted">—</span>' : esc(r.a)}</td></tr>`).join('');
}
function pairClass(key) { return String(key || '').split(':')[0]; }
function pairViewList() {
  const q = S.q.toLowerCase();
  return D.pairs.filter(p => p.kind === 'related').filter(p => {
    if (S.cls && pairClass(p.a) !== S.cls && pairClass(p.b) !== S.cls) return false;
    if (S.state && S.state !== 'na') return false;
    if (S.conf && confClass(p.conf) !== S.conf) return false;
    if (q) {
      const hay = [p.a, p.b, p.oa && p.oa.n, p.ob && p.ob.n, p.reason].filter(Boolean).join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}
function renderRelations() {
  const rows = D.relations || [];
  const sum = k => rows.reduce((a, r) => a + (r[k] || 0), 0);
  const oldTotal = sum('count_a'), newTotal = sum('count_b');
  const kept = sum('kept'), changed = sum('changed'), removed = sum('removed'),
    gone = sum('endpoint_gone'), added = sum('added');
  const seg = (cls, v, total, label) => v
    ? `<span class="seg ${cls}" style="width:${(v / total * 100).toFixed(2)}%" title="${label} ${v}"></span>` : '';
  const oldBar = seg('kept', kept, oldTotal, '两边都有·未变') + seg('chg', changed, oldTotal, '两边都有·有变化') +
    seg('removed', removed, oldTotal, '旧库有·新库没有') + seg('gone', gone, oldTotal, '无法比较·端点未对齐');
  const newBar = seg('chg', kept + changed, newTotal, '由旧关系延续') + seg('added', added, newTotal, '新库新增');
  const relCards = rows.map(r =>
    `<div class="relcard"><div class="relh">${esc(r.pattern)}</div>` +
    `<div class="relmeta">旧库 ${r.count_a} 条 · 新库 ${r.count_b} 条</div>` +
    `<div class="relstats">` +
    `<span class="s-kept" title="两端节点都已对齐，新库也有这条关系，且关系内容没有变化">两边都有·未变 ${r.kept}</span>` +
    `<span class="s-chg" title="两端节点都已对齐，新库也有这条关系，但关系内容有变化">两边都有·有变化 ${r.changed}</span>` +
    `<span class="s-removed" title="两端节点都已对齐，但新库没有这条关系">旧库有·新库没有 ${r.removed}</span>` +
    `<span class="s-gone" title="关系两端有节点未对齐，无法换算比较">无法比较·端点未对齐 ${r.endpoint_gone}</span>` +
    `<span class="s-add" title="旧库没有、新库新增的关系">旧库没有·新库新增 ${r.added}</span>` +
    `</div></div>`).join('');
  const fills = (D.relstruct || []).filter(r => r.status !== 'kept').map(r =>
    `<div class="fillrow"><code>${esc(r.path)}</code><div class="fillbars">` +
    `<span class="fillbar"><i class="fillfill a" style="width:${(r.fill_a || 0) * 100}%"></i></span>` +
    `<span class="fillbar"><i class="fillfill" style="width:${(r.fill_b || 0) * 100}%"></i></span></div>` +
    `<span>${pct(r.fill_a)} → ${pct(r.fill_b)}</span></div>`).join('');
  document.getElementById('relations').innerHTML =
    `<div class="relsum">` +
    `<div class="row"><div class="lbl">旧库关系去向</div><div class="cstack">${oldBar}</div><div class="ctot">${oldTotal.toLocaleString()}</div></div>` +
    `<div class="legend"><span><i class="sw kept"></i>两边都有·未变 ${kept.toLocaleString()}</span>` +
    `<span><i class="sw chg"></i>两边都有·有变化 ${changed.toLocaleString()}</span>` +
    `<span><i class="sw removed"></i>旧库有·新库没有 ${removed.toLocaleString()}</span>` +
    `<span><i class="sw gone"></i>无法比较·端点未对齐 ${gone.toLocaleString()}</span></div>` +
    `<div class="row"><div class="lbl">新库关系来源</div><div class="cstack">${newBar}</div><div class="ctot">${newTotal.toLocaleString()}</div></div>` +
    `<div class="legend"><span><i class="sw chg"></i>由旧关系延续 ${(kept + changed).toLocaleString()}</span>` +
    `<span><i class="sw added"></i>新库新增 ${added.toLocaleString()}</span></div>` +
    `</div><div class="relgrid">${relCards}</div>` +
    (fills ? `<h3 id="relfill-sec">关系字段填充率 <span class="muted">（每条上为旧库、下为新库）</span></h3>${fills}` : '');
}
function renderAll() { renderChips(); renderRank(); renderNodes(); }
document.getElementById('q').addEventListener('input', e => { S.q = e.target.value.trim(); S.page = 1; updateNodeFilterCounts(); renderNodes(); });
document.getElementById('hidefmt').addEventListener('change', e => { S.hideFmt = e.target.checked; S.page = 1; updateNodeFilterCounts(); renderNodes(); });
document.getElementById('ncls').addEventListener('change', e => {
  S.cls = e.target.value;
  S.page = 1; syncNodeClass(); updateNodeFilterCounts(); renderAll();
});
document.getElementById('nsource').addEventListener('change', e => {
  S.source = e.target.value;
  if (!['model_same', 'model_rel'].includes(S.source)) S.conf = '';
  if (S.source !== 'model_rel') S.view = 'node';
  S.page = 1; updateNodeFilterCounts(); renderNodes();
});
document.getElementById('nstate').addEventListener('change', e => {
  S.state = e.target.value; S.page = 1; updateNodeFilterCounts(); renderNodes();
});
document.getElementById('nconf').addEventListener('change', e => {
  S.conf = e.target.value; S.page = 1; updateNodeFilterCounts(); renderNodes();
});
document.getElementById('viewnode').addEventListener('click', () => { S.view = 'node'; S.page = 1; renderNodes(); });
document.getElementById('viewpair').addEventListener('click', () => {
  if (S.source !== 'model_rel') return;
  S.view = 'pair';
  if (S.conf === 'mixed') S.conf = '';
  S.state = '';
  document.getElementById('nstate').value = '';
  S.page = 1; updateNodeFilterCounts(); renderNodes();
});
document.getElementById('nfieldclear').addEventListener('click', () => {
  S.field = ''; S.fieldLabel = ''; S.page = 1; updateViewControls(); renderNodes();
});
function setField(p, cls) {
  S.field = p; S.fieldLabel = p;
  if (cls) { S.cls = cls; syncNodeClass(); }
  S.source = ''; S.state = ''; S.conf = ''; S.view = 'node';
  document.getElementById('nsource').value = '';
  document.getElementById('nstate').value = '';
  document.getElementById('nconf').value = '';
  S.page = 1; updateNodeFilterCounts(); renderNodes();
  const sec = document.getElementById('nodes-sec');
  if (sec && sec.scrollIntoView) sec.scrollIntoView({behavior: 'smooth'});
}
document.getElementById('rank').addEventListener('click', e => {
  const tr = e.target.closest('tr.rankrow');
  if (tr) setField(tr.dataset.p, tr.dataset.c);
});
document.querySelectorAll('tr.structrow').forEach(tr => { tr.onclick = () => setField(tr.dataset.p, tr.dataset.c); });
document.getElementById('nfirst').addEventListener('click', () => { S.page = 1; renderNodes(); });
document.getElementById('nprev').addEventListener('click', () => { S.page -= 1; renderNodes(); });
document.getElementById('nnext').addEventListener('click', () => { S.page += 1; renderNodes(); });
document.getElementById('nlast').addEventListener('click', () => { S.page = 1e9; renderNodes(); });
document.getElementById('ngoto').addEventListener('click', () => { S.page = Math.max(1, parseInt(document.getElementById('njump').value, 10) || 1); renderNodes(); });
document.getElementById('foldall').addEventListener('click', () => { document.querySelectorAll('details.card').forEach(d => { d.open = false; }); });
document.getElementById('openall').addEventListener('click', () => { document.querySelectorAll('details.card').forEach(d => { d.open = true; }); });
fillNodeClassSelect();
updateNodeFilterCounts();
renderAll(); renderRelations();
const tocLinks = [...document.querySelectorAll('.toc a[href^="#"]')];
if (tocLinks.length && typeof window !== 'undefined') {
  tocLinks.forEach(a => {
    const id = decodeURIComponent(a.hash.slice(1));
    if (!document.getElementById(id)) a.style.display = 'none';
  });
  tocLinks.forEach(a => {
    const target = document.getElementById(decodeURIComponent(a.hash.slice(1)));
    if (!target) return;
    a.addEventListener('click', e => {
      e.preventDefault();
      let d = target.closest('details');
      while (d) {
        d.open = true;
        const p = d.parentElement;
        d = p ? p.closest('details') : null;
      }
      const y = target.getBoundingClientRect().top + window.scrollY - 16;
      window.scrollTo({ top: Math.max(0, y), behavior: 'smooth' });
    });
  });
  const marks = tocLinks.filter(a => !a.classList.contains('top'))
    .map(a => ({ a, el: document.getElementById(decodeURIComponent(a.hash.slice(1))) })).filter(x => x.el);
  const updateToc = () => {
    const y = window.scrollY + 140;
    let cur = marks[0];
    for (const m of marks) {
      if (m.el.getBoundingClientRect().top + window.scrollY <= y) cur = m;
    }
    marks.forEach(m => m.a.classList.toggle('active', m === cur));
  };
  window.addEventListener('scroll', updateToc, { passive: true });
  updateToc();
}
</script></body></html>"""

concl_html = concl_cards()
HTML = HTML.replace("__CONCL__", concl_html).replace("__OVERVIEW__", ov_html()).replace("__CALIBER__", caliber_note())
HTML = HTML.replace("__SCOPE__", scope_html()).replace("__STRUCT__", struct_html())
HTML = HTML.replace("__STRUCT_PATHS__", path_struct_html())
_tot = payload.get("totals") or {}
_struct_paired = _tot.get("paired", 0) - _tot.get("by_mapping", 0)
HTML = (HTML.replace("__FOOT_MORE__", format(sum(n.get("more", 0) for n in payload["nodes"]), ","))
            .replace("__FOOT_SUB__", format(sum(s["sub"] for s in payload["summary"]), ","))
            .replace("__FOOT_CHANGED__", format(_tot.get("changed", 0), ","))
            .replace("__FOOT_EVID__", format(_tot.get("evidence_only", 0), ","))
            .replace("__PAIRED_STRUCT__", format(_struct_paired, ","))
            .replace("__PAIRED_MM__", format(_tot.get("paired", 0), ","))
            .replace("__SAME_MODEL__", format(_tot.get("by_mapping", 0), ",")))


def fold_sections(html):
    """把每个顶层 card 变成可折叠的 details，标题保留，默认展开。"""
    def repl(m):
        attrs = m.group(1).strip()
        body = m.group(2)
        h = re.match(r"\s*<h2[^>]*>(.*?)</h2>", body, re.S)
        title = h.group(1) if h else "详情"
        rest = body[h.end():] if h else body
        open_attr = ' open'
        return ('<details class="card"%s%s><summary class="sechd"><h2>%s</h2>'
                '<span class="foldhint"></span></summary><div class="secbody">%s</div></details>'
                % ((" " + attrs) if attrs else "", open_attr, title, rest))
    return re.sub(r'<section class=["\']card["\']([^>]*)>([\s\S]*?)</section>', repl, html)


HTML = fold_sections(HTML)
HTML = HTML.replace("__OLD_LABEL__", OLD_LABEL).replace("__NEW_LABEL__", NEW_LABEL)
open(out, "w", encoding="utf-8").write(HTML.replace("__DATA__", data))
print("wrote", out, round(os.path.getsize(out) / 1e6, 1), "MB; conclusions", len(concl))