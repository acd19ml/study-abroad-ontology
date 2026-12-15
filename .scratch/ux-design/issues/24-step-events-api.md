# 24 按步骤推送事件的接口

Status: needs-triage
Type: task
Blocked by: 07, 08
出处：Q-122 补充、Q-123。记录：2026-12-14。

## 问题

流式和微组件要求语义服务与 agent 运行时每完成一步推送一条事件，带节点、边、判定结果；现在的 /api/ask 是一次性返回。

## 建议

设计定稿后与 OpenAPI 草案一起定事件类别和字段。

## 归属（2026-12-15）

移入切片 2 交付第一步，见 .scratch/slice-2-delivery/issues/04-delivery-step1-data-flow.md（Q-149）。
