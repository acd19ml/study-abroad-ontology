---
name: submit-skill-change
description: 协作者提交 skill 新增或修改时使用：确认想补的缺口，检查分离原则，算契约差异和负责的格，按改动写出假设，跑一次自测，生成提案包。
disable-model-invocation: true
---

# Submit Skill Change

给协作者用。目标是让提案一进入评审就能被评测：改动对准一个缺口，改动和假设一一对应，契约和负责的格说得清。术语见 `/mining-vocabulary` 的“提案与集成”，提交规则见仓库的 `CONTRIBUTING.md`。命令中的 `mm` 由 `/mining-toolkit` 提供，先加载它。

## 1. 确认缺口、基点和范围

- 提案想补哪个缺口：`human/gaps.md` 中的编号。还没有对应的缺口时，停下，请协作者先提出缺口，由流水线负责人确认。纯重构不需要缺口，但自测的差异必须为空。
- 读缺口所在类别：元模型中它的定义描述、它的目的、`atlas/matrix.md` 中它的那一行。
- 提案分支基于主线的哪个提交。主线已经前进时，先变基到最新主线。
- 用 `git diff <基点>...HEAD --stat` 列出改动的文件，归到各个 skill。

## 2. 检查分离原则

改动中同时包含流水线文件和标准（`human/` 下的目的、`evals/cases/` 下的结论用例）时，停下，请协作者拆成两个提案：

- 流水线提案：只含 skill、写入关口，以及随之更新的 `atlas/`（事实卡、契约、采集矩阵）。
- 标准提案：只含目的或结论用例的改动，并写明理由，由流水线负责人决定。

新增 skill 时，必须在 `atlas/matrix.md` 里写明它负责的格。格所在的类别还没有目的时，附目的草稿 `human/purposes/<类别>.md`，标“待确认”，由流水线负责人确认；这是分离原则唯一的例外。

## 3. 契约差异与负责的格

用 `git worktree` 把基点检出到临时目录，然后运行：

```
mm contract-diff --old <基点检出目录>/atlas/contracts --new atlas/contracts --changed <契约未变但实现改了的 skill> ... --md proposal-contract.md
```

- 有环：提案不能提交，先消除环。
- 有产出重叠，或负责了别的 skill 已负责的格：在提案包中说明意图（合并、分工还是替换），流水线负责人会做决定。
- 有 `breaking` 变化：列出闭包中受影响的下游 skill，并说明打算由谁、何时适配。

对照基点和当前的 `atlas/matrix.md`，列出负责的格的变化。

## 4. 写出改动和假设

和协作者一起，把改动拆成编号的部分。每个部分写清：

- 改了什么，在哪些文件。
- 假设：会让哪个缺口或已知问题消失，或让哪类差异出现、消失（错误类型见 `/mining-vocabulary`）；对照目的的哪一条。
- 能否单独生效：这个部分能不能脱离其他部分，单独叠加到主线上。

说不出假设的改动，请协作者补上，或者把它并入一个有假设的部分。改动遵守生产规则：标识、证据、置信度上限、出处的检查放在写入关口，不写进 skill 的指令。

## 5. 自测

在一个切片上，用主线和提案各运行，重复次数按采集方式取 `docs/agents/mining.md` 的值，然后运行：

```
mm compare --a <主线各次 db> --b <提案各次 db> --gold evals/cases/<代码库>.json --md proposal-compare.md
```

再对提案的产出运行 `check-evidence`，有台账时也运行 `ledger`，没通过的提案不提交。最后按 `/evolve-skill` 第 3 步的方式把差异归成模式，对照目的写一句话说明每个模式，并说明缺口所在类别上有没有出现相应变化。自测结果只作参考，评审时会重跑。

## 6. 生成提案包

按 `/mining-toolkit` 的 `FORMATS.md` 中“提案包”的格式，在分支根目录写入 `proposal.md`，附上 `proposal-contract.md` 和 `proposal-compare.md`。提交后，按 `CONTRIBUTING.md` 发起合并请求。

完成标准：`proposal.md` 写明了想补的缺口（或纯重构）；每个改动都有假设；契约差异中无环；`check-evidence` 通过，有台账时 `ledger` 也通过；标准的改动没有混在流水线提案里。
