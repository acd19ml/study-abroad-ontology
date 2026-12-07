---
name: submit-skill-change
description: 协作者提交 skill 新增或修改时使用：检查分离原则，算契约差异和影响闭包，按改动写出假设，跑一次自测，生成提案包。
disable-model-invocation: true
---

# Submit Skill Change

给协作者用。目标是让提案一进入评审就能被评测：改动和假设一一对应，契约变化说得清，可以拆开单独验证。术语见 `/mining-vocabulary` 的“提案与集成”，提交规则见仓库的 `CONTRIBUTING.md`。命令中的 `mm` 由 `/mining-toolkit` 提供，先加载它。

## 1. 确认基点和范围

- 提案分支基于主线的哪个提交。主线已经前进时，先变基到最新主线。
- 用 `git diff <基点>...HEAD --stat` 列出改动的文件，归到各个 skill。

## 2. 检查分离原则

改动中同时包含 skill 文件和判断依据（`human/` 下的目的卡和 README、`evals/regression/` 下的回归集、`evals/` 下的加强手段）时，停下，请协作者拆成两个提案：

- skill 提案：只含 skill、它的事实卡和契约。
- 判断依据提案：只含目的卡、回归集或加强手段的改动，并写明理由。它由用户在 `/review-diff` 中决定。

新增 skill 是例外：它必须同时附上目的卡草稿 `human/skills/<skill>.md`，标“待确认”，由流水线负责人确认。没有目的卡，它的产出无从判断。

## 3. 契约差异

用 `git worktree` 把基点检出到临时目录，然后运行：

```
mm contract-diff --old <基点检出目录>/atlas/contracts --new atlas/contracts --changed <契约未变但实现改了的 skill> ... --md proposal-contract.md
```

- 有环：提案不能提交，先消除环。
- 有产出重叠：在提案包中说明意图（合并、分工还是替换），流水线负责人会做决定。
- 有 `breaking` 变化：列出闭包中受影响的下游 skill，并说明打算由谁、何时适配。

## 4. 写出改动和假设

和协作者一起，把改动拆成编号的部分。每个部分写清：

- 改了什么，在哪些文件。
- 假设：会让目的卡中的哪个已知问题消失，或让哪类差异出现、消失（错误类型见 `/mining-vocabulary`）；对照的是目的卡的哪一条。
- 能否单独生效：这个部分能不能脱离其他部分，单独叠加到主线上。

拆得越清楚，评审时越能只接受有收益的部分，而不必整体接受或整体拒绝。说不出假设的改动，请协作者补上，或者把它并入一个有假设的部分。

## 5. 自测

在基线所用代码库的一个切片上，用主线和提案各跑 N 次（N 见 `docs/agents/mining.md`），然后运行：

```
mm compare --a <主线各次 db> --b <提案各次 db> --gold evals/regression/<代码库>.json --md proposal-compare.md
```

再对提案的产出运行 `check-evidence`，有台账时也运行 `ledger`，没通过的提案不提交。最后按 `/evolve-skill` 第 3 步的方式把差异归成模式，对照目的卡写一句话说明每个模式。自测结果只作参考，评审时会重跑。

## 6. 生成提案包

按 `/mining-toolkit` 的 `FORMATS.md` 中“提案包”的格式，在分支根目录写入 `proposal.md`，附上 `proposal-contract.md` 和 `proposal-compare.md`。提交后，按 `CONTRIBUTING.md` 发起合并请求。

完成标准：`proposal.md` 的每个改动都有假设；契约差异中无环；`check-evidence` 通过，有台账时 `ledger` 也通过；判断依据的改动没有混在 skill 提案里。
