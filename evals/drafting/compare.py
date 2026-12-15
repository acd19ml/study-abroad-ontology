"""切片 2 待办 03：比较起草 PS 用的大模型（Q-149）。

原型脚本，只用于选模型，不是产品代码。读金标的起草题（evals/golden/ps-dev-v0.1.yaml 的 draft_items）、
实例数据和用户的 PS 编写标准（external-docs/个人陈述标准Wiki，通用标准 + 学生方向的方向标准），
让每个候选模型各起草若干次，输出存到 evals/drafting/runs/<run>/，供逐条核对硬要求和用户评判结论档。

用法：
  python3 evals/drafting/compare.py --dry-run                     # 不调用模型，只拼提示词并统计长度
  python3 evals/drafting/compare.py --models A,B,C --reps 2 --run r1
  python3 evals/drafting/compare.py --run r2   # 不传 --models 时用 .env 的 DRAFT_MODEL
接口与密钥沿用 evals/baseline/.env 的 BASELINE_BASE_URL、BASELINE_API_KEY。
"""
import argparse, json, os, re, sys, time, pathlib, threading
from concurrent.futures import ThreadPoolExecutor
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "baseline"))
import run as base  # noqa: E402  复用 Endpoint、chat、读 .env

WIKI = ROOT / "docs" / "ps-writing-standard"
DIRECTION_FILE = {"营销与品牌": "营销与品牌.md", "传媒与传播": "传媒与传播.md",
                  "创意产业与艺术管理": "创意产业与艺术管理.md", "文化遗产与文化管理": "文化遗产与文化管理.md"}

SYSTEM = """你是留学咨询机构的 PS 写作助手，为顾问起草学生申请香港授课型硕士的英文个人陈述（PS）。
官方的 PS 写作要求决定写什么（要点、顺序、作答方式、长度）；下面的 PS 编写标准（顾问维护）决定每件事怎样写好；优先顺序：官方要求 ＞ 真实性底线 ＞ 编写标准的质量要求。底线：只使用“学生背景事实”中记录的经历、成绩和目标，不添加没有记录的经历、职责、细节或数字，不夸大本人作用；缺少的资料明确列出，不编造。
按项目的 PS 写作要求作答：逐条覆盖写作要点，按官网的作答方式写（一篇完整的 PS，或按要点分别写回答），遵守长度上限。

=== PS 编写标准：通用标准 ===
{general}

=== PS 编写标准：方向标准（{direction}）===
{direction_text}
"""

USER = """请为下面的学生起草这个项目的英文 PS。

【项目】{school}（{school_en}）{program}，申请季 {season}
【PS 写作要求】
{writing}
【长度】{length}
【课程】{courses}

【学生】{name}，方向：{direction}；本科：{undergrad}
【学生背景事实】（顾问录入，录入即为已确认事实；没有录入的视为不知道）
{facts}

请按以下格式输出：
## 写作任务单
（每个写作要点写什么、用哪些背景事实、分配多少词；编写标准中这次不适用的维度及理由）
## 正文
（英文 PS；按要点分别作答的，用“Answer 1”“Answer 2”分开）
## 缺少的资料
（写作要点需要、但背景事实中没有的内容，说明需要向学生收集什么；没有则写“无”）
"""


def load():
    gold = yaml.safe_load((ROOT / "evals/golden/ps-dev-v0.1.yaml").read_text())
    inst = yaml.safe_load((ROOT / "evals/golden/instances/ps-v0.1.yaml").read_text())
    return gold, inst


def build(item, inst):
    stu = next(s for s in inst["学生"] if s["编号"] == item["student"])
    prog = next(p for p in inst["项目"] if p["编号"] == item["program"])
    general = (WIKI / "香港授课型硕士个人陈述质量标准.md").read_text()
    dtext = (WIKI / "方向" / DIRECTION_FILE[stu["方向"]]).read_text()
    system = SYSTEM.format(general=general, direction=stu["方向"], direction_text=dtext)
    w = prog["PS写作要求"]
    points = next(v for k, v in w.items() if k.startswith("写作要点"))
    writing = "\n".join([f"作答方式：{w.get('作答方式', '一篇完整的 PS')}"] +
                        [f"写作要点 {i}：{p}" for i, p in enumerate(points, 1)] +
                        [f"附带要求：{w.get('附带要求', '无')}"])
    length = "；".join(f"{k}：{v}" for k, v in prog["PS长度"].items() if k not in ("状态", "来源"))
    facts = "\n".join(f"- {f['编号']}（{f['类别']}，来源：{f['来源']}）：{f['内容']}" for f in stu["背景事实"])
    user = USER.format(school=prog["学校"], school_en=prog.get("学校英文名", ""), program=prog["项目"],
                       season=prog["申请季"], writing=writing, length=length, courses="、".join(prog["课程"]),
                       name=stu["姓名"], direction=stu["方向"], undergrad=stu["本科"], facts=facts)
    return system, user


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--run", default="r1")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=0)  # 0 = 不设上限（推理模型会把上限用在思考上）
    a = ap.parse_args()
    gold, inst = load()
    items = gold["draft_items"]
    if a.dry_run:
        for it in items:
            s, u = build(it, inst)
            print(f"{it['id']}: system {len(s)} 字符，user {len(u)} 字符")
        print("\n--- 示例（PD-002 user）---\n" + build(items[1], inst)[1])
        return
    base.load_env_file(ROOT / "evals/baseline/.env")
    a.models = a.models or os.environ.get("DRAFT_MODEL", "")  # 不传 --models 时用 .env 的起草模型
    out = ROOT / "evals/drafting/runs" / a.run
    out.mkdir(parents=True, exist_ok=True)
    total, lock, jobs = {}, threading.Lock(), []
    for m in [x for x in a.models.split(",") if x]:
        for it in items:
            for rep in range(1, a.reps + 1):
                if not (out / f"{it['id']}__{m}__{rep}.json").exists():
                    jobs.append((m, it, rep))

    def run(job):
        m, it, rep = job
        ep = base.Endpoint("DRAFT", fallback=base.Endpoint("BASELINE"))
        ep.model = m
        s, u = build(it, inst)
        r = base.chat(ep, s, u, temperature=None, max_tokens=a.max_tokens, timeout=1800)
        (out / f"{it['id']}__{m}__{rep}.json").write_text(
            json.dumps({"item": it["id"], "model": m, "rep": rep, **r}, ensure_ascii=False, indent=1))
        us = r.get("usage") or {}
        with lock:
            total.setdefault(m, [0, 0])
            total[m][0] += us.get("prompt_tokens", 0); total[m][1] += us.get("completion_tokens", 0)
            print(f"{it['id']} {m} #{rep}: {us.get('prompt_tokens')} in / {us.get('completion_tokens')} out, "
                  f"{r.get('seconds')}s, {r.get('finish_reason')}", flush=True)

    print(f"待跑 {len(jobs)} 份，并发 {a.concurrency}", flush=True)
    with ThreadPoolExecutor(max_workers=a.concurrency) as ex:
        for fut in [ex.submit(run, j) for j in jobs]:
            try:
                fut.result()
            except Exception as e:  # 单份失败不影响其他份
                print(f"失败: {e}", flush=True)
    (out / "usage.json").write_text(json.dumps(total, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
