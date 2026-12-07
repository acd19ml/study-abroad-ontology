---
name: ask-mining
description: 问当前情况该用哪个 mining-method 技能、走哪条流程。语义挖掘流水线开发技能的路由。
disable-model-invocation: true
---

# Ask Mining

这里的摘要只用于定位。说明某个技能做什么、或建议跳过某一步之前，先读该技能的 SKILL.md。术语见 `/mining-vocabulary`。

这套技能维护的是**挖掘流水线本身**：`metamodel-sync`、`db init` 和各挖掘 skill。挖掘产出的好坏没有现成的标准答案：判断一次改动，靠它相对**基线**的差异，对照用户写下的**目的卡**。

## 前提

**`/setup-mining-workspace`**：在流水线仓库中首次使用前运行一次。它摸清各 skill 实际读写什么（`atlas/`），在完整库上跑出基线，和用户写下每个 skill 的目的卡（`human/`）。

## 主循环

所有改动，不论起因，走同一条循环：

```
定范围 ──→ 改动 ──→ 跑出差异 ──→ 差异审阅 ──→ 接受，成为新基线 ──→ 写回
/plan-change  /evolve-skill            /review-diff                   回归集、inbox
                    ▲                       │ 变坏，原因不明
                    └── /diagnose-mining ◀──┘
```

1. **`/plan-change`**：从触发出发，用契约和依赖图算影响闭包，把需要用户回答的问题写进 `human/inbox.md`，拆成一个 skill 一张卡。
2. **`/evolve-skill`**：一张卡一个干净会话。复用基线，一轮验证一个假设，跑出差异，先自己审一遍。
3. **`/review-diff`**：用户回答判不了的模式，接受或打回；接受后成为新基线，判定写进回归集，答案写回目的卡。

## 按触发进入

| 情况 | 路线 |
|---|---|
| 目的卡里有已知问题要修，或 `human/README.md` 的当前重点 | `/plan-change` → `/evolve-skill` → `/review-diff` |
| 元模型平台更新了 | `/metamodel-impact`（确定性，开迁移分支）→ `/plan-change` → `/evolve-skill` → `/review-diff`，全部卡完成后 `/cutover-metamodel` |
| 协作者提交了改动 | 提交方 `/submit-skill-change`；评审方 `/assess-proposal`，判不了的模式交 `/review-diff` |
| 用户决定了合并、拆分或弃用某个 skill | `/plan-change`，以被涉及的 skill 的产出之和为基线 → `/evolve-skill` → `/review-diff` |
| 抽查或消费侧发现了问题 | 用户把它写成目的卡中的一条已知问题，再按第一行处理。消费侧的材料不直接进入挖掘 |
| 产出有问题但原因不明，或 `/evolve-skill` 连续两轮没有进展 | `/diagnose-mining`：先归入错误类型，再定修改位置 |
| 差异审阅说服不了用户，手上又有埋点或外部清单可用 | `/design-eval`：接入可选的加强手段 |
| 两个来历不明的库，想看清差异 | `/compare-artifacts`：只描述差异，不判对错。两次有版本记录的运行之间，用 `mm run-diff` |
| 一次改动或一段时间的工作收尾 | `/mining-retro`：汇总向上回流的材料，提出目的卡、定位和环境的改进 |

## 上下文

- 每一步从高层读起：`human/README.md` → 当前卡片涉及的目的卡和事实卡 → 需要时再看 skill 源码和差异明细。不通读全部 skill。
- `/plan-change` 在一个连续会话中完成；每张卡的 `/evolve-skill` 都从干净会话开始，只读卡片、目的卡和事实卡；`/review-diff` 可以随时单独开。

## 词汇层

**`/mining-vocabulary`**：目的卡、基线、差异审阅、回归集、触发、定位、变更类别、错误类型、自主等级的唯一定义处。

**`/mining-toolkit`**：确定性工具包，各技能中的 `mm` 命令和文件格式都由它提供。

## 什么时候停下来找人

动作在 `autonomy.md` 中属于 L2 或 L3；目的卡缺失或未确认；差异中有判不了的模式；工具包脚本本身报错；同一张卡连续两轮没有进展。停下时按 `human/inbox.md` 的格式给出事实、选项和后果，不替用户下结论。
