# 留学申请咨询服务：业务需求与业务语义模型

仓库：[`study-abroad-ontology`](https://github.com/acd19ml/study-abroad-ontology)。

整理个人留学申请咨询服务的业务需求，并在此基础上建立业务语义模型，最终让 AI 依据业务知识受限地推理、回答和操作。框架依据[业务语义模型驱动的 Agent 友好开发实践标准](业务语义模型驱动的%20Agent%20友好开发实践标准.html)。

## 入口

**[产品需求文档](docs/requirements/product-requirements-v0.1.md)是全部需求的聚合，阅读需求只看这一份。**

## 工作顺序

先定一个大一统的标准再装入业务信息，难以验证；现在改为用金标测试集驱动（见 `docs/sources/practice-direction-2026-11-05.md`）：

1. 梳理需求：需求文档 v0.1 已完成。
2. 构建金标测试集：按[构建标准](evals/golden/README.md)整理用例路径清单和题目；第一批 46 道已确认（2026-12-03，GS-026 于 2026-12-08 改写复核）；“直接读 PRD”基线总判定 96%（2026-12-08）；第二批实例题 14 道已审（Q-094、Q-095）；共 59 道已确认、1 道废弃，开发集 v0.1 已冻结（2026-12-10）；按当前 PRD 的基线 v0.2 总判定 95%。用户确认完成（2026-12-10）。
3. 分析如何定义业务语义模型标准：价值流、业务能力、业务流、业务活动、业务对象、业务实体等，以及它们之间的关系。先与元模型定义对齐，再展开。元模型已统一并写入白皮书 v3.0（Q-096、Q-097）；模型在 `model/`，三批均经用户审阅（Q-098 至 Q-101），静态验证依据覆盖率 100%。用户确认完成（2026-12-10）。
4. 根据金标的消费效果，决定用什么形态承载和消费业务知识。**下一步。**
5. 回头调整，再验证。

实践中发现的白皮书问题记入[实践标准修订记录](docs/standard/revisions.md)，采纳后成批写入白皮书。

## 目录

| 路径 | 内容 |
|---|---|
| `docs/requirements/` | 产品需求文档（需求聚合体） |
| `GLOSSARY.md` | 业务术语表，术语的唯一定义处，PRD 引用它 |
| `docs/adr/` | 已确认且难以回退的决定（按需创建） |
| `docs/agents/` | 技能配置：issue tracker、triage 标签、领域文档规则 |
| `docs/sources/` | 事实源：用户陈述的整理记录、合同条文索引 |
| `docs/standard/revisions.md` | 实践标准（白皮书）的修订记录 |
| `docs/standard/metamodel-alignment.md` | 元模型对齐工作文档：白皮书、外部 v3 元模型、S2A 三层架构的对照与待定事项（Q-096） |
| `docs/standard/metamodel-draft-v0.1.md` | 统一元模型 v0.1 草稿：L1 业务语义、L2 决策场景、L3 工具（Q-096） |
| `docs/standard/instance-first-scenario.md` | 首个场景的元模型实例草稿，用来检验各元素的去留 |
| `model/` | 业务语义模型草稿（YAML）与校验脚本（Q-098） |
| `evals/golden/` | 金标测试集：构建标准、用例路径清单、开发集题目、依据链 |
| `docs/scenarios/first-scenario/questions.md` | 历次访谈的问题与结论；PRD 中 `Q-nnn` 的出处 |
| `external-docs/` | 外部参考材料，不是本项目的事实源 |

早期的业务发现整理稿、模型 v0.1、HTML 浏览页、问答评测集及其工具，已在需求整理后删除，存档于 Git 标签 `archive/pre-prd`，不作为依据。
