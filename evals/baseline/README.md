# “直接读 PRD”基线运行器

把 PRD 和术语表全文作为上下文，让大模型逐题回答金标开发集中 `confirmed` 的题；再由裁判模型按[金标第 9 节](../golden/README.md#9-评分)四项评分，汇总成报告。这是比较承载形态时的第一个参照（[金标第 10 节](../golden/README.md#10-基线)）。

## 配置

模型通过 OpenAI 兼容的 `/chat/completions` 接口调用，第三方中转站一般都支持。

```sh
cp evals/baseline/.env.example evals/baseline/.env   # 填写地址、密钥、模型名
```

`.env` 不提交。也可以直接设置同名环境变量。只依赖 Python 标准库和 PyYAML。

## 运行

每次调用都产生费用。先估算，再试跑 2 道，确认无误后跑全量。

```sh
python3 evals/baseline/run.py estimate                      # 只估算，不调用接口
python3 evals/baseline/run.py all --limit 2 --reps 1        # 试跑
python3 evals/baseline/run.py all                           # 全量：已确认的题 × 3 次
python3 evals/baseline/run.py all --run 20261208-153000     # 续跑：已完成且没变的不重跑
```

续跑时，空回答（多为推理用尽 `--max-tokens`）、题面改过的回答、回答或标准答案改过的评分，会自动重做。记录文件只追加，同一题同一次以最后一条为准；要手动作废某条，追加一条带 `error` 的记录即可。`--max-tokens` 含推理 token，默认 16384。

也可以分阶段：`answer`（答题）、`judge`（评分）、`report`（汇总，不调用接口）。

常用参数：`--ids GS-001 GS-041` 只跑指定题；`--status confirmed draft` 把草稿题也纳入（默认只考已确认的题）；`--reps` 每题次数；`--context prd` 只给 PRD；`--no-judge-prd` 裁判不附 PRD；`--workers` 并发数。

带 `instances` 字段的实例题，答题和评分时会把 `evals/golden/instances/` 下对应的虚构实例数据整份附在问题前面，作为业务系统的当前数据。

## 输出

每次运行一个目录 `runs/<时间>/`：

| 文件 | 内容 |
|---|---|
| `config.json` | 本次运行的参数和模型 |
| `answers.jsonl` | 每题每次的回答、token 用量、耗时 |
| `judgments.jsonl` | 裁判的逐项判定原文 |
| `scores.jsonl` | 每份回答的四项得分 |
| `report.md` | 按总体、题型、推理层级汇总；列出未通过的题和原因 |

## 评分口径

- 总判定：结论对，且要点全覆盖，且依据通过，且无越界。越界一票否决。
- 一致性：同一题多次运行，结论和总判定都相同的题所占比例。
- 依据编号召回：回答中出现的 BR、US、OQ、NFR 编号覆盖了标准依据中多少，由脚本直接统计，不经裁判。
- 裁判结果须人工抽查后才可采信。

## 限制

- 只考开发集，不含留出集，也不用 `variants` 中的其他问法。
- 题目的问法与 PRD 同出一源，得分可能偏高。用户判断开发集就是自己平时的问法，留出集暂不启用（2026-12-10）。
