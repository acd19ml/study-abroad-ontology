# Mining method 工作区约定

mining-method 开发技能从本文件读取路径和命令。术语见 `/mining-vocabulary`。

## 工具包

命令中的 `mm` 由 `/mining-toolkit` 技能提供，文件格式见该技能的 `FORMATS.md`。

- 在 CI 等没有 agent 的环境中运行时，`mm` 指：`python3 <mining-toolkit 安装目录>/scripts/mining.py`（Windows 上用 `py` 代替 `python3`）

## 元模型

- 目录：`metamodel/<版本号>/`，内含 `schema.json`，可选 `classes.json`；定义描述在 <文件和字段>
- 版本命名：<规则>
- 拉取：运行 `metamodel-sync`，命令 `<命令>`
- 当前生效版本：记在 `metamodel/CURRENT`
- 定义描述有问题时，修改建议提给：<元模型平台的负责人或渠道>

## 来源

| 来源种类 | 快照方式 | 访问方式 | 密级 | 证据怎么定位 |
|---|---|---|---|---|
| <代码> | <提交号> | <路径> | | <文件:符号> |

## 存放

| 归属 | 位置 |
|---|---|
| 人 | `human/`：README、`purposes/<语义类别>.md`、`gaps.md`、`decisions.md`、`inbox.md`；`evals/cases/<代码库>.json`（结论用例） |
| agent | `atlas/`：`matrix.md`、`skills/<skill>.md`、`graph.md`、`contracts/<skill>/contract.json` |
| 外部 | `metamodel/`、`feedback/`（消费侧反馈原文） |

人的部分只经用户确认修改，和流水线的改动分开提交。

## 流水线

| skill | 目录 | 负责人 |
|---|---|---|
| metamodel-sync | <路径> | <人> |
| db-init | <路径> | <人> |
| <挖掘 skill> | <路径> | <人> |

流水线负责人：<人>。跨 skill 的取舍、产出重叠、定位决定由流水线负责人决定。

上下游关系和执行顺序见 `atlas/graph.md`，负责哪些语义见 `atlas/matrix.md`，不在这里重复。

## 运行

- 单个 skill：`<命令>`，产出 db：`<路径>`
- 整条流水线：`<命令>`
- 台账：<写在哪里>，格式见 `/mining-toolkit` 的 `FORMATS.md`
- 运行目录：`runs/<运行号>/`，内含 `run.json`（来源快照、元模型版本、各 skill 版本、样本名）、`output.db`、`ledger.jsonl`；逐步运行时另有 `steps/<序号>-<skill>.db`
- 基线：<运行号>，<日期> 由用户接受。已知问题记在各目的里

## 评测

- 重复次数：解析类 skill 1 次；含归纳、关联、比对的 skill <默认 3> 次，按多数原则
- 中间轮次可用的切片：<来源的子集；最后一轮在完整范围上跑>
- 每次改动的运行预算：<耗时和花费上限>；agent 在预算内决定切片和重复次数，超出就停下来问

| 代码库 | 路径与提交 | 结论用例 | 加强手段（可选） |
|---|---|---|---|
| <名称> | <路径>@<提交> | `evals/cases/<名称>.json` | `evals/plans/<语义类别>.md`、`evals/sources/<名称>/`、`evals/seeds/<名称>/` |

## 与消费侧的约定

- 消费侧负责人：<人>
- 反馈格式：问答用例（问题加人工答案）、归因类型（语义缺失或语义错误）、用业务语言描述涉及的语义。原文存入 `feedback/<日期>-<短名>.md`
- 回报节奏：每交付一个新版本，消费侧在 <期限> 内重跑与“已交付”缺口相关的用例并回报；另每 <周期> 跑一次全量
- 交付方式：<产物交到哪里>

## 提案

- 一个提案一个分支，根目录放 `proposal.md`，写明想补的缺口
- 评审报告：`proposals/<分支名>/report.md`

## 变更

- 每次改动一个目录：`changes/<变更号>/`，由 `/plan-change` 建立，内含 `brief.md`、`tickets/`、`log/`、`reports/`；元模型变更另有 `impact.json`、`impact.md`
- 变更号：`<日期>-<短名>`；元模型变更用 `<日期>-<元模型版本>`
