# 项目协作约定

适用于整个仓库。`lab/` 是独立的试验，不受 PRD 和下面的顺序约束。

## 工作顺序

任何新想法、走查意见、调研启发，都从第 1 步开始。**做完一步，用户确认后再做下一步**。

| 步骤 | 做什么 | 写到哪里 | 完成标准 |
|---|---|---|---|
| 1 事实 | 记下用户的原话、结论和依据 | `docs/scenarios/first-scenario/questions.md`；原始陈述放 `docs/sources/` | 用户说的和 Agent 推断的分开写，推断标“待确认” |
| 2 需求 | 按[需求标准](docs/standards/requirements.md)写成用户故事、验收标准、业务规则、非功能需求，并排进某次发布 | [PRD](docs/requirements/product-requirements-v0.1.md)；新术语先进 `GLOSSARY.md` | 每条可检验、有出处、已排期；范围由用户确认 |
| 3 影响判断 | 建工单，逐项回答下表 | `.scratch/release1-delivery/` 工单开头 | 每项写明是或否，“否”的写理由；权限、学生资料、费用、已有数据四项都查过 |
| 4 设计 | 按下表从上到下，只做回答为“是”的 | 见下表 | 见下表 |
| 5 编码 | 先写失败的测试再实现 | `server/`、`web/`、`tests/` | 验收标准逐条有测试或走查证明；`scripts/gate` 通过；改了提示词、工具或业务定义的，在独立会话重跑评测 |
| 6 验收 | 用户在浏览器走查；发布验收另开会话 | 工单、PRD 第 8 节 | 用户通过 |
| 7 回写方法 | 判断这次有没有内容应写入白皮书，见“白皮书” | `docs/whitepaper/revisions.md` | 有的已登记，没有的在工单中写“无” |

### 影响判断

| 问题 | 是，则做 | 写到哪里 | 完成标准 |
|---|---|---|---|
| 有几种成熟做法而代价不清、选错要大量返工，或要写没有依据的数字、规则？ | 专题调研；只缺一个事实的直接查 | `docs/research/` | 符合[调研标准](docs/standards/research.md)，用户认可后再做下面的设计 |
| 目标、约束或总体技术路线变了？ | 技术提案；难以回退的另写 ADR | `docs/design/proposal/technical-proposal-release1.md`、`docs/adr/` | 备选方案和放弃理由写明，用户批准 |
| 有新页面或新操作？ | 原型 | `proto/` 分支；走查意见回到第 1 步 | 用户走查通过 |
| 业务定义变了？ | 业务语义模型；表达不了时先改元模型 | `model/`、`model/coverage.yaml` | 先列变更、影响和关键例子给用户确认；`model/validate.py` 无错误 |
| 需要 AI 理解或判断？ | 验收问题，另开会话 | `evals/golden/` | 用户确认标准答案 |
| 部件、协作、部署、安全边界或技术选型变了？ | 难以回退的选型另写 ADR；总架构，或语义模型、前端、后端、agent、数据保护架构 | `docs/design/architecture/`，总架构为 `overview.md` | 用户审阅通过 |
| 对外提供的操作或查询变了？ | 接口初版 | `docs/design/implementation/api.md` | 支持原型的全部操作 |
| 存储的数据变了？ | 数据表初版，写明已有数据怎样迁移 | `docs/design/implementation/data-tables.md` | 满足接口的查询和写入 |
| 有新表或新职责？ | 判断是否拆模块；接口和表随后定稿 | `docs/design/architecture/backend.md` | 每张表只由一个模块写入 |
| 模块内部的流程、状态或出错处理变了？ | 模块详细设计 | `docs/design/implementation/modules/` | 覆盖本次全部验收标准，用户审阅通过 |

- 设计先与用户讨论，再写文档。
- 默认改已有模块；新表不属于任何已有模块，且只靠公共接口就能协作时，才拆新模块。
- 修正与需求不符的缺陷，直接从第 5 步开始。动手前先读所改内容的标准，写明违反了哪一条、别处有没有同样的问题；要改 `model/` 的，先告诉用户。
- 发现需求、模型或设计有缺口，停下来回到对应的一步，不在代码里补规则。
- 提出下一步之前，先核对当前在哪一步、上一步是否已确认。

### 白皮书

白皮书（根目录 HTML）是可以修订的方法论框架。登记修订建议或修改正文前，先读[白皮书标准](docs/standards/whitepaper.md)：换一个项目仍成立的做法、企业落地的难点和概念的定义才写；用户采纳并审阅全文后才改正文。

## 文档的边界

每件事只写一处，别处放链接。改了任何一层，同一次提交检查它的上层和下层。

| 文档 | 只写 | 不写 |
|---|---|---|
| `questions.md` | 讨论的结论、依据、日期 | 需求全文、设计 |
| PRD | 要什么、为什么、怎样算做到、何时发布 | 接口、表、技术做法 |
| `GLOSSARY.md` | 业务术语的唯一定义 | 需求、规则 |
| `docs/adr/` | 已确认且难以回退的决定；正文写后不改 | 日常设计 |
| `docs/standards/` | 各类内容的核心问题、判断原则、边界判例；改动该类内容前必须先读。已有[需求](docs/standards/requirements.md)、[技术提案](docs/standards/proposal.md)、[架构](docs/standards/architecture.md)、[接口](docs/standards/interfaces.md)、[数据表](docs/standards/data-tables.md)、[模块](docs/standards/modules.md)、[元模型](docs/standards/metamodel.md)、[语义挖掘](docs/standards/semantic-mining.md)、[语义消费](docs/standards/semantic-consumption.md)、[白皮书](docs/standards/whitepaper.md)、[调研](docs/standards/research.md)、[画图](docs/standards/diagrams.md) | 进度、讨论过程 |
| `docs/research/` | 别人怎样实现、差别和出处 | 本项目选哪种 |
| `docs/design/` | 怎样实现，以及理由；从抽象到具体分 `proposal/`、`architecture/`、`implementation/` 三层，见[目录](docs/design/README.md) | 进度、讨论过程、白皮书和外部文章的引用 |
| `.scratch/` 工单 | 任务、进度、完成情况；格式见 `docs/agents/` | 新的需求或设计决定 |
| `docs/whitepaper/` | `revisions.md` 写白皮书的问题和修订建议，`next-version.md` 放已同意、待写入的内容 | 本产品的需求 |

- 事实只来自用户的陈述和用户提供的材料（合同 V3）。与文档不一致时，以用户最新的陈述为准。
- `external-docs/` 和 Git 标签 `archive/pre-prd` 只供参考，不作依据；不使用 `/Users/mac/workspace/留学申请/` 的材料。

## 讨论

- 用中文，用标准的软件工程术语，一句能说清的不展开。
- 一次提出当前能独立回答的全部问题，每个附建议；依赖未答问题的留到下一轮。
- 只追问影响当前步骤的缺口，其余记入 PRD 第 9 节。

## 编码

- 业务内容只来自业务语义模型或声明过的扩展点；平台代码不含元素 ID 和业务术语。
- 业务规则、状态转换、后置结果由基于模型的测试展开，不手写测试。测试连 Docker 中的 PostgreSQL。
- 编码会话不读 `evals/golden/`；出题、跑题、发布验收各在独立会话。
- 门禁通过后本地提交；推送先问用户。

## 技能

访谈 `/grill-with-docs`；术语 `/domain-modeling`；原型 `/prototype`；编码 `/tdd`；模块接口 `/codebase-design`；排查 `/diagnosing-bugs`；审阅 `/code-review`（对照 PRD）；向业务方收集信息 `/to-questionnaire`；调研 `/research`（存到 `docs/research/`）；换会话 `/handoff`。不用 `/to-spec`：PRD 和设计文档就是规格。

## 完成前检查

- 相对链接有效；PRD 与 `questions.md` 一致；改了接口、表或模块职责的，设计文档同步。
- 没有做的验证写明没有做。
