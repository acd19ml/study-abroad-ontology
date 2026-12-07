---
name: metamodel-impact
description: 元模型更新后，用脚本计算差异、分类变更、与各 skill 契约求交，产出影响报告。不讨论，不改任何东西。
disable-model-invocation: true
---

# Metamodel Impact

本步骤是确定性的：结论全部来自脚本输出，你只负责运行、核对和转述。术语见 `/mining-vocabulary`，路径见 `docs/agents/mining.md`。命令中的 `mm` 由 `/mining-toolkit` 提供，先加载它。

## 1. 定版本

- 旧版本：`metamodel/CURRENT` 记录的版本。
- 新版本：用户指定的版本，或 `metamodel/` 下最新的版本。还没拉取时，先按 `mining.md` 运行 `metamodel-sync`。
- 变更号按 `mining.md` 的规则生成，建立 `changes/<变更号>/`。
- **先查有没有进行中的迁移**：`changes/*/migration.md` 中状态为“进行中”或“待切换”的。有的话，本次不开新迁移，而是**改目标版本**：
  - 旧版本仍取 `metamodel/CURRENT`，新版本取最新版本，重新计算第 2 步，结果写回那次迁移的变更目录（先把上一版的 `diff.json`、`impact.json` 改名保留）。
  - 对比新旧两份 `impact.json`：必须改或未知的条目有变化的 skill，它们的卡重新打开；新增的 skill 补卡。
  - 在 `migration.md` 中改写目标版本，并记录这次改动。
  - 如果迁移已接近完成、而新增的变化很大，把“先切换一次再继续”作为选项交给用户（L3）。

## 2. 运行脚本

```
mm metamodel-diff metamodel/<旧> metamodel/<新> --md changes/<变更号>/diff.md > changes/<变更号>/diff.json
mm impact changes/<变更号>/diff.json \
  --contract atlas/contracts/<skill>/contract.json ... --no-contract <每个无契约的 skill> ... \
  --md changes/<变更号>/impact.md > changes/<变更号>/impact.json
```

`--contract` 和 `--no-contract` 合起来必须覆盖 `mining.md` 流水线表中的全部 skill（`metamodel-sync` 除外）。

## 3. 核对契约与新元模型是否对得上

脚本只能比较两版元模型，看不出契约本身是否过时。逐个契约检查：

- `produces.classes` 中的每个类在新元模型中存在。
- `node_fields` 中的每个列在 `writes_tables` 的表中存在。
- `metadata_keys` 中的每个键是对应类的属性。

对不上的条目追加到 `impact.md` 末尾的“契约偏差”一节。它们和 `breaking` 变更同等对待。

## 4. 汇报

向用户呈现：

- 各变更类别的数量。
- **需要人判断**的条目（`needs_human`），逐条列出。
- 每个 skill 的“必须改 / 可选 / 未知”。
- 契约偏差。
- 快照中没有 `classes.json` 时，明确说明 `semantic` 和 `uncovered` 类变更无法检出，需要用户自己补充元模型平台上的定义变化。

完成标准：`diff.json`、`impact.json`、`impact.md` 都已写入；流水线中的每个 skill 都出现在报告里，或被明确列为不受影响。

## 5. 开迁移分支

从最新主线开出 `migrate/<变更号>` 分支，按 `/mining-toolkit` 的 `FORMATS.md` 写入 `changes/<变更号>/migration.md`，状态为“进行中”。主线停留在旧元模型上，照常接受提案、照常用于生产。

下一步：`/plan-change`，以本次 `impact.json` 为触发。需要人判断的条目在那里按 inbox 的格式问用户。这一步不更新 `metamodel/CURRENT`；迁移的全部卡片完成后，由 `/cutover-metamodel` 切换。
