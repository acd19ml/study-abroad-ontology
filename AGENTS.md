# 项目协作约定

本文件适用于整个仓库。

## 开始工作

- 先读 `README.md`，再读[产品需求文档](docs/requirements/product-requirements-v0.1.md)。PRD 是全部需求的聚合，用户只读 PRD。
- 需要核对某条需求的出处时，再查 `docs/sources/` 或 `docs/scenarios/first-scenario/questions.md`。
- 涉及框架和方法时，读根目录《业务语义模型驱动的 Agent 友好开发实践标准.html》的对应章节。
- `external-docs/` 是外部参考材料，不是本项目的事实源。
- Git 标签 `archive/pre-prd` 保存早期整理稿和模型 v0.1，只在用户要求时查阅，不作为依据。

## 事实源与需求

- 唯一事实源是用户对业务的陈述，以及用户提供的原始材料（合同 V3）。整理记录在 `docs/sources/`，访谈结论在 `questions.md`。
- 用户有新的业务陈述时，先记入事实源，再同步更新 PRD；两者不一致时以用户陈述为准。
- PRD 中的每条需求都标注出处。用户确认的内容、合同条文、Agent 的推断（标“待确认”）分别标记；不把推断写成已确认。
- 不纳入 `/Users/mac/workspace/留学申请/` 下的材料。
- 业务术语的唯一定义处是根目录 `GLOSSARY.md`；PRD 引用它，不另写定义。用户确认新术语或修改含义时，先改 `GLOSSARY.md`，再同步 PRD。
- `docs/adr/` 只记用户已确认且难以回退的决定。访谈结论仍记 `questions.md`，白皮书修订仍记 `revisions.md`，不在 ADR 中重复。

## 工作顺序

按 README 中的工作顺序推进：梳理需求 → 金标测试集 → 业务语义模型标准 → 按金标消费效果选择承载与消费形态 → 回头调整。前一步经用户确认后，再进入下一步，不跳步。不预先设定大一统的标准或消费方式。发布 1 已进入编码阶段（白皮书 10.3 第 11 步，Q-230），工单见 `.scratch/release1-delivery/map.md`。

## 技能使用

需求、建模部分只用与之相关的技能流程；编码阶段另用下表最后两行：

| 工作 | 技能 | 落盘位置 |
|---|---|---|
| 需求访谈、金标和模型标准的讨论 | `/grill-with-docs`（`/grilling`） | 结论记 `questions.md`，术语记 `GLOSSARY.md` |
| 术语对齐、重名消歧 | `/domain-modeling` | `GLOSSARY.md`；难回退的决定记 `docs/adr/` |
| 查外部资料 | `/research` | 带出处的 Markdown，存放位置先问用户（不放 `external-docs/`，那里不是事实源） |
| 选择承载与消费形态 | `/prototype` | 用金标比较消费效果，结论回写 PRD 和 `questions.md` |
| 金标不通过、需要回头调整 | `/diagnosing-bugs` 的思路 | 先定位原因，再改模型或金标 |
| 审阅文档改动 | `/code-review`（Spec 轴对照 PRD） | 审阅结论不另建文档 |
| 向业务方收集缺口信息 | `/to-questionnaire` | 回答记入事实源 |
| 编码（按工单） | `/tdd`：先写失败的测试，再实现；门禁 `scripts/gate` 通过后本地提交 | `server/`、`web/`、`tests/`；工单 `.scratch/release1-delivery/issues/` |
| 模块接口与边界设计 | `/codebase-design` | 偏离实现设计的写进模块设计并说明理由 |

- 编码阶段启用 `/tdd`、`/codebase-design`（Q-230）。不用 `/to-spec`：PRD 和设计文档已是需求与规格；工单按 `docs/agents/issue-tracker.md` 手写。
- 编码约定：业务内容只来自 BA-L1 或声明过的扩展点；平台代码不含元素 ID 和业务术语（实现设计 5.3）；测试连 Docker 中的 PostgreSQL；不修改 `app/`（冻结，逐步替换）。编码时不读 `evals/golden/`，跑题与发布验收另开会话（白皮书 7.4、6.1）；业务规则、状态转换、后置结果不手写测试，由基于模型的测试展开（9.7）；规则求值与运行时同用 `model/expr.py`，表达式正确性由关键例子保证；发现 BA-L1 缺口先停下记入 `questions.md`，不在代码里补规则。用户按功能审阅，每完成一个 F 在浏览器演示主要用例路径。
- 阶段交接：每个工作步骤经用户确认后，才进入下一步。需要换会话时用 `/handoff`。
- Issue tracker：本地 markdown，位于 `.scratch/<feature>/`；发布 1 交付的工单在 `.scratch/release1-delivery/`。见 `docs/agents/issue-tracker.md`。
- Triage 标签：使用默认五个标签。见 `docs/agents/triage-labels.md`。
- 领域文档：single-context，根目录 `GLOSSARY.md` + `docs/adr/`。见 `docs/agents/domain.md`。

## 实践标准的修订

- 白皮书是可修订的框架。实践中发现白皮书的错误、矛盾或缺口时，记入 `docs/standard/revisions.md`，写明位置、问题、实践依据和修订内容。
- 只有用户采纳的条目才写入白皮书。写入时升版本号，并更新白皮书末尾的修订记录。正文不加版本标注，也不以追加段落的方式打补丁：按完整文档改写相关段落和图，让全文读起来是一体的；写入后核对所有的图与正文是否一致（Q-090）。
- 白皮书覆盖新建产品和在成熟产品上构建语义层两种路径。没有实践依据的条目，经用户采纳可以先写入，随实践修订（Q-087）；白皮书全文都是理论草案，不逐条标注（Q-089）。

## 讨论方式

- 每轮一起提出当前可独立回答的多个关键问题，每个都附上建议；依赖未答问题的，留到下一轮。
- 按产出物整体审阅，只追问影响当前步骤的关键缺口，其余记为 PRD 未决问题。
- 用户的结论和依据记入 `questions.md`，并同步到 PRD。

## 完成检查

- 文档修改后，核对相对链接、出处标注，以及 PRD 与事实源是否一致。
- 未配置的验证能力明确记为缺失，不声称已通过。
