"""原型（PROTOTYPE，可丢弃）：浸大官网项目要求的确定性抓取。

回答的问题：浸大用浏览器查过一次之后，能否只用 HTTP 请求和固定的解析规则取得同样的信息，不用大模型（Q-184，2026-12-19）。
不是正式实现：正式的同步在发布 1 实现时按 ADR 0004 重写，解析规则的写法、存储、调度都不以此为准。

用法：
  python3 sync_hkbu.py                  # 抓取并输出 JSON 到 out/hkbu.json，再与 expected_hkbu.json 核对
  python3 sync_hkbu.py --cache DIR      # 用已下载的页面（文件名为网址的 md5），不联网
规则对不上页面的项记入 problems（对应 PRD US-0401-AC2：列为待核对，不用大模型去猜）。
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

import requests
import yaml
from bs4 import BeautifulSoup

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (compatible; study-sync-prototype)"


def fetch(url, cache):
    name = hashlib.md5(url.encode()).hexdigest() + ".html"
    if cache and os.path.exists(os.path.join(cache, name)):
        return open(os.path.join(cache, name), encoding="utf-8").read()
    r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    if cache:
        os.makedirs(cache, exist_ok=True)
        open(os.path.join(cache, name), "w", encoding="utf-8").write(r.text)
    return r.text


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def date_iso(text):
    return dt.datetime.strptime(clean(text), "%d %b %Y").date().isoformat()


def item(value, raw, url):
    return {"value": value, "raw": raw, "url": url}


# ---------- AR 项目页 ----------

def ar_programme(html, url, out, problems):
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main")
    rows = {}
    for p in main.select(".rte-field-row p"):
        t = p.find(class_="rte-field-row__title")
        if not t:
            continue
        label = clean(t.get_text())
        t.extract()
        rows[label] = [clean(x) for x in p.get_text("\n").split("\n") if clean(x)]

    def need(label):
        if label not in rows:
            problems.append(f"{url}：没找到“{label}”")
            return None
        return rows[label]

    v = need("Year of Entry")
    if v:
        m = re.fullmatch(r"(\d{4}) (\w+)", v[0])
        out["申请季"] = item(f"{m.group(1)}-{dt.datetime.strptime(m.group(2), '%B').month:02d}" if m else None, v[0], url)
        if not m:
            problems.append(f"{url}：Year of Entry 格式不认识：{v[0]}")
    v = need("Application Start Date")
    if v:
        out["开放日期"] = item(date_iso(v[0]), v[0], url)
    v = need("Application Deadline")
    if v:
        dl = {}
        for line in v:
            m = re.fullmatch(r"(\d{1,2} \w{3} \d{4}) \((non-local|local)\)", line)
            if not m:
                problems.append(f"{url}：截止日期一行格式不认识：{line}")
                continue
            dl["非本地" if m.group(2) == "non-local" else "本地"] = date_iso(m.group(1))
        out["截止日期"] = item(dl, " / ".join(v), url)

    cut = main.find(class_="icon-title-txt__title", string=re.compile(r"Cut Off Date"))
    if cut:
        raw = clean(cut.parent.get_text().replace("Cut Off Date", ""))
        out["页首截止日期"] = item(date_iso(raw), raw, url)

    sel = main.find("td", string=re.compile(r"^\s*Selection Process\s*$"))
    if sel:
        text = clean(sel.find_next_sibling("td").get_text(" "))
        out["审理说明"] = item(text, text, url)
        conc = re.search(r"Application for ([\w ]+?Concentration)", text)
        out["分支"] = item([conc.group(1)] if conc else [], conc.group(0) if conc else "", url)
    else:
        problems.append(f"{url}：没找到“Selection Process”")

    # 入学要求标签页：按加粗小标题切段
    anchor = main.find(string=re.compile(r"Language Proficiency Requirement"))
    if not anchor:
        problems.append(f"{url}：没找到入学要求标签页")
        return
    pane = anchor.find_parent(class_="tab-pane")
    sections, cur = {}, None
    for el in pane.find_all(["p", "li"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        b = el.find(["b", "strong"])
        if el.name == "p" and b and clean(b.get_text()) == clean(el.get_text()) and clean(el.get_text()):
            cur = clean(el.get_text())
            sections[cur] = []
        elif cur and clean(el.get_text()):
            sections[cur].append(clean(el.get_text(" ")))
    for need_sec in ["Academic Qualification", "Language Proficiency Requirement", "Others"]:
        if need_sec not in sections:
            problems.append(f"{url}：入学要求中没有“{need_sec}”一段")
    aq = " ".join(sections.get("Academic Qualification", []))
    out["学历要求"] = item(aq, aq, url)
    lang = " ".join(sections.get("Language Proficiency Requirement", []))
    toefl = re.search(r"TOEFL score of (\d+)|TOEFL score of (\d+)|minimum TOEFL score of (\d+)", lang)
    ielts = re.search(r"band score of ([\d.]+) in IELTS|IELTS band score of ([\d.]+)", lang)
    lv = {}
    if toefl:
        lv["托福"] = int(next(g for g in toefl.groups() if g))
    if ielts:
        lv["雅思总分"] = float(next(g for g in ielts.groups() if g))
    valid = re.search(r"Test result provided should be within ([^.]+)\.", lang)
    if valid:
        lv["成绩有效期"] = clean(valid.group(1))
    if not (toefl and ielts):
        problems.append(f"{url}：语言要求没读出托福或雅思分数")
    out["语言要求"] = item(lv, lang, url)
    others = " ".join(sections.get("Others", []))
    m = re.search(r"(\d+)-word (?:paper|essay)( in English)? (outlining .+?)(?=, and (?:a|A) sample|;|\.|$)", others)
    if m:
        out["PS 词数上限"] = item(int(m.group(1)), m.group(0), url)
        out["PS 写作要点"] = item(clean(m.group(3)), m.group(0), url)
    else:
        problems.append(f"{url}：Others 中没读出文书词数")


# ---------- 项目网站：AF 学院 ----------

def af_programme(html, url, out, problems):
    soup = BeautifulSoup(html, "html.parser")
    anchor = soup.find(string=re.compile(r"Personal statement in English"))
    if not anchor:
        problems.append(f"{url}：没找到所需文件清单")
        return
    pane = anchor.find_parent(class_="tab-pane") or anchor.find_parent("div")
    docs, group = {}, None
    for el in pane.find_all(["p", "li"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        text = clean(el.get_text(" "))
        if not text:
            continue
        if el.name == "p" and len(text) < 40:
            group = text
            docs[group] = []
        elif el.name == "li" and group:
            docs[group].append(text)
    out["材料要求"] = item(docs, "", url)
    m = re.search(r"Personal statement in English \(no more than (\d+) words\): ([^*\n]+)", clean(pane.get_text(" ")))
    if m:
        out["材料中的 PS"] = item({"词数上限": int(m.group(1)), "写作要点": clean(m.group(2))}, m.group(0), url)


def af_structure(html, url, out, problems):
    soup = BeautifulSoup(html, "html.parser")
    lines = [clean(x) for x in soup.get_text("\n").split("\n") if clean(x)]
    courses, sec = [], None
    for line in lines:
        h = re.fullmatch(r"(Core|Elective) Courses \((\d+) units\)", line)
        if h:
            sec = "必修" if h.group(1) == "Core" else "选修"
            continue
        m = re.fullmatch(r"(A\.F\.\d{4}) (.+?) \((\d+) units?\)", line)
        if m and sec:
            courses.append({"类别": sec, "编号": m.group(1), "名称": m.group(2), "学分": int(m.group(3))})
    if not courses:
        problems.append(f"{url}：没读出课程")
    out["课程"] = item(courses, "", url)


# ---------- 项目网站：传理学院（课程在表格中，含折叠标签页） ----------

def comm_structure(html, url, out, problems):
    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["style", "script"]):
        s.decompose()
    courses = []
    code_re = re.compile(r"^([A-Z]{3,4}\d{4})(?: or ([A-Z]{3,4}\d{4}))?")
    for tb in soup.find_all("table"):
        rows = [[clean(c.get_text(" ")) for c in r.find_all(["td", "th"])] for r in tb.find_all("tr")]
        rows = [r for r in rows if r]
        if not any(code_re.match(r[0]) for r in rows):
            continue
        if not code_re.match(rows[0][0]):
            label = rows[0][0]
        else:
            prev = [clean(t) for t in tb.find_all_previous(string=True, limit=30) if clean(t)]
            label = prev[0] if prev else ""
        for r in rows:
            m = code_re.match(r[0])
            if not m or len(r) < 2:
                continue
            title = re.sub(r"\s*#\s*\(CEF:[^)]*\)|\s*\*$", "", r[1]).strip()
            units = re.search(r"(\d+)", r[2]) if len(r) > 2 else None
            courses.append({"类别": label, "编号": m.group(1) + (f" 或 {m.group(2)}" if m.group(2) else ""),
                            "名称": title, "学分": int(units.group(1)) if units else None})
    if not courses:
        problems.append(f"{url}：没读出课程")
    out["课程"] = item(courses, "", url)


PARSERS = {f.__name__: f for f in [ar_programme, af_programme, af_structure, comm_structure]}


def list_programmes(html):
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if re.search(r"/tpg-admissions/programmes/[\w-]+$", href):
            found[clean(a.get_text())] = href if href.startswith("http") else "https://ar.hkbu.edu.hk" + href
    return found


def compare(result, expected):
    diffs = []
    for pid, exp in expected.items():
        if pid.startswith("_"):
            continue
        got = result["programmes"].get(pid, {}).get("fields", {})
        for k, v in exp.items():
            if k == "课程数":
                n = len(got.get("课程", {}).get("value", []))
                if n != v:
                    diffs.append(f"{pid} 课程数：期望 {v}，得到 {n}")
                continue
            g = got.get(k, {}).get("value")
            if g != v:
                diffs.append(f"{pid} {k}：期望 {v!r}，得到 {g!r}")
    return diffs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(HERE, "hkbu.yaml"), encoding="utf-8"))
    result = {"school": cfg["school"], "fetched_at": dt.datetime.now().isoformat(timespec="seconds"), "programmes": {}}

    listed = list_programmes(fetch(cfg["list_page"], args.cache))
    configured = {p["pages"][0]["url"] for p in cfg["programmes"]}
    result["列表页项目数"] = len(listed)
    result["列表页有、配置里没有的项目数"] = len([u for u in listed.values() if u not in configured])

    for p in cfg["programmes"]:
        out, problems = {}, []
        for page in p["pages"]:
            try:
                PARSERS[page["parser"]](fetch(page["url"], args.cache), page["url"], out, problems)
            except Exception as e:  # 页面改版等：记为待核对
                problems.append(f"{page['url']}：解析出错 {type(e).__name__}: {e}")
        result["programmes"][p["id"]] = {"name": p["name"], "fields": out, "problems": problems}

    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    json.dump(result, open(os.path.join(HERE, "out", "hkbu.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    expected = json.load(open(os.path.join(HERE, "expected_hkbu.json"), encoding="utf-8"))
    diffs = compare(result, expected)
    probs = [(pid, x) for pid, v in result["programmes"].items() for x in v["problems"]]
    print(f"列表页项目 {result['列表页项目数']} 个；其中配置里没有的 {result['列表页有、配置里没有的项目数']} 个")
    for pid, x in probs:
        print("待核对", pid, x)
    for d in diffs:
        print("不一致", d)
    print(f"核对：{sum(len(v) for k, v in expected.items() if not k.startswith("_"))} 项，不一致 {len(diffs)} 项，待核对 {len(probs)} 项")
    sys.exit(1 if diffs or probs else 0)


if __name__ == "__main__":
    main()
