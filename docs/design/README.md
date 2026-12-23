# 设计文档目录

需求在 [PRD](../requirements/product-requirements-v0.1.md)，界面约定在 [docs/ux](../ux/conventions.md)，本目录写怎样实现需求。分法见 Q-279。

## 先看哪份

| 想知道 | 看 |
|---|---|
| 为什么做、为什么选这个方案 | [技术提案](technical-proposal-release1.md)；难回退的决定在 [ADR](../adr/) |
| 系统整体由什么组成、怎样协作、怎样部署 | [总架构](architecture.md)，从“系统全景”看起 |
| 前端、后端、agent 各自怎样分层 | 三份架构，尚未写，见下 |
| 接口、数据表、工程约定 | [实现设计](implementation.md) |
| 某个模块的输入、输出、状态、出错处理 | [modules/](modules/) 下同名文件 |
| 问 AI 的回答由谁产生、怎样引用 | [回答协议](modules/ask-ai-answer.md) |
| 表的列、约束，状态怎样转换 | [数据表明细](generated/data-tables.md)、[状态机](generated/states.md)，由脚本生成，不手改 |

## 计划中的文档

按此顺序写，每份经用户审阅再写下一份（工单 23）：

1. `architecture/agent.md`：agent 的分层、查询路径、与已有接口的关系、身份与数据范围、防夹带指令、响应时间与单次费用目标。
2. `architecture/backend.md`：后端的分层与模块依赖，多数内容从总架构移入。
3. `architecture/frontend.md`：前端的分层、组件与数据的关系。
4. `modules/agent-tools.md`：工具和查询目录的参数、返回和出错处理。

## 规则

- 改动先判断属于哪一层：该不该做属于技术提案，由什么组成属于架构，具体怎样实现属于实现设计。
- 一件事只写一处，别处放链接。
- 正文只写现在的设计和理由，讨论过程留在 [questions.md](../scenarios/first-scenario/questions.md)。
- 每张架构图写明各层负责什么、不负责什么、为什么这样分。
- 改动接口、表或模块职责的提交，同时改对应的文档（Q-264）。
