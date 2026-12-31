# lab：试验性内容

这里放语义挖掘方法和相关 skill 的试验性工作。它们不属于本仓库留学咨询场景的工作顺序（见根目录 `AGENTS.md`），不受 PRD 约束，也不作为本项目的事实源。

## 目录

| 目录 | 内容 | 是否入库 |
|---|---|---|
| `mining-method/` | 语义挖掘流水线的开发方法论，以一套 agent 技能落地（原在仓库根目录） | 入库 |
| `skills/compare-artifacts/` | 无版本记录的产物对比技能（原在仓库根目录） | 入库 |
| `skills/metagraph-job-inventory/` | 定时任务清单 skill：找出全部定时任务，对账并输出统一格式的 `Job.md` | 入库（不含具体企业系统的信息） |
| `skills/metagraph-job-extract/` | 定时任务语义挖掘 skill：解析 `Job.md`，按 Job 原始件 V2 规范产出业务语义文档和证据文件，支持续跑和增量 | 入库（不含具体企业系统的信息） |
| `skills/metagraph-tenant-permission/` | 租户权限语义提取 skill：从 SaaS 租户仓的 5 张权限 CSV 提取角色、功能点、权限点和关系，写成 `Permission.md` | 入库（不含具体企业系统的信息） |
| `tools/db-snapshot/` | 可选的取数工具：从 GaussDB 只读取得过程源码、库内定时作业和任务配置，存成快照供上面两个 skill 使用 | 入库（配置和快照不入库） |
| `skills/tests/` | 上面三个 `metagraph-` skill 的脚本测试，虚构样本 | 入库 |
| `ocr-compare/` | 留学咨询项目上传文件解析的 OCR 引擎比较（Q-239），虚构样本 | 入库 |
| `designs/` | 设计方案：定时任务语义抽取 skill 及其 V2 改造方案、租户权限语义提取 skill、业务语义抽取评测工作流 | 入库（含元模型中与定时任务相关的定义；企业系统线索已泛化） |
| `notes/job-mining/` | 定时任务挖掘的过程笔记与待确认清单 | 仅本地 |
| `inputs/` | 外部提供的输入材料，如人工整理的任务清单片段 | 仅本地 |

## 为什么部分内容只留在本地

“仅本地”的目录来自企业材料：

- 照录了企业元模型的定义。企业元模型所在的 `external-docs/` 本来就不入库；
- 含有企业系统的线索或个人信息。

本仓库推送到公开的远程仓库，所以这些目录已写入 `.gitignore`。需要分享时，先脱敏再移出这些目录。

## 各部分之间的关系

```
designs/定时任务语义抽取skill设计方案.md ──落成──▶ skills/metagraph-job-inventory/ ──Job.md──▶ skills/metagraph-job-extract/
designs/业务语义抽取评测工作流设计思路.md ──以定时任务为第一个评测对象，与上面同步建设
notes/job-mining/                       ──设计方案的过程材料；00-待确认清单.md 汇总待确认项
inputs/                                 ──人工整理清单、摸底报告和公司项目规则
mining-method/                          ──开发和维护挖掘流水线的方法论（通用）
skills/compare-artifacts/               ──对比两次产物的工具技能
```
