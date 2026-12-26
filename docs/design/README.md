# 设计文档目录

需求在 [PRD](../requirements/product-requirements-v0.1.md)，界面约定在 [docs/ux](../ux/conventions.md)，本目录写怎样实现需求。分法见 Q-279。

从抽象到具体分三层：

```
proposal/          该不该做、选哪条路
architecture/      整体怎样组织：总架构 overview.md 和五份分架构
implementation/    具体怎样实现
  api.md  data-tables.md  conventions.md
  modules/         模块详细设计：business/ 业务模块、ask_ai/ 问 AI、platform/ 平台模块
  generated/       由脚本生成，不手改
```

每类内容的写法见 [docs/standards/](../standards/)，改动前先读。

## 先看哪份

| 想知道 | 看 |
|---|---|
| 为什么做、为什么选这个方案 | [技术提案](proposal/technical-proposal-release1.md)；难回退的决定在 [ADR](../adr/) |
| 系统整体由什么组成、怎样协作、怎样部署 | [总架构](architecture/overview.md)，从“系统全景”看起 |
| 业务语义模型的结构、构建和消费 | [语义模型架构](architecture/semantic-model.md)；写成什么、何时改元模型见[元模型标准](../standards/metamodel.md)；字段和写法见[编写约定](../../model/README.md) |
| 使用大模型的功能怎样分层、编排、评测和观测 | [agent 架构](architecture/agent.md) |
| 学生资料经过哪些环节，怎样保护，保存多久 | [数据保护](architecture/data-protection.md) |
| 后端怎样分层，读写经过哪些检查，模块怎样协作 | [后端架构](architecture/backend.md) |
| 前端怎样分层，组件怎样共用，数据怎样刷新 | [前端架构](architecture/frontend.md) |
| 接口、数据表、工程约定 | [接口](implementation/api.md)、[数据表](implementation/data-tables.md)、[工程约定](implementation/conventions.md)，总览见[实现设计](implementation/README.md) |
| 生产环境怎样构建、发布、备份、恢复和退回 | [部署与运维](implementation/deployment.md) |
| 某个模块的输入、输出、状态、出错处理 | [modules/](implementation/modules/) 各子目录下的同名文件 |
| 有哪些角色和权限，各能访问哪些数据 | [auth](implementation/modules/platform/auth.md) |
| 问 AI 有哪些工具和查询，参数、返回和出错怎样处理 | [工具与查询](implementation/modules/ask_ai/agent-tools.md) |
| 问 AI 的上下文怎样组成，失败怎样重试和继续，留下什么记录 | [问 AI 的执行](implementation/modules/ask_ai/ask-ai-run.md) |
| 会话变长以后怎样压缩上下文 | [上下文压缩](implementation/modules/ask_ai/ask-ai-compaction.md) |
| 问 AI 的回答由谁产生、怎样引用 | [回答协议](implementation/modules/ask_ai/ask-ai-answer.md) |
| 表的列、约束，状态怎样转换 | [数据表明细](implementation/generated/data-tables.md)、[状态机](implementation/generated/states.md)，由脚本生成，不手改 |
| 某个模块有哪些接口、查询、表、出口和配置 | [各模块的清单](implementation/generated/inventory.md)，由代码生成，不手改 |
| 模型允许有哪些节点、字段和关系 | [元模型表格](implementation/generated/metamodel.md)，由脚本生成，不手改 |

## 规则

- 改动先判断属于哪一层，从受影响的最高一层开始，见[架构标准](../standards/architecture.md)第 2 节。
- 一件事只写一处，别处放链接。
- 正文只写设计和理由。做到哪一步写在工单，评测结果写在评测报告，讨论过程留在 [questions.md](../scenarios/first-scenario/questions.md)。
- 每张架构图写明各层的职责、边界和划分理由。
- 每份文档按自己的职责把事情说清楚，读者不需要先读其他方法论材料：不引用白皮书和外部文章，用到的概念在首次出现处说明。
- 使用标准的软件工程术语，不用口语和自造词；一句能说清的不展开成段。
- 改动接口、表或模块职责的提交，同时改对应的文档（Q-264）。
