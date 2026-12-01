# Mining method 工作区约定

mining-method 开发技能从本文件读取路径和命令。术语见 `/mining-vocabulary`。

## 工具包

命令中的 `mm` 由 `/mining-toolkit` 技能提供，文件格式见该技能的 `FORMATS.md`。

- 在 CI 等没有 agent 的环境中运行时，`mm` 指：`python3 <mining-toolkit 安装目录>/scripts/mining.py`

## 元模型快照

- 目录：`metamodel/<版本号>/`，内含 `schema.json`，可选 `classes.json`
- 版本命名：<规则>
- 拉取：运行 `metamodel-sync`，命令 `<命令>`
- 当前生效版本：记在 `metamodel/CURRENT`

## 流水线

| skill | 目录 | 上游产物 | 写入 | 契约 | 负责人 |
|---|---|---|---|---|---|
| metamodel-sync | <路径> | 元模型平台 | `metamodel/<版本>/` | 无需 | <人> |
| db-init | <路径> | 元模型快照 | 建库、全部写入的关口 | <路径> | <人> |
| <挖掘 skill> | <路径> | <上游> | 经 db-init 写入 | <路径> | <人> |

流水线负责人：<人>。跨 skill 的取舍、规则、产出重叠由流水线负责人决定。

依赖顺序（上游在前）：metamodel-sync → db-init → <...>

## 运行

- 单个 skill：`<命令>`，产出 db：`<路径>`
- 整条流水线：`<命令>`
- 台账：<写在哪里>，格式见 `/mining-toolkit` 的 `FORMATS.md`
- 运行目录：`runs/<运行号>/`，内含 `run.json`（元模型版本、各 skill 版本、代码库提交、样本名）、`output.db`、`ledger.jsonl`

## 评测

- 评测计划：`evals/plans/<skill>.md`，由 `/design-eval` 建立
- 每次评测的重复次数：<默认 3>

| 样本 | 代码风格 | 代码库与提交 | 参照来源文件 | 埋点 | 共识金标 |
|---|---|---|---|---|---|
| <名称> | <风格> | `evals/fixtures/<名称>/` | `evals/sources/<名称>/<来源>.json` | `evals/seeds/<名称>/` | `evals/gold/<名称>/gold.json` |

## 提案

- 一个提案一个分支，根目录放 `proposal.md`
- 评审报告：`proposals/<分支名>/report.md`
- 合并队列：<怎么排队，例如按合并请求的创建顺序>

## 变更

- 每次元模型变更一个目录：`changes/<变更号>/`，内含 `impact.json`、`impact.md`、`decisions.md`、`brief.md`、`tickets/`
- 变更号：`<日期>-<元模型版本>`
