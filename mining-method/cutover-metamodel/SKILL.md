---
name: cutover-metamodel
description: 用了迁移分支的元模型变更，全部卡片完成后把迁移分支切换为主线：变基到最新主线，算出失效范围并重测，全量冒烟，然后原子地合并并更新 metamodel/CURRENT。
disable-model-invocation: true
---

# Cutover Metamodel

只用于开了迁移分支的元模型变更；没开分支的，在主线上随最后一次接受更新 `metamodel/CURRENT` 即可。迁移期间主线一直在前进，迁移分支上的判断有一部分已经失效。本技能只重测失效的部分，确认无误后一次性切换。术语见 `/mining-vocabulary` 的“按需启用的机制”和“前提”，路径见 `docs/agents/mining.md`，关卡查 `docs/agents/autonomy.md`。命令中的 `mm` 由 `/mining-toolkit` 提供，先加载它。

## 0. 前提

读 `changes/<变更号>/migration.md`、`brief.md` 和全部卡片。

- 还有卡片未完成：停下，列出未完成的卡。
- 迁移期间元模型又更新了，但目标版本还没改：先回到 `/metamodel-impact` 改目标版本。
- 切换优先于排队中的提案：通知正在评审的提案，切换完成后它们需要在新前提上重新评测。

## 1. 变基

把迁移分支变基到最新主线。有冲突时，冲突所在的 skill 都记为“已改动”，即使契约没有变化。

## 2. 算失效范围

迁移分支开出以来，主线改动了哪些 skill：

```
mm contract-diff --old <开出迁移时的主线检出目录>/atlas/contracts --new <最新主线检出目录>/atlas/contracts --changed <实现有改动的 skill ...> > changes/<变更号>/mainline-drift.json
```

实现有改动的 skill，用 `git diff --stat <开出时的主线>..<最新主线>` 按目录找出。再用迁移分支上所有评审报告的前提，算出哪些报告失效：

```
mm stale --report changes/<变更号>/reports/*/base.json --contracts <迁移分支检出目录>/atlas/contracts \
  --from-contract-diff changes/<变更号>/mainline-drift.json --changed <变基冲突涉及的 skill ...> \
  --target '<目标前提 JSON>' --md changes/<变更号>/stale.md
```

`migration.md` 中登记过的“迁移期间合并进主线的提案”，对应的迁移卡必须已经完成。没完成就回到第 0 步。

迁移期间目的或结论用例被修订过的（`human/` 和 `evals/cases/` 的提交晚于报告前提中的 `standard_commit`），涉及修订类别的报告也算失效。

## 3. 重测

对每份失效的报告，在迁移分支上按 `/evolve-skill` 第 1～3 步重跑其中需要重测的 skill，取相对迁移基线的差异并对照目的自审。主线上合并过、但在新元模型下从没评测过的提案，也在这一步评测。

- 没有变坏、也没有判不了的模式：继续。
- 有判不了的模式：交 `/review-diff`，用户回答后再判断。
- 有变坏的模式或结论用例被推翻：为它开一张新卡，回到 `/evolve-skill`。本次不切换。

## 4. 全量冒烟

契约可能没写全，交集计算就会漏掉一些下游。所以无论交集算出来是什么，都让流水线中的每个 skill 在一个切片上按 `atlas/graph.md` 的执行顺序跑一次，只检查 `mm check-evidence`，有台账时加上 `mm ledger`。成本很低，专门用来兜住契约的遗漏。有任何失败都停下，把它记为契约缺口，修正事实卡和依赖图，供 `/mining-retro` 使用。

## 5. 切换（L3）

把以下材料交给流水线负责人确认：失效范围、重测结果、冒烟结果、迁移期间合并进来的提案清单。确认后：

- 在同一个提交里合并迁移分支，并把 `metamodel/CURRENT` 改为目标版本。
- 打标签 `metamodel-<版本>`。
- `migration.md` 的状态改为“已切换”。
- 排队中正在评审的提案：前提已经变化，在报告中标记为需要重新评测。
- 切换后的运行成为新基线，按与消费侧的约定交付，交付的版本记下新元模型版本。

完成标准：`stale.md` 中每份失效的报告都已重测，差异中没有变坏或判不了的模式；冒烟全部通过；`metamodel/CURRENT` 和主线代码在同一个提交里指向新版本。切换完成后，建议运行 `/mining-retro`。
