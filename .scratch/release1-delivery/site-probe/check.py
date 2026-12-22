"""核对 sample.yaml 的依据短句确实在抓到的原文里，并生成给用户核对的本地页面（不入库）。"""
import html
import json
import re
from pathlib import Path

import yaml

OUT = Path("local-private/site-sample")
pages = {p["key"]: p for p in json.loads((OUT / "sample.json").read_text())}
sample = yaml.safe_load((Path(__file__).parent / "sample.yaml").read_text())
norm = lambda s: re.sub(r"\s+", "", s).lower()
e = html.escape
bad, n, gaps, body, nav = [], 0, 0, [], []
for key, classes in sample.items():
    p = pages[key]
    rows = []
    for cls, items in classes.items():
        for i, (value, where, quote) in enumerate(items):
            if value is None:
                gaps += 1
                cell, src = f'<span class="gap">未找到</span> {e(where)}', ""
            else:
                n += 1
                hits = [g for g in p["pages"] if where in g["why"] and any(norm(quote) in norm(h + t) for h, _, t in g["segments"])]
                if not hits:
                    bad.append((key, cls, where, quote))
                    continue
                g = hits[0]
                cell, src = e(value), f'<a href="{e(g["url"])}" target="_blank">{e(g["why"])}</a><br><q>{e(quote)}</q>'
            rows.append(f'<tr>{f"<th rowspan={len(items)}>{e(cls)}</th>" if i == 0 else ""}<td>{cell}</td><td class="src">{src}</td></tr>')
    plist = []
    for g in p["pages"]:
        segs = "".join(f'<details><summary><b>{e(c)}</b> {e(h[:90])} <small>{len(t)} 字{("，另含" + "、".join(a)) if a else ""}</small></summary><pre>{e(t)}</pre></details>'
                       for (h, c, t), a in zip(g["segments"], g["also"]))
        plist.append(f'<details class="page"><summary>{e(g["why"])} <a href="{e(g["url"])}" target="_blank">打开官网</a> <small>{e(g["status"])}，{len(g["segments"])} 段</small></summary>{segs or "<p>没读到内容</p>"}</details>')
    nav.append(f'<a href="#{key}">{e(p["name"].split(" · ")[0])} {e(key.split("-")[1].upper())}</a>')
    body.append(f'<section id="{key}"><h2>{e(p["name"])}</h2><table><tr><th>类别</th><th>内容</th><th>出处与依据</th></tr>{"".join(rows)}</table><h3>找到的页面（{len(p["pages"])}）</h3>{"".join(plist)}</section>')
(OUT / "index.html").write_text(f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>六个项目的官网信息样例</title>
<style>body{{font:15px/1.65 -apple-system,"PingFang SC",sans-serif;max-width:1080px;margin:0 auto;padding:24px 20px 80px;color:#1f2329;background:#fff}}h1{{font-size:24px}}h2{{font-size:19px;margin-top:44px}}h3{{font-size:15px}}
nav{{position:sticky;top:0;background:#fff;padding:10px 0;border-bottom:1px solid #e5e6eb;display:flex;gap:16px;flex-wrap:wrap}}a{{color:#1d5fd0;text-decoration:none}}a:hover{{text-decoration:underline}}
table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid #e5e6eb;padding:8px 10px;text-align:left;vertical-align:top}}th{{white-space:nowrap;font-weight:600}}.src{{width:34%;font-size:13px;color:#646a73}}
.gap{{background:#fff1d6;color:#8a5300;padding:1px 7px;border-radius:4px;font-size:13px}}summary{{cursor:pointer;padding:5px 0}}.page{{border-bottom:1px solid #e5e6eb}}.page details{{margin-left:20px}}small{{color:#8f959e}}pre{{white-space:pre-wrap;font:13px/1.6 inherit;font-family:inherit;background:#f7f8fa;padding:10px;border-radius:6px}}</style>
<h1>六个项目的官网信息样例</h1><p>2026-12-22 抓取。上面的表是整理出的内容，下面按页面列出原文分段，点开可核对。本页含官网原文，只在本机看。</p><nav>{"".join(nav)}</nav>{"".join(body)}</html>''')
print(f"依据已核对 {n - len(bad)}/{n}，未找到 {gaps}；核对不上：", *bad, sep="\n  ")
