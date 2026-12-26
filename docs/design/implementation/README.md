# 实现设计

- 状态：接口、数据表和工程约定已定稿（Q-207、Q-208）；各模块的审阅状态写在各自文档开头。
- 上层：[总架构](../architecture/overview.md)、[后端架构](../architecture/backend.md)、[agent 架构](../architecture/agent.md)、[前端架构](../architecture/frontend.md)。
- 对应的模型：`model/contexts/apply/` 的 BA-L1。运行使用的模型版本由[投影](modules/platform/projection.md)记录，写入每次运行的记录。
- 范围：[PRD](../../requirements/product-requirements-v0.1.md) 发布 1 的 F1～F9。
- 成员编号的唯一来源是 [ADR 0002](../../adr/0002-stable-member-keys-and-evolution.md)。

发布 1 中 AI 的能力：

| 能力 | 范围 | 设计 |
|---|---|---|
| 解释 | 名词、规则、流程、能力边界 | [语义服务](modules/ask_ai/semantic.md)、[工具与查询](modules/ask_ai/agent-tools.md) |
| 查询 | 提问人数据范围内的学生、申请、稿件，以及共用的项目资料 | 同上 |
| 判断 | 真实对象能否执行、缺什么；假设的情况 | 同上，由[规则](modules/platform/rules.md)求值 |
| 提取 | 背景事实，顾问确认后写入；岭南、教大的项目要求，写入后待核对 | [student_profile](modules/business/student_profile.md)、[program_knowledge](modules/business/program_knowledge.md) |
| 执行业务操作 | 不提供 | — |

| 内容 | 文档 |
|---|---|
| 第 1 节 数据表 | [data-tables.md](data-tables.md) |
| 第 2 节 接口 | [api.md](api.md) |
| 第 3～5 节 迁移、工程工具、工程约定 | [conventions.md](conventions.md) |
| 部署、发布、备份和恢复 | [deployment.md](deployment.md) |
| 第 6 节 模块详细设计 | 本文，各模块在 [modules/](modules/) |
| 由脚本生成的表格 | [generated/](generated/) |

## 6. 模块详细设计

每个模块一个文件，写流程、状态和出错处理。各模块有哪些接口、查询、表、出口和配置，见由代码生成的[清单](generated/inventory.md)。

| 类别 | 模块 |
|---|---|
| 业务模块 | [`student_profile` 学生与背景事实](modules/business/student_profile.md)、[`program_knowledge` 项目知识库](modules/business/program_knowledge.md)、[`application` 申请与递交](modules/business/application.md)、[`ps` PS 稿件](modules/business/ps.md) |
| 问 AI | [`ask_ai`](modules/ask_ai/ask_ai.md)、[执行](modules/ask_ai/ask-ai-run.md)、[上下文压缩](modules/ask_ai/ask-ai-compaction.md)、[回答协议](modules/ask_ai/ask-ai-answer.md)、[工具与查询](modules/ask_ai/agent-tools.md)、[`semantic` 语义服务](modules/ask_ai/semantic.md) |
| 平台模块 | [`activity` 业务活动入口](modules/platform/activity.md)、[`rules` 规则与事实](modules/platform/rules.md)、[`projection` 投影](modules/platform/projection.md)、[`query` 查询入口](modules/platform/query.md)、[`control` 控制层](modules/platform/control.md)、[`tasks` 任务](modules/platform/tasks.md)、[`notify` 变化通知](modules/platform/notify.md)、[`files` 文件](modules/platform/files.md)、[`llm` 大模型调用](modules/platform/llm.md)、[`observe` 运行观测](modules/platform/observe.md)、[`auth` 登录与权限](modules/platform/auth.md)、[`web` 接口层](modules/platform/web.md) |

## 7. 文档怎样跟上代码（Q-264）

- 改动接口、表或模块职责的提交，同时改对应的文档；各模块的清单、数据表明细和状态机由脚本生成，门禁核对它们与代码一致。
- 能从代码直接读出的事实（文件名、函数、字段）不在文档中逐项抄写。

未决问题见[总架构](../architecture/overview.md)第 14 节；学生姓名和运行记录的处理见[数据保护](../architecture/data-protection.md)。
