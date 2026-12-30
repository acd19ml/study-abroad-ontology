"""定义检索的方案比较（语义服务设计 5.4，Q-335、Q-336）。各方案用同一份评测集；不调用大模型，不发送任何数据。

用法：HF_HUB_OFFLINE=1 EMBED_MODEL=var/models/bge-small-zh-v1.5 uv run --with sentence-transformers --with jieba python evals/retrieval/compare.py [--pool]
--pool：列出各方案前几个中还没有标过的定义，打乱次序，不写出自哪种方案和名次，供补标。加入新方案后先补标再比较。
模型取自本机缓存。慢的结果存在 var/retrieval/，评测集的说法或业务语义模型变了会重算。只有要重新选方案时才运行；平时用 check.py。
"""
import hashlib
import itertools
import json
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evals.retrieval.check import halves, load, queries  # noqa: E402
from evals.retrieval.metrics import holm, mcnemar, measure, randomized  # noqa: E402
from server.semantic import ASIDE, LIMIT, _strings, bigrams  # noqa: E402
from server.semantic.vectors import QUERY, Encoder  # noqa: E402

NOW = "现在的方法"
MODELS = {"gte-small-zh": ("thenlper/gte-small-zh", "", ""), "bge-base-zh-v1.5": ("BAAI/bge-base-zh-v1.5", QUERY, ""),
          "multilingual-e5-small": ("intfloat/multilingual-e5-small", "query: ", "passage: ")}  # 模型、查询的前缀、文字的前缀
FULL = "bge-small-zh-v1.5，没有量化"  # 只看量化的影响，不参加比较
KS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30, 50)
DEEP = 15  # 现在的方法补标到第几个，供看 k 的变化


class Model:
    """换一个向量模型，其余照服务的代码。"""
    def __init__(self, name: str, ask: str, say: str):
        from sentence_transformers import SentenceTransformer
        self.model, self.ask, self.say, self.name = SentenceTransformer(name, device="cpu"), ask, say, name

    def texts(self, texts):
        return self.model.encode([self.say + t for t in texts], normalize_embeddings=True)

    def query(self, text):
        return self.model.encode(self.ask + text, normalize_embeddings=True)


class BM25:
    """分字段的 BM25：每个字段单独算，按权重相加。idf 与 Lucene 相同。"""
    def __init__(self, docs):
        self.tf = [{i: Counter(f[n]) for i, f in docs.items()} for n in range(2)]
        self.idf, self.avg = [], []
        for tf in self.tf:
            df = Counter(t for c in tf.values() for t in c)
            self.idf.append({t: math.log(1 + (len(tf) - n + .5) / (n + .5)) for t, n in df.items()})
            self.avg.append(sum(sum(c.values()) for c in tf.values()) / len(tf))

    def rank(self, terms, k1, b, name):
        s = {}
        for w, tf, idf, avg in zip((name, 1), self.tf, self.idf, self.avg):
            for i, c in tf.items():
                x = sum(idf[t] * c[t] / (c[t] + k1 * (1 - b + b * sum(c.values()) / avg)) for t in terms if t in c)
                if x:
                    s[i] = s.get(i, 0) + w * x
        return sorted(s, key=lambda i: (-s[i], i))


def fused(words, near, k, weight, top=50):
    """加权的 RRF：words 一路乘以 weight。"""
    s = {}
    for w, ids in ((weight, words), (1, near)):
        for r, i in enumerate(ids[:top], 1):
            s[i] = s.get(i, 0) + w / (k + r)
    return sorted(s, key=lambda i: (-s[i], i))


BM25_GRID = [dict(cut=c, k1=k1, b=b, name=n) for c, k1, b, n in itertools.product(("两字", "jieba"), (0.6, 1.2, 2.0), (0.0, 0.25, 0.5, 0.75), (1, 2, 4))]
RRF_GRID = [dict(k=k, weight=w) for k, w in itertools.product((10, 20, 60, 100), (0.1, 0.25, 0.5, 1))]


def ranks(qs: list[str]) -> tuple[dict, dict]:
    """各方案对每个说法的前 50 个，和一次的耗时。"""
    import jieba
    jieba.setLogLevel(60)
    plain, now = load(None), load(Encoder.from_env())
    kept = ROOT / "var/retrieval" / (hashlib.sha256(json.dumps([plain.version, now.encoder.name, qs, sorted(plain.nodes)]).encode()).hexdigest()[:16] + ".json")
    if kept.is_file():
        return tuple(json.loads(kept.read_text(encoding="utf-8")))
    nodes = {i: n for i, n in plain.nodes.items() if n["kind"] not in ASIDE}
    names = {i: "\n".join([plain.full_name(i), *n["aliases"]]) for i, n in nodes.items()}
    says = {i: "\n".join(_strings({k: v for k, v in n["fields"].items() if not k.endswith("check")})) for i, n in nodes.items()}
    cut = {"两字": lambda text: [t for part in text.split("\n") for t in bigrams(part)],
           "jieba": lambda text: [w.lower() for w in jieba.cut_for_search(text) if w.strip() and w not in "，。、？！：；“”（）()=./"]}
    index = {c: BM25({i: (f(names[i]), f(says[i])) for i in nodes}) for c, f in cut.items()}
    exact = {q: [c["id"] for c in plain.locate(q)["candidates"] if c["why"] != "文字相近"] for q in qs}  # 完全相同的总在最前
    out, ms = {}, {}

    def run(name, f):
        f("预热")
        t = time.perf_counter()
        out[name] = {q: (exact[q] + [i for i in f(q) if i not in exact[q]])[:50] for q in qs}
        ms[name] = (time.perf_counter() - t) * 1000 / len(qs)
        print(f"{name}：{ms[name]:.1f} 毫秒", file=sys.stderr)

    def located(s):
        return lambda q: [c["id"] for c in s.locate(q, limit=50)["candidates"]]
    run(NOW, located(now))
    run("字面", located(plain))
    for g in BM25_GRID:
        out[json.dumps(g)] = {q: (exact[q] + [i for i in index[g["cut"]].rank(cut[g["cut"]](q), g["k1"], g["b"], g["name"]) if i not in exact[q]])[:50] for q in qs}
    for name, spec in {**MODELS, FULL: ("BAAI/bge-small-zh-v1.5", QUERY, "")}.items():
        d = json.loads((ROOT / "server/projection/data/projection.json").read_text(encoding="utf-8"))
        run(name, located(type(plain)(d["semantic"], d["version"], encoder=Model(*spec))))
    from sentence_transformers import CrossEncoder
    judge = CrossEncoder("BAAI/bge-reranker-base", device="cpu", max_length=256)

    def rerank(q):
        pool = located(now)(q)[:30]
        cards = [f"{names[i].replace(chr(10), '、')}（{nodes[i]['kind']}）：{plain.text(i)}" for i in pool]
        return [i for _, i in sorted(zip((-judge.predict([(q, c) for c in cards])).tolist(), pool))]
    run("重排", rerank)
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps([out, ms], ensure_ascii=False), encoding="utf-8")
    return out, ms


def tuned(qs: list[dict], part: dict, options: list) -> tuple[dict, dict]:
    """在一半说法上选参数，用在另一半上，再交换。options：[(参数, {说法: 名次})]。返回各说法的名次和两次选中的参数。"""
    got, chose = {}, {}
    for side in ("dev", "test"):
        def score(ranked, of=[q for q in qs if part[q["q"]] == side]):
            rows = [measure(ranked[q["q"]], set(q["main"]), set(q["related"]), LIMIT) for q in of]
            return sum(r["hit"] for r in rows), sum(r["mrr"] for r in rows)
        chose[side], best = max(options, key=lambda o: score(o[1]))
        got |= {q["q"]: best[q["q"]] for q in qs if part[q["q"]] != side}
    return got, chose


def main():
    all_qs = queries()
    out, ms = ranks([q["q"] for q in all_qs])
    part, qs = halves(all_qs), [q for q in all_qs if q["main"]]
    words = [(g, out[json.dumps(g)]) for g in BM25_GRID]
    bm25, bm25_chose = tuned(qs, part, words)
    mix = {side: [(g, {q["q"]: fused(out[json.dumps(bm25_chose[side])][q["q"]], out[NOW][q["q"]], **g) for q in qs}) for g in RRF_GRID] for side in ("dev", "test")}
    rrf, rrf_chose = {}, {}
    for side in mix:  # 融合时的 BM25 也用这一半选出的参数
        got, chose = tuned(qs, part, mix[side])
        rrf |= {k: v for k, v in got.items() if part[k] != side}
        rrf_chose[side] = chose[side]
    ways = {NOW: out[NOW], "字面": out["字面"], "BM25，调过参数": bm25, "加权 RRF，调过参数": rrf, "重排": out["重排"], **{m: out[m] for m in MODELS}}
    usual = out[json.dumps(dict(cut="两字", k1=1.2, b=0.75, name=2))]
    aside = {FULL: out[FULL], "RRF，常用参数（k 60，权重相同）": {q["q"]: fused(usual[q["q"]], out[NOW][q["q"]], k=60, weight=1) for q in qs}}

    if "--pool" in sys.argv:
        sem, dice = load(None), random.Random(336)
        for q in qs:
            seen = {i for w in (*ways.values(), *aside.values(), usual, out[json.dumps(dict(cut="jieba", k1=1.2, b=0.75, name=2))]) for i in w[q["q"]][:LIMIT]}
            left = sorted((seen | set(out[NOW][q["q"]][:DEEP])) - set(q["main"]) - set(q["related"]))
            dice.shuffle(left)
            print(f"\n{q['q']}\n  " + "；".join(f"{i.replace('.apply.', ':')} {sem.full_name(i)}" for i in left))
        return

    def table(ranked, k):
        rows = [measure(ranked[q["q"]], set(q["main"]), set(q["related"]), k) for q in qs]
        return rows, {m: sum(r[m] for r in rows) / len(rows) for m in rows[0]}
    base, _ = table(out[NOW], LIMIT)
    print(f"选中的参数。BM25：{bm25_chose}；RRF：{rrf_chose}\n\n| 方案 | 字面相同 | 说法不同 | 描述 | 命中率 | MRR | 无关条数 | 召回率 | 只有它找到 | 只有现在的找到 | 命中率的 p | MRR 的 p |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
    tests = {name: mcnemar([r["hit"] for r in table(w, LIMIT)[0]], [r["hit"] for r in base]) for name, w in ways.items() if name != NOW}
    ps = dict(zip(tests, holm([t[2] for t in tests.values()])))
    order = dict(zip(tests, holm([randomized([r["mrr"] for r in table(ways[n], LIMIT)[0]], [r["mrr"] for r in base]) for n in tests])))
    for name, w in {**ways, **aside}.items():
        rows, mean = table(w, LIMIT)
        kinds = [[r["hit"] for r, q in zip(rows, qs) if q["how"] == how] for how in ("literal", "paraphrase", "describe")]
        more = f"{tests[name][0]} | {tests[name][1]} | {tests[name][2]:.3f} → {ps[name]:.3f} | {order[name]:.3f}" if name in tests else "— | — | — | —"
        print(f"| {name} | " + " | ".join(f"{sum(x):.0f}/{len(x)}" for x in kinds) + f" | {sum(r['hit'] for r in rows):.0f}/{len(rows)}（{mean['hit']:.0%}） | {mean['mrr']:.2f} | {mean['noise']:.1f} | {mean['recall']:.0%} | {more} |")
    print("\n耗时：" + "；".join(f"{k} {v:.0f} 毫秒" for k, v in ms.items()))
    print("\n| k | 命中率 | 比上一档多找到 | 无关条数 | 召回率 |\n|---|---|---|---|---|")
    last = None
    for k in KS:
        rows, mean = table(out[NOW], k)
        n = sum(r["hit"] for r in rows)
        print(f"| {k} | {n:.0f}/{len(rows)}（{mean['hit']:.0%}） | {'—' if last is None else f'{n - last:.0f}'} | {mean['noise']:.1f} | {mean['recall']:.0%} |")
        last = n


if __name__ == "__main__":
    main()
