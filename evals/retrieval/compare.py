"""定义检索的方案对比（语义服务设计 5.4，Q-335）。各方案用同一份评测集；不调用大模型，不发送任何数据。

用法：HF_HUB_OFFLINE=1 EMBED_MODEL=var/models/bge-small-zh-v1.5 uv run --with sentence-transformers --with jieba python evals/retrieval/compare.py
“选用”一行直接调用服务的代码。原来的向量模型和重排模型取自本机缓存。只有要重新选方案时才运行；平时用 check.py。
"""
import math
import sys
import time
from collections import Counter
from math import comb
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.retrieval.check import halves, load, queries  # noqa: E402
from server.semantic import ASIDE, LIMIT, _strings, bigrams  # noqa: E402
from server.semantic.vectors import QUERY, Encoder  # noqa: E402


class BM25:
    """分字段的 BM25：每个字段单独算，按权重相加。idf 与 Lucene 相同。"""
    def __init__(self, docs, weights=(2.0, 1.0), k1=1.2, b=0.75):
        self.w, self.k1, self.b = weights, k1, b
        self.tf = [{i: Counter(f[n]) for i, f in docs.items()} for n in range(len(weights))]
        self.idf, self.avg = [], []
        for tf in self.tf:
            df = Counter(t for c in tf.values() for t in c)
            self.idf.append({t: math.log(1 + (len(tf) - n + .5) / (n + .5)) for t, n in df.items()})
            self.avg.append(sum(sum(c.values()) for c in tf.values()) / len(tf))

    def rank(self, terms):
        s = {}
        for w, tf, idf, avg in zip(self.w, self.tf, self.idf, self.avg):
            for i, c in tf.items():
                n = sum(c.values())
                x = sum(idf[t] * c[t] / (c[t] + self.k1 * (1 - self.b + self.b * n / avg)) for t in terms if t in c)
                if x:
                    s[i] = s.get(i, 0) + w * x
        return sorted(s, key=lambda i: (-s[i], i))


def fused(*lists, k=60, top=50):
    s = {}
    for ids in lists:
        for r, i in enumerate(ids[:top], 1):
            s[i] = s.get(i, 0) + 1 / (k + r)
    return sorted(s, key=lambda i: (-s[i], i))


def main():
    import jieba
    from sentence_transformers import CrossEncoder, SentenceTransformer
    jieba.setLogLevel(60)
    plain, chosen = load(None), load(Encoder.from_env())
    nodes = {i: n for i, n in plain.nodes.items() if n["kind"] not in ASIDE}
    ids = list(nodes)
    names = {i: "\n".join([plain.full_name(i), *n["aliases"]]) for i, n in nodes.items()}
    says = {i: "\n".join(_strings({k: v for k, v in n["fields"].items() if not k.endswith("check")})) for i, n in nodes.items()}
    cards = {i: f"{names[i].replace(chr(10), '、')}（{nodes[i]['kind']}）：{plain.text(i)}" for i in ids}

    def grams(text):
        return [t for part in text.split("\n") for t in bigrams(part)]

    def words(text):
        return [w.lower() for w in jieba.cut_for_search(text) if w.strip() and w not in "，。、？！：；“”（）()=./"]
    by_gram, by_word = (BM25({i: (cut(names[i]), cut(says[i])) for i in ids}) for cut in (grams, words))
    model, rer = SentenceTransformer("BAAI/bge-small-zh-v1.5", device="cpu"), CrossEncoder("BAAI/bge-reranker-base", device="cpu", max_length=256)
    vn, vc = (model.encode([f(i) for i in ids], normalize_embeddings=True) for f in (lambda i: names[i].replace("\n", "、"), cards.get))

    def dense(q, v):
        s = v @ model.encode(QUERY + q, normalize_embeddings=True)
        return [ids[j] for j in np.argsort(-s, kind="stable")]

    def rerank(q):
        pool = fused(by_gram.rank(grams(q)), dense(q, vc))[:30]
        return [i for _, i in sorted(zip(-rer.predict([(q, cards[i]) for i in pool]), pool))]

    def locate(s):
        return lambda q: [c["id"] for c in s.locate(q, limit=9999)["candidates"]]
    ways = {"字面：两字切词、idf 加权（没有向量模型时）": locate(plain), "BM25，两字切词": lambda q: by_gram.rank(grams(q)), "BM25，jieba 切词": lambda q: by_word.rank(words(q)),
            "向量，只用名称": lambda q: dense(q, vn), "向量，名称加含义": lambda q: dense(q, vc), "向量，两者相加": lambda q: dense(q, vn + vc),
            "BM25 与向量 RRF": lambda q: fused(by_gram.rank(grams(q)), dense(q, vn + vc)), "RRF 后重排": rerank, "选用：两个向量相加，int8 量化，名称含关键词的在前": locate(chosen)}
    qs = queries()
    part, wanted = halves(qs), [q for q in qs if q["want"]]
    base = None
    for name, f in ways.items():
        f("预热")
        t, rank = time.perf_counter(), {}
        for q in wanted:
            exact = [c["id"] for c in plain.locate(q["q"])["candidates"] if c["why"] != "文字相近"]  # 完全相同的总在最前
            got = exact + [i for i in f(q["q"]) if i not in exact]
            rank[q["q"]] = next((r for r, i in enumerate(got, 1) if i in q["want"]), None)
        ms = (time.perf_counter() - t) * 1000 / len(wanted)
        hit = {k: bool(r and r <= LIMIT) for k, r in rank.items()}
        base = base or hit

        def score(pick):
            of = [q["q"] for q in wanted if pick(q)]
            return f"{sum(hit[k] for k in of)}/{len(of)}"
        mrr = sum(1 / r for r in rank.values() if r and r <= LIMIT) / len(rank)
        more, less = (sum(a[k] and not b[k] for k in hit) for a, b in ((hit, base), (base, hit)))
        p = min(1, 2 * sum(comb(more + less, i) for i in range(min(more, less) + 1)) / 2 ** (more + less))
        print(f"{name}\n   字面相同 {score(lambda q: q['how'] == 'literal')}，说法不同 {score(lambda q: q['how'] == 'paraphrase')}，描述 {score(lambda q: q['how'] == 'describe')}；"
              f"调整用 {score(lambda q: part[q['q']] == 'dev')}，留出 {score(lambda q: part[q['q']] == 'test')}，全部 {score(lambda q: True)}，MRR {mrr:.2f}；"
              f"比第一行多 {more} 少 {less}（符号检验 p={p:.4f}）；{ms:.0f} ms")


if __name__ == "__main__":
    main()
