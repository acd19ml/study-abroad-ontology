"""探针（用完即弃）：从项目入口沿菜单、标签和指明的链接找全页面，切段后按九类归类。不调用大模型，不写库。

    uv run python .scratch/release1-delivery/site-probe/probe.py

原文与页面快照写到 local-private/site-sample/（不入库）。回答的问题：一套与学校无关的做法，能不能把六个布局不同的项目的信息找全、归对。
"""
import hashlib
import io
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import yaml
from bs4 import BeautifulSoup
from bs4.element import Comment

HERE = Path(__file__).parent
OUT = Path("local-private/site-sample")
UA = {"User-Agent": "Mozilla/5.0 (compatible; page-check)"}
CLASSES = yaml.safe_load((HERE / "classes.yaml").read_text())
PATTERNS = [(c["name"], re.compile(c["heading"], re.I)) for c in CLASSES["classes"]]
FOLLOW = re.compile(CLASSES["follow"], re.I)
SKIP = re.compile(CLASSES["skip"], re.I)
NOISE = re.compile(r"(^|[-_ ])(menu|sidemenu|nav|navbar|breadcrumb|footer|cookie|header|share|search|sidebar|skip)([-_ ]|$)", re.I)
TITLE = re.compile(r"(title|label|heading|trigger|accordion-header)([-_ ]|$)", re.I)      # 不用 h 标签做标题的网站，类名里通常有这些词
STOP = re.compile(CLASSES["stop"], re.I)
KEY = re.compile(CLASSES["key"], re.I)
CONTENT = [(c["name"], re.compile(c["content"], re.I)) for c in CLASSES["classes"] if c.get("content")]
HEADS = ["h1", "h2", "h3", "h4", "h5", "h6"]


def fetch(url):
    """返回 (状态, 最终网址, 内容类型, 字节)。站点验证页不重试绕过，照实记。"""
    try:
        try:
            r = httpx.get(url, headers=UA, follow_redirects=True, timeout=25)
        except httpx.TransportError:
            time.sleep(1)
            r = httpx.get(url, headers=UA, follow_redirects=True, timeout=25)
        got = str(r.status_code), str(r.url), r.headers.get("content-type", ""), r.content
    except httpx.HTTPError as e:
        # 教大主站的旧式加密握手：Python 连不上，系统自带的 curl 可以
        p = subprocess.run(["curl", "-sL", "-m", "25", "-A", UA["User-Agent"], "-w", "\n%{http_code} %{content_type} %{url_effective}", url],
                           capture_output=True)
        raw, _, tail = p.stdout.rpartition(b"\n")
        bits = tail.decode().split()
        if p.returncode or not bits:
            return type(e).__name__, url, "", b""
        got = f"{bits[0]}（仅 curl）", bits[-1], bits[1] if len(bits) > 2 else "", raw
    if b"Incapsula" in got[3] and len(got[3]) < 5000:
        return "站点验证页", got[1], got[2], got[3]
    return got


def pdf_text(raw):
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)


def soup_of(raw):
    b = BeautifulSoup(raw, "html.parser")
    for x in b(["script", "style", "noscript", "nav", "header", "footer", "form", "iframe"]):
        x.decompose()
    return b


def links_of(raw, url):
    """页面上的全部链接（含菜单，切正文之前取）。"""
    for a in BeautifulSoup(raw, "html.parser").find_all("a", href=True):
        h = urljoin(url, a["href"]).split("#")[0]
        if h.startswith("http"):
            yield h, a.get_text(" ", strip=True)[:80]


def classify(text):
    return next((n for n, p in PATTERNS if p.search(text)), None)


def segments(raw, ctype, boiler, page_class=None):
    """切成 (标题, 类别, 正文)。标题取 h1～h6、加粗短行、标签页名、表格行首；子标题认不出类别时沿用上级。"""
    if "pdf" in ctype:
        lines = [(l.strip(), len(l) < 70 and bool(classify(l)), 3) for l in pdf_text(raw).splitlines() if l.strip()]
    else:
        b = soup_of(raw)
        for x in b.find_all(True):
            if x.attrs is None or x.name in ("body", "main", "html", "article"):
                continue
            if NOISE.search(" ".join(x.get("class") or []) + " " + (x.get("id") or "")) and len(x.find_all(HEADS)) < 2:
                x.decompose()
        root = b.find("main") or b.body or b
        lines = []
        for s in root.find_all(string=True):
            if isinstance(s, Comment):
                continue
            t = re.sub(r"\s+", " ", s).strip()
            if not t or t in boiler:
                continue
            box = s.find_parent(HEADS)
            level = int(box.name[1]) if box else 0
            if not box:
                box = next((q for q in list(s.parents)[:3] if any(TITLE.search(c) for c in q.get("class") or [])
                            and 3 < len(q.get_text(" ", strip=True)) < 70 and not s.find_parent("p")), None)
                level = 5 if box else 0
            if not box and len(t) < 180 and re.search(r"[?？]$", t):                      # 问答页：问句就是标题
                box, level = s, 6
            alone = s.parent.name in ("strong", "b", "th", "dt", "button", "a", "span", "div", "td", "p", "label", "u")
            label = len(t) < 60 and alone and bool(re.fullmatch(CLASSES["label"], t.rstrip(":： "), re.I))
            if level and lines and lines[-1][1] and lines[-1][2] == level and lines[-1][3] is box:
                lines[-1] = (lines[-1][0] + " " + t, True, level, lines[-1][3])
            else:
                lines.append((t, bool(level) or label, level or 7, box))
        lines = [x[:3] for x in lines]
    out, stack = [], [(0, "", page_class)]
    for t, head, level in lines:
        if head and STOP.search(t):
            break
        if head:
            while stack and stack[-1][0] >= level and len(stack) > 1:
                stack.pop()
            cls = classify(t) or (stack[-1][2] if stack else None)
            stack.append((level, t, cls))
            out.append([t, cls or "未归类", ""])
        else:
            if not out:
                out.append(["（页首）", page_class or "未归类", ""])
            out[-1][2] += ("\n" if out[-1][2] else "") + t
    return [x for s in out if s[2] for x in by_content(*s)]


def by_content(head, cls, text):
    """标题认不出类别的，逐行按内容归类；标题说不收、内容却有分数、日期或文书要求的，不许丢。"""
    if cls not in ("未归类", "不收"):
        return [[head, cls, text]]
    got = {}
    for line in text.split("\n"):
        c = next((n for n, p in CONTENT if p.search(line)), cls)
        if cls == "不收" and not KEY.search(line):
            c = cls
        got.setdefault(c, []).append(line)
    return [[head + ("" if c == cls else "（按内容归类）"), c, "\n".join(v)] for c, v in got.items()]


def crawl(p):
    """项目页 → 项目网站（页面上写明的链接）→ 项目网站菜单里的子页和文件。全校共用页由学校配置给出。"""
    roots = [p["entry"].rstrip("/")]
    todo = [(p["entry"], "项目页", None)] + [(u, "全校页：" + why, "stop") for why, u in p.get("extra", {}).items()]
    seen, digests, pages = set(), {}, []
    if p.get("list"):                                      # 项目网站的链接只写在招生列表上（岭南）
        for h, text in links_of(fetch(p["list"])[3], p["list"]):
            if re.search(p["site"] + "$", h):
                roots.append(h)
                todo.append((h, "项目网站（招生列表上的链接）：" + text, None))
    while todo and len(pages) < 40:
        batch = list({u.rstrip("/"): (u, w, f) for u, w, f in todo if u.rstrip("/") not in seen}.values())
        todo = []
        seen |= {u.rstrip("/") for u, *_ in batch}
        with ThreadPoolExecutor(3) as ex:
            got = list(ex.map(lambda x: fetch(x[0]), batch))
        for (u, why, flag), (status, final, ctype, raw) in zip(batch, got):
            digest = hashlib.sha1(raw).hexdigest()
            if raw and digest in digests:
                continue
            digests[digest] = 1
            name = hashlib.sha1(u.encode()).hexdigest()[:12]
            (OUT / "pages").mkdir(parents=True, exist_ok=True)
            (OUT / "pages" / name).write_bytes(raw)
            pages.append({"url": u, "why": why, "status": status, "ctype": ctype, "file": name, "raw": raw})
            if flag == "stop" or not status.startswith("200") or "html" not in ctype:
                continue
            for h, text in links_of(raw, final):
                if h.rstrip("/") in seen or SKIP.search(h + " " + text) and not re.search(p["site"], h, re.I):
                    continue
                host = urlsplit(h).netloc
                if not (host == p["domain"] or host.endswith("." + p["domain"])):
                    continue
                if any(h.startswith(r + "/") for r in roots):
                    todo.append((h, f"菜单：{text or '（无文字）'}", None))
                elif flag is None and re.search(p["site"], h, re.I) and len(roots) < 3 and why == "项目页":
                    r = re.sub(r"/(home|index\.html?)?$", "", h)
                    roots.append(r)
                    todo.append((h, f"项目网站：{text or '（无文字）'}", None))
                elif why == "项目页" and FOLLOW.search(text) and re.search(p["named"], h, re.I):
                    todo.append((h, f"页内链接：{text}", "stop"))
    return pages


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    result, began = [], time.time()
    programmes = yaml.safe_load((HERE / "programmes.yaml").read_text())
    with ThreadPoolExecutor(6) as ex:
        crawled = list(ex.map(crawl, programmes))
    for p, pages in zip(programmes, crawled):
        texts = []
        for g in pages:                                    # 同站各页都有的行是导航或页脚
            g["lines"] = set() if "html" not in g["ctype"] else {re.sub(r"\s+", " ", s).strip() for s in soup_of(g["raw"]).find_all(string=True)}
            texts.append(g["lines"])
        html = [x for x in texts if x]
        boiler = {l for l in set().union(*html) if sum(l in x for x in html) >= max(3, len(html) * .6)} if len(html) > 3 else set()
        for g in pages:
            ok = g["status"].startswith("200")
            try:
                g["segments"] = segments(g["raw"], g["ctype"], boiler, classify(g["why"].split("：")[-1]) if g["why"].startswith("菜单") else None) if ok else []
            except Exception as e:
                g["segments"], g["status"] = [], f"读不出：{type(e).__name__}"
            body = " ".join(t for *_, t in g["segments"])
            g["also"] = [sorted({n for n, q in CONTENT if n in ("批次", "语言", "费用", "其他文书与 PS") and n != c and q.search(t)}) for _, c, t in g["segments"]]
            g["years"] = sorted(set(re.findall(r"20[23]\d\s?[-/–]\s?(?:20)?[23]\d(?!\d)|20[23]\d(?= entry| intake)", body)))[:6]
            g["chars"] = len(body)
            del g["raw"], g["lines"]
        result.append({**p, "pages": pages})
        n = {}
        for g in pages:
            for _, c, t in g["segments"]:
                n[c] = n.get(c, 0) + len(t)
        print(p["key"], f"{time.time() - began:.0f}s 页 {len(pages)}", [f"{g['status']}×{g['chars']}" for g in pages], n)
    (OUT / "sample.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
