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
4. 过模型就绪门，验证读模型能力。消费方式的骨架按能力确定（白皮书 6.2），不再用小规模评测在几种形态间挑选；语义消费服务原型（Q-102）的试跑结果作废，原型代码留在 `proto/semantic-service` 分支（Q-103、Q-106）。依次：给金标题目标注能力 → 补完 W4 和别名 → 静态校验，再用读模型能力的题做一轮独立评测。已收尾（2026-12-14，Q-112）：模型层就绪；r12 总判定 86%、越界 2 次，未达到 US-1801 的产品验收标准，失败在服务与答题端，带入第 5 步。
5. 按发布计划交付（白皮书 10.3，Q-169、Q-230）。**进行中**：发布 1（F1～F9：项目知识库、学生背景、PS、申请与递交、问 AI、观测）的编码已完成，正在用测试环境从空库试用（工单 21），之后是部署（工单 15）和发布验收（工单 11）；进度见[工单地图](.scratch/release1-delivery/map.md)。

## 本地运行

需要 Docker、[uv](https://docs.astral.sh/uv/) 和 Node。

```bash
docker compose up -d                                   # PostgreSQL 和 Redis
export REDIS_URL=redis://127.0.0.1:63790/0              # 可以不设：没有 Redis 时页面在提交后和切回窗口时更新
uv sync && (cd web && npm install)
scripts/account create <登录名> consultant               # 建表并建登录账号；角色另有 operator（观测台）、supervisor（查看全部学生）
scripts/account roles <登录名> consultant,operator       # 变更角色；另有 disable、enable、reset-password，都留记录
uv run python -m scripts.dev_ask_fake                  # 后端（8000 端口，假模型，不产生费用）
(cd web && npm run dev)                                # 前端 http://localhost:5173
scripts/gate                                           # 合入门禁：全部测试与检查
```

测试环境和生产环境（区别见[总架构](docs/design/architecture.md)第 8 节；配置、账号和日志在 `var/env/<环境>/`，不入库）：

```bash
scripts/env test start                                 # http://localhost:5175；另有 stop、status
scripts/env test reset                                 # 重建测试环境，只保留项目知识库
scripts/env test students                              # 录入虚构学生
scripts/env test account disable <登录名>               # 管理这个环境的账号，操作同 scripts/account
scripts/env production start                           # http://localhost:5176，上线前的本机实例
```

实践中发现的白皮书问题记入[实践标准修订记录](docs/standard/revisions.md)，采纳后成批写入白皮书。白皮书不再冻结，实践中碰到的问题经采纳后随时写入（Q-109，取代 Q-106 的冻结约定）。

## 目录

| 路径 | 内容 |
|---|---|
| `docs/requirements/` | 产品需求文档（需求聚合体） |
| `GLOSSARY.md` | 业务术语表，术语的唯一定义处，PRD 引用它 |
| `server/` | 后端：业务模块、平台模块、后台任务 |
| `web/` | 前端 |
| `tests/` | 手写测试；业务规则由基于模型的测试从 `model/` 展开 |
| `migrations/`、`config/`、`scripts/` | 数据库迁移；学校配置与登记的外发地址；门禁与开发脚本 |
| `.scratch/release1-delivery/` | 发布 1 的工单与进度 |
| `docs/adr/` | 技术提案层：已确认且难以回退的决定 |
| `docs/design/` | 技术提案、架构设计、实现设计、模块详细设计；什么内容写在哪里见[目录说明](docs/design/README.md) |
| `docs/research/` | 带出处的调研 |
| `docs/ux/` | 界面约定；早期的页面地图和走查脚本（历史） |
| `docs/agents/` | 技能配置：issue tracker、triage 标签、领域文档规则；交付轨的 agent 分工 |
| `docs/sources/` | 事实源：用户陈述的整理记录、合同条文索引 |
| `docs/standard/revisions.md` | 实践标准（白皮书）的修订记录 |
| `docs/standard/metamodel-alignment.md` | 历史：元模型对齐工作文档，白皮书、外部 v3 元模型、S2A 三层架构的对照与待定事项（Q-096） |
| `docs/standard/metamodel-draft-v0.1.md` | 历史：统一元模型 v0.1 草稿，已由 `model/README.md` 取代。L1 业务语义、L2 决策场景、L3 工具（Q-096） |
| `docs/standard/instance-first-scenario.md` | 历史：首个场景的元模型实例草稿，用来检验各元素的去留 |
| `model/` | 业务语义模型（YAML）、校验与生成脚本 |
| `evals/golden/` | 金标测试集：构建标准、用例路径清单、开发集题目、依据链 |
| `docs/scenarios/first-scenario/questions.md` | 历次访谈的问题与结论；PRD 中 `Q-nnn` 的出处 |
| `lab/` | 语义挖掘方法和 skill 的试验，不属于本项目的工作顺序 |
| `external-docs/` | 外部参考材料，不是本项目的事实源 |

早期的业务发现整理稿、模型 v0.1、HTML 浏览页、问答评测集及其工具，已在需求整理后删除，存档于 Git 标签 `archive/pre-prd`，不作为依据。
