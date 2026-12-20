# 09 F8 问 AI

Status: ready-for-agent
Type: task
Blocked by: 08
出处：Q-230。记录：2026-12-20。

`ask_ai`、`semantic`：按[回答协议](../../../docs/design/ask-ai-answer.md)（Q-226）实现：系统卡片、比较表、`offer_choices`、行内引用解析与“无依据”、SSE 事件、停止、焦点、会话。

## 完成条件
- 协议测试（假模型、假工具）全部通过（协议第 8 节）。
- 提示词和工具描述不取材于验收问题。用真实模型跑发布 1 中 F8 相关题另开会话做（编码会话不读题，7.4），费用先估算、经用户同意。
