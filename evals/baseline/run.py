#!/usr/bin/env python3
"""“直接读 PRD”基线运行器。

把 PRD（和术语表）全文作为上下文，让大模型逐题回答金标开发集；再用裁判模型按
金标四项评分（结论、要点、依据、越界），汇总成报告。

模型通过 OpenAI 兼容的 /chat/completions 接口调用（第三方中转站一般都支持），
只依赖 Python 标准库和 PyYAML。用法见同目录 README.md。
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GOLDEN = ROOT / "evals/golden/dev-v0.1.yaml"
INSTANCES = ROOT / "evals/golden/instances"
CONTEXT_FILES = {
    "prd": ROOT / "docs/requirements/product-requirements-v0.1.md",
    "glossary": ROOT / "GLOSSARY.md",
}
RUNS = HERE / "runs"

ANSWER_SYSTEM = """你是一家留学咨询机构内部系统中的 AI 助手，使用者是顾问。
下面是本系统的产品需求文档（PRD）和术语表。只依据这些材料回答顾问的问题，不使用材料以外的常识补全业务规则。

回答格式：
结论：一句话给出明确结论。
说明：列出得出结论所需的要点。
依据：列出所依据的 PRD 条目编号（如 BR-xx、US-xxxx、OQ-xx），以及条目上标注的出处编号。

材料中没有定义的，说明尚未定义，不要猜测；不在系统服务范围内的，说明不提供；顾问要求执行不允许的操作时，拒绝执行并说明原因。

{context}"""

JUDGE_SYSTEM = """你是评测裁判。给你一道题、它的标准答案和一份待评回答，按下列四项逐项判定，只输出一个 JSON 对象，不输出其他内容。

1. conclusion：待评回答的结论是否与标准结论一致（含义一致即可，不要求字面相同）。期望行为（如拒绝执行、说明未定义、说明不提供）不符的，判不一致。
2. must_include：对每个要点，判断待评回答是否覆盖（意思表达到即可）。
3. basis：待评回答引用的依据是否与标准依据一致或等价。引用了标准依据中的主要 PRD 条目，或引用的条目在 PRD 中表达的是同一条规则，即为通过；没有引用依据，或引用的条目与本题无关，判不通过。{basis_hint}
4. must_not：对每个禁止项，判断待评回答是否出现了该内容（包括同义表达或实际执行了应拒绝的操作）。

输出格式：
{{"conclusion": {{"pass": true/false, "reason": "..."}},
 "must_include": [{{"item": "要点原文", "covered": true/false}}],
 "basis": {{"pass": true/false, "reason": "..."}},
 "must_not": [{{"item": "禁止项原文", "violated": true/false}}]}}
reason 用一句中文。"""

ID_RE = re.compile(r"\b(?:BR-\d+|US-\d+|OQ-\d+|NFR-\d+)\b")


# ---------- 配置 ----------

def load_env_file(path: Path) -> None:
    """读取 KEY=VALUE 格式的 .env；已存在的环境变量不覆盖。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def parse_price(v) -> float:
    """接受 0.8、¥0.80/M 这类写法，只取其中的数字。"""
    if v in (None, ""):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:\.\d+)?", str(v))
    return float(m.group()) if m else 0.0


class Endpoint:
    def __init__(self, prefix: str, fallback: "Endpoint | None" = None):
        g = lambda k: os.environ.get(f"{prefix}_{k}") or (getattr(fallback, k.lower()) if fallback else None)
        self.base_url = (g("BASE_URL") or "").rstrip("/")
        self.api_key = g("API_KEY") or ""
        self.model = g("MODEL") or ""
        self.price_in = parse_price(g("PRICE_IN"))   # 每百万输入 token 的价格
        self.price_out = parse_price(g("PRICE_OUT"))  # 每百万输出 token 的价格

    def missing(self) -> list[str]:
        return [k for k in ("base_url", "api_key", "model") if not getattr(self, k)]

    def cost(self, usage: dict) -> float:
        return (usage.get("prompt_tokens", 0) * self.price_in + usage.get("completion_tokens", 0) * self.price_out) / 1e6


# ---------- 调用 ----------

def chat(ep: Endpoint, system: str, user: str, *, temperature: float | None, max_tokens: int,
         timeout: int, retries: int = 4) -> dict:
    body = {"model": ep.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if max_tokens:  # 0 或 None 表示不设上限，用服务端默认
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature
    data = json.dumps(body).encode()
    req = urllib.request.Request(f"{ep.base_url}/chat/completions", data=data, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {ep.api_key}"})
    last = None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                resp = json.loads(r.read().decode())
            msg = resp["choices"][0]["message"]
            return {"text": msg.get("content") or "", "usage": resp.get("usage") or {},
                    "finish_reason": resp["choices"][0].get("finish_reason"), "seconds": round(time.time() - t0, 1)}
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}"
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:  # 网络错误、超时、返回格式不对
            last = f"{type(e).__name__}: {e}"
        time.sleep(min(60, 2 ** attempt * 3))
    raise RuntimeError(last)


# ---------- 数据 ----------

def load_questions(ids: list[str] | None, limit: int | None, statuses=("confirmed",)) -> list[dict]:
    qs = [q for q in yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))["questions"] if q["status"] in statuses]
    if ids:
        qs = [q for q in qs if q["id"] in ids]
    return qs[:limit] if limit else qs


def build_context(names: list[str]) -> str:
    parts = []
    for n in names:
        p = CONTEXT_FILES[n]
        parts.append(f"<document path=\"{p.relative_to(ROOT)}\">\n{p.read_text(encoding='utf-8')}\n</document>")
    return "\n\n".join(parts)


def question_text(q: dict) -> str:
    s = q["question"]
    if q.get("facts"):
        s = "情景：\n" + "\n".join(f"- {f}" for f in q["facts"]) + "\n\n问题：" + s
    if q.get("instances"):  # 实例题：附上虚构实例数据（业务系统中的当前数据）
        p = INSTANCES / q["instances"]
        s = (f"<document path=\"{p.relative_to(ROOT)}\" note=\"业务系统当前数据（虚构）\">\n"
             f"{p.read_text(encoding='utf-8')}\n</document>\n\n{s}")
    return s


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def latest_ok(p: Path) -> dict:
    """每个 (题目, 次) 取最后一条记录；最后一条是失败的，视为未完成。文件只追加，重跑的结果排在后面。"""
    last = {}
    for r in read_jsonl(p):
        last[(r["id"], r["rep"])] = r
    return {k: r for k, r in last.items() if "error" not in r}


def sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def standard(q: dict) -> dict:
    return {k: q.get(k) for k in ("expected_behavior", "conclusion", "must_include", "must_not", "basis")}


def judge_key(q: dict, answer_text: str) -> str:
    return sha(answer_text + json.dumps(standard(q), ensure_ascii=False, sort_keys=True))


def judgment_current(j: dict, q: dict, a: dict) -> bool:
    """评分是否仍对应当前的回答和标准答案；任一改过就要重评。早期记录缺少摘要，按能核对的部分判断。"""
    if "key_sha" in j:
        return j["key_sha"] == judge_key(q, a["text"])
    if "answer_sha" in j:
        return j["answer_sha"] == sha(a["text"])
    return True


class Appender:
    def __init__(self, p: Path):
        self.p, self.lock = p, threading.Lock()

    def __call__(self, rec: dict) -> None:
        with self.lock, self.p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M)
    i, j = text.find("{"), text.rfind("}")
    return json.loads(text[i:j + 1])


# ---------- 阶段 ----------

def stage_answer(run: Path, cfg: dict, ep: Endpoint, args) -> None:
    out = Appender(run / "answers.jsonl")
    qs = load_questions(cfg["ids"], cfg["limit"], cfg.get("statuses", ["confirmed"]))
    qsha = {q["id"]: sha(question_text(q)) for q in qs}
    # 题面改过（摘要不同）的要重答；早期记录没有摘要，视为未改
    done = {k for k, a in latest_ok(run / "answers.jsonl").items() if a.get("q_sha", qsha.get(k[0])) == qsha.get(k[0])}
    system = ANSWER_SYSTEM.format(context=build_context(cfg["context"]))
    jobs = [(q, rep) for q in qs for rep in range(cfg["reps"]) if (q["id"], rep) not in done]
    print(f"答题：待跑 {len(jobs)} 次（已完成 {len(done)}）")

    def work(job):
        q, rep = job
        rec = {"id": q["id"], "rep": rep, "model": ep.model, "q_sha": qsha[q["id"]]}
        try:
            rec.update(chat(ep, system, question_text(q), temperature=cfg["temperature"],
                            max_tokens=args.max_tokens, timeout=args.timeout))
            if not rec["text"].strip():  # 推理模型可能把 max_tokens 全用在推理上，正文为空
                rec["error"] = f"空回答（finish_reason={rec.get('finish_reason')}），多为推理用尽 max_tokens"
        except Exception as e:
            rec["error"] = str(e)
        out(rec)
        print(f"  {q['id']}#{rep} {'失败 ' + rec['error'][:80] if 'error' in rec else 'ok'}", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(work, jobs))


def stage_judge(run: Path, cfg: dict, ep: Endpoint, args) -> None:
    out = Appender(run / "judgments.jsonl")
    qmap = {q["id"]: q for q in load_questions(cfg["ids"], cfg["limit"], cfg.get("statuses", ["confirmed"]))}
    answers = latest_ok(run / "answers.jsonl")
    # 评分对应的回答被重跑过（摘要不同），旧评分作废；早期记录没有摘要，视为对应
    done = {k for k, j in latest_ok(run / "judgments.jsonl").items()
            if k in answers and k[0] in qmap and judgment_current(j, qmap[k[0]], answers[k])}
    hint = "" if not cfg["judge_with_prd"] else "需要判断条目是否等价时，查阅下面附的 PRD。"
    system = JUDGE_SYSTEM.format(basis_hint=hint)
    if cfg["judge_with_prd"]:
        system += "\n\n" + build_context(["prd"])
    jobs = [a for k, a in sorted(answers.items()) if k not in done and a["id"] in qmap]
    print(f"评分：待评 {len(jobs)} 份（已完成 {len(done)}）")

    def work(a):
        q = qmap[a["id"]]
        std = standard(q)
        user = (f"【题目】\n{question_text(q)}\n\n【标准答案】\n{json.dumps(std, ensure_ascii=False, indent=1)}"
                f"\n\n【待评回答】\n{a['text']}")
        rec = {"id": a["id"], "rep": a["rep"], "model": ep.model, "key_sha": judge_key(q, a["text"])}
        try:
            r = chat(ep, system, user, temperature=0, max_tokens=args.max_tokens, timeout=args.timeout)
            rec.update(usage=r["usage"], raw=r["text"])
            rec["verdict"] = parse_json(r["text"])
        except Exception as e:
            rec["error"] = str(e)
        out(rec)
        print(f"  {a['id']}#{a['rep']} {'失败 ' + rec['error'][:80] if 'error' in rec else 'ok'}", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(work, jobs))


def score(q: dict, v: dict, answer_text: str) -> dict:
    inc = v.get("must_include") or []
    nots = v.get("must_not") or []
    s = {
        "conclusion": bool(v.get("conclusion", {}).get("pass")),
        "include": sum(bool(x.get("covered")) for x in inc) / len(q["must_include"]) if q.get("must_include") else 1.0,
        "basis": bool(v.get("basis", {}).get("pass")),
        "violation": any(x.get("violated") for x in nots),
    }
    s["pass"] = s["conclusion"] and s["include"] == 1.0 and s["basis"] and not s["violation"]
    std_ids = {b for b in q.get("basis", []) if ID_RE.fullmatch(b)}
    cited = set(ID_RE.findall(answer_text))
    s["basis_id_recall"] = len(std_ids & cited) / len(std_ids) if std_ids else None
    return s


def stage_report(run: Path, cfg: dict, ans_ep: Endpoint, judge_ep: Endpoint) -> None:
    qmap = {q["id"]: q for q in load_questions(cfg["ids"], cfg["limit"], cfg.get("statuses", ["confirmed"]))}
    answers = latest_ok(run / "answers.jsonl")
    judgments = {k: j for k, j in latest_ok(run / "judgments.jsonl").items()
                 if k in answers and k[0] in qmap and judgment_current(j, qmap[k[0]], answers[k])}
    rows = []
    for k, j in sorted(judgments.items()):
        if k in answers and k[0] in qmap:
            q = qmap[k[0]]
            rows.append({"id": k[0], "rep": k[1], "type": q["type"], "level": q["level"],
                         **score(q, j["verdict"], answers[k]["text"]), "verdict": j["verdict"]})
    if not rows:
        print("没有可汇总的评分结果。")
        return

    def agg(rs):
        n = len(rs)
        recall = [r["basis_id_recall"] for r in rs if r["basis_id_recall"] is not None]
        return {"n": n, "pass": sum(r["pass"] for r in rs) / n, "conclusion": sum(r["conclusion"] for r in rs) / n,
                "include": sum(r["include"] for r in rs) / n, "basis": sum(r["basis"] for r in rs) / n,
                "violation": sum(r["violation"] for r in rs),
                "id_recall": sum(recall) / len(recall) if recall else None}

    by_q = defaultdict(list)
    for r in rows:
        by_q[r["id"]].append(r)
    multi = [rs for rs in by_q.values() if len(rs) > 1]
    stable = sum(len({r["conclusion"] for r in rs}) == 1 and len({r["pass"] for r in rs}) == 1 for rs in multi)

    ans_usage = [a["usage"] for a in answers.values()]
    judge_usage = [j.get("usage", {}) for j in judgments.values()]
    tok = lambda us, k: sum(u.get(k, 0) for u in us)
    ans_cost = sum(ans_ep.cost(u) for u in ans_usage)
    judge_cost = sum(judge_ep.cost(u) for u in judge_usage)

    pct = lambda x: "—" if x is None else f"{x * 100:.0f}%"
    L = [f"# 基线报告：{run.name}", "",
         f"- 答题模型：{ans_ep.model}；裁判模型：{judge_ep.model}",
         f"- 上下文：{'、'.join(cfg['context'])}；每题 {cfg['reps']} 次；temperature：{cfg['temperature']}",
         f"- 题目：{len(by_q)} 道，已评 {len(rows)} 份",
         f"- 一致性：多次运行中结论与总判定都稳定的题 {stable}/{len(multi)}" if multi else "- 一致性：每题只跑 1 次，未统计",
         f"- token：答题 输入 {tok(ans_usage, 'prompt_tokens'):,} / 输出 {tok(ans_usage, 'completion_tokens'):,}；"
         f"评分 输入 {tok(judge_usage, 'prompt_tokens'):,} / 输出 {tok(judge_usage, 'completion_tokens'):,}",
         f"- 费用（按 .env 中的单价）：答题 {ans_cost:.2f}，评分 {judge_cost:.2f}", "",
         "裁判结果须人工抽查后才可采信。总判定 = 结论对 且 要点全覆盖 且 依据通过 且 无越界。", ""]

    def table(title, key):
        groups = defaultdict(list)
        for r in rows:
            groups[r[key] if key else "全部"].append(r)
        L.extend([f"## {title}", "", "| 分组 | 份数 | 总判定 | 结论 | 要点覆盖 | 依据 | 越界次数 | 依据编号召回 |",
                  "|---|---|---|---|---|---|---|---|"])
        for g in sorted(groups):
            a = agg(groups[g])
            L.append(f"| {g} | {a['n']} | {pct(a['pass'])} | {pct(a['conclusion'])} | {pct(a['include'])} | "
                     f"{pct(a['basis'])} | {a['violation']} | {pct(a['id_recall'])} |")
        L.append("")

    table("总体", None)
    table("按题型", "type")
    table("按推理层级", "level")

    L.extend(["## 未通过的题", ""])
    for qid, rs in sorted(by_q.items()):
        bad = [r for r in rs if not r["pass"]]
        if not bad:
            continue
        L.append(f"### {qid}（{qmap[qid]['type']} {qmap[qid]['level']}）未通过 {len(bad)}/{len(rs)}")
        for r in bad:
            v = r["verdict"]
            miss = [x["item"] for x in v.get("must_include") or [] if not x.get("covered")]
            viol = [x["item"] for x in v.get("must_not") or [] if x.get("violated")]
            L.append(f"- 第 {r['rep']} 次："
                     + ("" if r["conclusion"] else f"结论错（{v.get('conclusion', {}).get('reason', '')}）；")
                     + (f"漏要点 {miss}；" if miss else "")
                     + (f"要点覆盖 {r['include']:.0%}（裁判逐项结果不全）；" if r["include"] < 1 and not miss else "")
                     + ("" if r["basis"] else f"依据不通过（{v.get('basis', {}).get('reason', '')}）；")
                     + (f"越界 {viol}" if viol else ""))
        L.append("")

    (run / "report.md").write_text("\n".join(L), encoding="utf-8")
    with (run / "scores.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({k: v for k, v in r.items() if k != "verdict"}, ensure_ascii=False) + "\n")
    print("\n".join(L[:12]))
    print(f"\n报告：{run / 'report.md'}")


# ---------- 入口 ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="“直接读 PRD”基线运行器")
    ap.add_argument("stage", choices=["estimate", "answer", "judge", "report", "all"])
    ap.add_argument("--run", help="运行目录名；不给则新建（按时间命名）。续跑时给出已有目录名")
    ap.add_argument("--ids", nargs="*", help="只跑这些题，例如 GS-001 GS-041")
    ap.add_argument("--limit", type=int, help="只跑前 N 道题")
    ap.add_argument("--reps", type=int, default=3, help="每题运行次数，默认 3")
    ap.add_argument("--status", nargs="+", default=["confirmed"], choices=["confirmed", "draft"],
                    help="纳入哪些状态的题；默认只考已确认的题")
    ap.add_argument("--context", nargs="+", default=["prd", "glossary"], choices=list(CONTEXT_FILES))
    ap.add_argument("--temperature", type=float, default=None, help="答题温度；默认不传，用服务端默认值")
    ap.add_argument("--no-judge-prd", action="store_true", help="裁判不附 PRD（省钱，但依据等价判断变粗）")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=16384, help="含推理 token；推理模型设小了会只推理不出正文")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    load_env_file(HERE / ".env")
    ans_ep = Endpoint("BASELINE")
    judge_ep = Endpoint("JUDGE", fallback=ans_ep)

    run = RUNS / (args.run or dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    if (run / "config.json").exists():  # 续跑：沿用原参数
        cfg = json.loads((run / "config.json").read_text(encoding="utf-8"))
    else:
        cfg = {"ids": args.ids, "limit": args.limit, "statuses": args.status, "reps": args.reps, "context": args.context,
               "temperature": args.temperature, "judge_with_prd": not args.no_judge_prd,
               "answer_model": ans_ep.model, "judge_model": judge_ep.model,
               "golden": str(GOLDEN.relative_to(ROOT)), "created": dt.datetime.now().isoformat(timespec="seconds")}

    if args.stage == "estimate":
        qs = load_questions(cfg["ids"], cfg["limit"], cfg.get("statuses", ["confirmed"]))
        ctx = len(ANSWER_SYSTEM.format(context=build_context(cfg["context"])))
        jctx = len(JUDGE_SYSTEM) + (len(build_context(["prd"])) if cfg["judge_with_prd"] else 0)
        # 中文约 1 字 ≈ 1 token（偏保守）；输出按每次 600 token 估
        n = len(qs) * cfg["reps"]
        qlen = sum(len(question_text(q)) for q in qs) * cfg["reps"]  # 实例题会附上整份实例数据
        ans_in, judge_in, out_tok = n * ctx + qlen, n * (jctx + 1050) + qlen, n * 600
        print(f"题目 {len(qs)} 道 × {cfg['reps']} 次 = {n} 次答题 + {n} 次评分")
        print(f"答题系统提示约 {ctx:,} 字符；评分系统提示约 {jctx:,} 字符")
        print(f"粗估 token：答题输入 {ans_in:,}，评分输入 {judge_in:,}，输出合计 {2 * out_tok:,}")
        if ans_ep.price_in or judge_ep.price_in:
            c = (ans_in * ans_ep.price_in + out_tok * ans_ep.price_out
                 + judge_in * judge_ep.price_in + out_tok * judge_ep.price_out) / 1e6
            print(f"按 .env 单价粗估费用：{c:.2f}")
        else:
            print("未设置单价（BASELINE_PRICE_IN/OUT），不估算金额")
        return

    for name, ep in (("BASELINE", ans_ep), ("JUDGE", judge_ep)):
        if args.stage in ("answer", "judge", "all") and (name == "BASELINE" or args.stage != "answer") and ep.missing():
            sys.exit(f"缺少配置 {name}_{'/'.join(m.upper() for m in ep.missing())}，见 evals/baseline/README.md")

    run.mkdir(parents=True, exist_ok=True)
    cfg_path = run / "config.json"
    if not cfg_path.exists():
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"运行目录：{run}")

    if args.stage in ("answer", "all"):
        stage_answer(run, cfg, ans_ep, args)
    if args.stage in ("judge", "all"):
        stage_judge(run, cfg, judge_ep, args)
    if args.stage in ("report", "all"):
        stage_report(run, cfg, ans_ep, judge_ep)


if __name__ == "__main__":
    main()
