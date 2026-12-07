---
name: ask-mining
description: 问当前情况该用哪个 mining-method 技能、走哪条流程。语义挖掘流水线开发技能的路由。
disable-model-invocation: true
---

# Ask Mining

这里的摘要只用于定位。说明某个技能做什么、或建议跳过某一步之前，先读该技能的 SKILL.md。术语见 `/mining-vocabulary`。

这套技能维护的是**挖掘流水线本身**：`metamodel-sync`、`db init` 和各挖掘 skill。挖掘产出的好坏没有现成的标准答案：交付前，看一次改动相对**基线**的差异，对照用户为每个语义类别写下的**目的**和裁决过的**结论用例**；交付后，由消费侧回报**缺口**是否闭合。

## 前提

**`/setup-mining-workspace`**：在流水线仓库中首次使用前运行一次。它摸清来源和各 skill 实际读写什么，建立采集矩阵（`atlas/`），在完整库上跑出基线，和用户按语义类别写下目的、登记缺口（`human/`）。

## 主循环

所有变化，不论起因，走同一条循环，只在定范围上不同：

```mermaid
flowchart LR
    plan["/plan-change<br/>定范围、问、拆卡"] --> evolve["/evolve-skill<br/>改动、运行、自审"]
    evolve --> review["/review-diff<br/>裁决、抽检、接受"]
    review -- 打回 --> evolve
    evolve -- 变坏，原因不明 --> diag["/diagnose-mining"]
    diag --> evolve
    review -- 接受 --> deliver["新基线，交付"]
    deliver -.-> fb["消费侧回报<br/>缺口闭合或退回"]
```

1. **`/plan-change`**：从触发出发，按采集矩阵和依赖图算影响闭包和成本，把需要用户回答的问题写进 `human/inbox.md`，拆成一个 skill 一张卡。
2. **`/evolve-skill`**：一张卡一个干净会话。复用基线，在预算内一轮验证一个假设，跑出差异，先自己审一遍。
3. **`/review-diff`**：用户裁决判不了的模式、抽检 agent 的判定，接受或打回；接受后成为新基线并交付，裁决写进结论用例，答案写回目的，缺口状态推进。

## 按触发进入

| 情况 | 路线 |
|---|---|
| 消费侧送来经人归因的缺口反馈 | 原文存入 `feedback/`，在 `human/gaps.md` 登记，然后 `/plan-change` → `/evolve-skill` → `/review-diff`。未归因的反馈不进入挖掘，请消费侧先归因 |
| 目的里有已知问题要修，或抽查、同事发现了问题 | 登记为缺口，同上 |
| 消费侧回报已交付的缺口是否重新答对 | `/review-diff` 的“消费侧回报到达时”一节 |
| 元模型平台更新了 | `/metamodel-impact`（确定性）→ `/plan-change` → `/evolve-skill` → `/review-diff`；变更规模大、需要迁移分支时，全部卡完成后 `/cutover-metamodel` |
| 来源更新了（代码新提交、文档更新） | `/plan-change`，一张“重新采集”卡 → `/review-diff` |
| 协作者提交了改动 | 提交方 `/submit-skill-change`；评审方 `/assess-proposal`，判不了的模式交 `/review-diff` |
| 用户决定了合并、拆分或弃用某个 skill | `/plan-change` → `/evolve-skill` → `/review-diff` |
| 用户修订了目的，或推翻了某条结论用例 | `/plan-change` 列出重判清单 → `/review-diff` |
| 产出有问题但原因不明，或 `/evolve-skill` 连续两轮没有进展 | `/diagnose-mining`：先归入错误类型，再定修改位置 |
| 差异审阅说服不了用户，手上又有埋点或外部清单可用 | `/design-eval`：接入可选的加强手段 |
| 两个来历不明的库，想看清差异 | `/compare-artifacts`：只描述差异，不判对错。两次有版本记录的运行之间，用 `mm run-diff` |
| 一次改动或一段时间的工作收尾 | `/mining-retro`：汇总向上回流的材料，提出目的、采集矩阵、定位和环境的改进 |

## 上下文

- 每一步从高层读起：`human/README.md` 和 `human/gaps.md` → 当前任务涉及的语义类别（元模型定义描述、目的、采集矩阵中的那一行）→ 负责它的 skill 的事实卡 → 需要时再看 skill 源码和差异明细。不通读全部 skill。
- `/plan-change` 在一个连续会话中完成；每张卡的 `/evolve-skill` 都从干净会话开始；`/review-diff` 可以随时单独开。

## 词汇层

**`/mining-vocabulary`**：目的、用例、缺口、采集矩阵、置信度、基线、差异审阅、触发、定位、变更类别、错误类型、自主等级的唯一定义处。

**`/mining-toolkit`**：确定性工具包，各技能中的 `mm` 命令和文件格式都由它提供。

## 什么时候停下来找人

动作在 `autonomy.md` 中属于 L2 或 L3；涉及的类别没有确认过的目的；差异中有判不了的模式；预计超出运行预算；工具包脚本本身报错；同一张卡连续两轮没有进展。停下时按 `human/inbox.md` 的格式给出事实、选项和后果，不替用户下结论。元素是什么意思不问用户，读元模型的定义描述。
