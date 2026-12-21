"""OCR 引擎比较（Q-239）：虚构样本，指标为关键数字逐字读对、字符错误率、单页耗时、峰值内存。
用法：
  uv run python lab/ocr-compare/compare.py run tesseract|rapidocr   # 单个引擎，结果写 results/<引擎>.json
  uv run python lab/ocr-compare/compare.py deepseek                  # 看图大模型（计费；结果缓存在 samples/*.deepseek.txt）
  uv run python lab/ocr-compare/compare.py report                    # 汇总
各引擎在独立子进程中运行，由 /usr/bin/time -l 量峰值内存（含模型加载）。"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
SAMPLES = HERE / "samples"
RESULTS = HERE / "results"
IMAGES = sorted(p for p in SAMPLES.iterdir() if p.suffix in (".png", ".jpg"))


def norm(t):
    return re.sub(r"\s+", "", t)


def cer(ref, out):
    a, b = norm(ref), norm(out)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1] / max(1, len(a))


def engine(name):
    if name == "tesseract":
        return lambda p: subprocess.run(["tesseract", str(p), "-", "-l", "chi_sim+eng"], capture_output=True, text=True).stdout
    if name.startswith("rapidocr"):
        from rapidocr import RapidOCR
        params = {}
        if name == "rapidocr-all":
            params = {"Global.text_score": 0.0}  # 不丢低置信度的行，置信度另外记下
        if name == "rapidocr-2t":  # 模拟 2 核服务器：限 2 个线程
            params = {"EngineConfig.onnxruntime.intra_op_num_threads": 2, "EngineConfig.onnxruntime.inter_op_num_threads": 1}
        if name == "rapidocr-medium":
            from rapidocr import ModelType
            params = {"Det.model_type": ModelType.MEDIUM, "Rec.model_type": ModelType.MEDIUM}  # 首次使用时下载模型
        ocr = RapidOCR(params=params)

        def read(p):
            r = ocr(str(p))
            read.scores = [round(float(x), 3) for x in (r.scores or ())]
            return "\n".join(r.txts or ())
        read.scores = []
        return read
    raise SystemExit(f"未知引擎 {name}")


def run(name):
    t0 = time.perf_counter()
    read = engine(name)
    load = time.perf_counter() - t0
    out = {"load_s": round(load, 2), "pages": {}}
    for p in IMAGES:
        t = time.perf_counter()
        text = read(p)
        out["pages"][p.stem] = {"text": text, "seconds": round(time.perf_counter() - t, 2),
                                "scores": getattr(read, "scores", None)}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def measured(name):
    r = subprocess.run(["/usr/bin/time", "-l", sys.executable, __file__, "_run", name], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    rss = int(re.search(r"(\d+)\s+maximum resident set size", r.stderr).group(1))
    data = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
    data["peak_mb"] = round(rss / 1024 / 1024)  # macOS 以字节计
    (RESULTS / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def deepseek():
    """经 evals/baseline/.env 的接口看图（不打印密钥）；已缓存的样本不再调用。"""
    root = HERE.parents[1]
    sys.path.insert(0, str(root))
    import psycopg
    from server import llm
    from server.db.migrate import migrate
    env = {}
    for line in (root / "evals/baseline/.env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    price = [float(re.sub(r"[^0-9.]", "", env.get(k, "").split("/")[0]) or 0) for k in ("BASELINE_PRICE_IN", "BASELINE_PRICE_OUT")]
    cfg = llm.Config(env["BASELINE_BASE_URL"].rstrip("/"), env["BASELINE_API_KEY"], {"default": env["AGENT_MODEL"]}, *price, timeout=120)
    admin = "postgresql://apply:apply-local@127.0.0.1:54329/apply"
    with psycopg.connect(admin, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = 'llm_probe'").fetchone():
            c.execute("CREATE DATABASE llm_probe")
    url = admin.rsplit("/", 1)[0] + "/llm_probe"
    migrate(url)
    L = llm.Llm(cfg, url)
    calls = 0
    for p in IMAGES:
        cache = SAMPLES / f"{p.stem}.deepseek.txt"
        if cache.exists():
            continue
        t = time.perf_counter()
        text, usage = L.vision_text("vision_parse", p.read_bytes(), "image/png" if p.suffix == ".png" else "image/jpeg", None)
        cache.write_text(text, encoding="utf-8")
        calls += 1
        print(p.stem, round(time.perf_counter() - t, 1), "s", usage)
    print("调用次数", calls)


def report():
    rows = []
    engines = sorted(p.stem for p in RESULTS.glob("*.json"))
    for e in engines + ["deepseek"]:
        data = json.loads((RESULTS / f"{e}.json").read_text(encoding="utf-8")) if e != "deepseek" else {"pages": {
            p.stem: {"text": (SAMPLES / f"{p.stem}.deepseek.txt").read_text(encoding="utf-8"), "seconds": None}
            for p in IMAGES if (SAMPLES / f"{p.stem}.deepseek.txt").exists()}}
        for p in IMAGES:
            page = data["pages"].get(p.stem)
            if page is None:
                continue
            ref = (SAMPLES / f"{p.stem}.txt").read_text(encoding="utf-8")
            keys = [k for k in (SAMPLES / f"{p.stem}.keys").read_text(encoding="utf-8").split("\n") if k]
            # 按出现次数计：同一关键项出现两次（如听力与总分都是 7.5）就要读对两次
            miss = [k for k in dict.fromkeys(keys) if norm(page["text"]).count(norm(k)) < keys.count(k)]
            miss = [m for k in miss for m in [k] * (keys.count(k) - min(keys.count(k), norm(page["text"]).count(norm(k))))]
            rows.append((e, p.stem, len(keys) - len(miss), len(keys), cer(ref, page["text"]), page["seconds"], miss))
        if e != "deepseek":
            print(f"{e}: 加载 {data['load_s']} s，峰值内存 {data.get('peak_mb')} MB")
    print()
    print("| 引擎 | 样本 | 关键项读对 | 字符错误率 | 耗时 s | 读错或漏掉的关键项 |")
    print("|---|---|---|---|---|---|")
    for e, s, ok, n, c, sec, miss in rows:
        print(f"| {e} | {s} | {ok}/{n} | {c:.1%} | {sec if sec is not None else '—'} | {'、'.join(miss)} |")
    print()
    print("| 引擎 | 关键项读对（合计） | 平均字符错误率 |")
    print("|---|---|---|")
    for e in engines + ["deepseek"]:
        rs = [r for r in rows if r[0] == e]
        if rs:
            print(f"| {e} | {sum(r[2] for r in rs)}/{sum(r[3] for r in rs)} | {sum(r[4] for r in rs) / len(rs):.1%} |")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "_run":
        run(sys.argv[2])
    elif cmd == "run":
        measured(sys.argv[2])
    elif cmd == "deepseek":
        deepseek()
    elif cmd == "report":
        report()
