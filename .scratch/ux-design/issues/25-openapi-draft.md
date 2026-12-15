# 25 假接口整理为 OpenAPI 草案

Status: needs-triage
Type: task
Blocked by: 23
出处：Q-120 之前的计划。记录：2026-12-14。

## 问题

代码原型的假接口（每个活动一个命令、每个对象一个查询、409 带违反的规则、预检）整理为接口草案。

## 建议

设计定稿后做。

## 参考

假接口在分支 `proto/ui-pages` 的 `app/agent/proto_api.py`（`git show proto/ui-pages:app/agent/proto_api.py`），按 ADR 0003 第 2 节的约定写；Q-126～Q-138 之后的模型改动（新活动、策略、事件）需一并反映。

## 归属（2026-12-15）

移入切片 2 交付第一步，见 .scratch/slice-2-delivery/issues/04-delivery-step1-data-flow.md（Q-149）。
