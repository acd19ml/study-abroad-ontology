# 实现设计

- 状态：接口、数据表和工程约定已定稿（Q-207、Q-208）；模块设计的审阅状态见第 6 节。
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
| 第 6 节 模块详细设计 | 本文，各模块在 [modules/](modules/) |
| 由脚本生成的表格 | [generated/](generated/) |

## 6. 模块详细设计

每个模块一个文件，按依赖顺序写，写完一批审一批（Q-208）。

| 批次 | 模块 | 状态 |
|---|---|---|
| 1 | [`activity` 业务活动入口](modules/platform/activity.md)、[`rules` 规则与事实](modules/platform/rules.md)、[`projection` 投影](modules/platform/projection.md) | 已审阅 |
| 2 | [`ps` PS 稿件](modules/business/ps.md)、[`application` 申请与递交](modules/business/application.md) | 已审阅 |
| 3 | [`program_knowledge`](modules/business/program_knowledge.md)、[`student_profile`](modules/business/student_profile.md)、[`control`](modules/platform/control.md)、[`tasks`](modules/platform/tasks.md)、[`files`](modules/platform/files.md)、[`llm`](modules/platform/llm.md) | 已审阅 |
| 4 | [`ask_ai`](modules/ask_ai/ask_ai.md)、[`semantic`](modules/ask_ai/semantic.md)、[`observe`](modules/platform/observe.md)、[`auth`](modules/platform/auth.md)、[`web`](modules/platform/web.md) | 已审阅，共用[回答协议](modules/ask_ai/ask-ai-answer.md)；[工具与查询](modules/ask_ai/agent-tools.md) |
| 编码阶段增补 | [`query` 查询入口](modules/platform/query.md)、[`notify` 变化通知](modules/platform/notify.md) | 随工单 24、29 编写 |

## 7. 文档怎样跟上代码（Q-264）

- 改动接口、表或模块职责的提交，同时改对应的文档；接口清单由门禁核对，数据表明细和状态机由脚本生成。
- 能从代码直接读出的事实（文件名、函数、字段）不在文档中逐项抄写；确需写的，写在模块文档的“实现说明”中。

## 8. 待确认

| 问题 | 谁定 | 什么时候定 |
|---|---|---|
| 问 AI 发给大模型的内容中是否替换学生姓名 | 用户 | 接入真实学生信息之前 |

各任务使用的大模型、运行记录的保存期限见[总架构](../architecture/overview.md)第 14 节。
