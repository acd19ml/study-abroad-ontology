# 实现设计（草稿）

- 状态：草稿。内容来自 [ADR 0003](../adr/0003-engineering-conventions.md) 原第 2 节，用户已于 Q-117 确认；2026-12-16 按三类决策层级移入本文（Q-166），只搬原文，去掉翻译层，未加新的设计决定。
- 进度：接口初版已写（2026-12-20，Q-199）；数据表初版、模块划分、定稿、详细设计待做。尚未按六步法评审（Q-162 第 3、4 条）。现有代码（`backend/`、`app/`）按 ADR 0004 重写，不作本文依据；接口初版、数据表、模块划分时在本文上修改，偏离模型推出的形状处记理由。
- 成员编号的唯一来源是 [ADR 0002](../adr/0002-stable-member-keys-and-evolution.md)。

## 1. 数据库映射

| 模型 | 数据库 |
|---|---|
| 业务对象 | 一张表，表名取对象 ID 的名称部分（`application`） |
| 记录属性 | 一列，列名取成员编号；枚举存取值编号（`'abandoned'`），不存中文名 |
| 状态 | 列 `status`，存状态编号；合法转换由领域层检查 |
| 组合关系 | 成员表带所属对象外键，随所属对象删除 |
| 引用关系 | 外键，被引用方不可删除 |
| 关联关系 | 关联表 `<源>__<目标>` |
| 留存的业务事实 | 事实表 `fact_<名称部分>`：对象主键、取值编号、依据、计算时间、模型版本 |
| 事件 | 事件表：事件 ID、对象主键、携带数据、发生时间、模型版本 |
| 运行记录 | 运行记录表（[架构设计](architecture.md)第 6 节） |

运行记录的字段（从架构设计移入，Q-197）：运行 ID、时间、运行类型（问 AI、后台 AI 活动、文件解析）、模型版本、所用大模型、问题或输入引用、工具调用（工具名、参数、返回的元素 ID 与返回内容或实例快照）、回答、引用的元素 ID 与成员编号、文件解析成功的步骤、耗时、用量与费用。记录里只用 ID 和编号，不用名称（ADR 0002）。反馈：运行 ID、反馈人、说明（可不填）。

每张对象表另有：主键 `id`（UUID）、`created_at`、`updated_at`、`updated_by`、`row_version`（乐观锁）、`model_version`。不做软删除：“放弃”“废弃”是状态，不是删除。

## 2. 接口（初版，Q-198、Q-199）

初版按白皮书第 10 步：以 BA-L1 为底稿，结合原型的页面任务，更看逻辑关联；模块划分后定稿。只覆盖发布 1，不为发布 2 预留。编码时用 FastAPI 从代码生成 OpenAPI 并入库，本地检查比对与本节一致。

### 2.1 通用约定

- 每个业务活动一个命令接口，按活动命名、挂在所属资源下（`POST /applications/{id}/record-submitted`），不做通用的活动接口；请求是活动的输入和参数（字段名用成员编号），请求头带幂等键。
- 成功：返回回执——状态转换、写入的成员编号、产生的事件、模型版本。
- 失败：

  | 情形 | 状态码 | 返回 |
  |---|---|---|
  | 前置条件不满足 | 409 | 活动 ID、未满足的条件，说明文字从模型取 |
  | 违反约束规则 | 422 | 规则 ID（如 `rule.apply.checklist_before_submit`），说明文字从模型取 |
  | 没有权限点 | 403 | 权限点 |
  | 未登录 | 401 | — |

- 查询不按页面层层嵌套，用关联查询（`/applications?student=`）；可按关系展开；事实随对象返回。
- 权限点 `<角色>:<活动名称部分>`：顾问拥有发布 1 全部活动；运营只有观测台的查询（Q-196）。
- 耗时操作（上传解析、提取、重新同步）返回任务 ID，页面轮询任务状态（Q-194）。
- 接口不按页面定制；接口版本随模型版本整体发布（白皮书 6.8），不另设 v2。

### 2.2 登录

`POST /session` 登录；`DELETE /session` 退出；`GET /me` 当前用户与角色（架构设计 9.2）。

### 2.3 F1 项目要求

| 接口 | BA-L1 |
|---|---|
| `GET /programs?country=&school=`；`GET /programs/{id}`（各申请季、分支的要求，手动修正、冲突、差异） | `obj.apply.program`、`obj.apply.program_requirement` 等 |
| `POST /programs/resync` | `act.apply.request_resync` |
| `POST /requirements/{id}/verify` | `act.apply.verify_ai_requirement` |
| `POST /requirements/{id}/manual-corrections` | `act.apply.record_manual_correction` |
| `POST /conflicts/{id}/confirm`（选定方案） | `act.apply.confirm_conflict` |
| 不提供接口：后台任务执行 | `act.apply.query_requirement`、`act.apply.sync_official_site`、`act.apply.ai_extract_requirement` |

### 2.4 F2 学生与背景事实

| 接口 | BA-L1 |
|---|---|
| `GET /students`；`GET /students/{id}`（背景事实、申请列表） | `obj.apply.student`、`obj.apply.background_fact` |
| `POST /students` | `act.apply.create_student`（Q-199） |
| `POST /students/{id}/fact-extractions`（粘贴文本或文件 ID），返回任务 ID | `act.apply.extract_background_facts`（出草稿） |
| `GET /fact-extractions/{id}`（草稿）；`POST /fact-extractions/{id}/confirm`（逐条确认或修改） | 控制层确认 → `act.apply.record_background_fact` |
| `POST /background-facts/{id}/corrections`（经提取流程） | `act.apply.correct_background_fact` |

### 2.5 F6 申请、申请材料清单与递交

| 接口 | BA-L1 |
|---|---|
| `GET /applications?student=&status=`；`GET /applications/{id}` | `obj.apply.application`、`obj.apply.material_checklist`、`obj.apply.checklist_item` |
| `POST /applications`（学生、项目、申请季、分支、目标批次） | `act.apply.record_intention` |
| `POST /applications/{id}/change-target-round` | `act.apply.change_target_round` |
| `POST /applications/{id}/mark-other-materials-final`；`POST /applications/{id}/unmark-other-materials-final` | `act.apply.mark_other_materials_final`、`act.apply.unmark_other_materials_final`（Q-199） |
| `POST /applications/{id}/send-checklist` | `act.apply.send_checklist` |
| `POST /applications/{id}/checklist-confirmations`（清单项 ID 列表，全部确认即传全部） | `act.apply.record_checklist_confirmation` |
| `POST /checklist-items/{id}/undo-confirmation`；`POST /checklist-items/{id}/replace-material` | `act.apply.undo_checklist_confirmation`、`act.apply.replace_checklist_material` |
| `POST /applications/{id}/record-submitted`；`POST /applications/{id}/correct-submitted` | `act.apply.record_submitted`、`act.apply.correct_submitted` |
| `POST /applications/{id}/abandon`；`POST /applications/{id}/restore` | `act.apply.abandon_application`、`act.apply.restore_application` |
| 不提供接口：由事件登记为后台任务 | `act.apply.refresh_checklist_ps` |

### 2.6 F3～F5、F7 PS 稿件

| 接口 | BA-L1 |
|---|---|
| `GET /applications/{id}/ps`（稿件、版本时间线、状态和下一步）；`GET /ps-versions/{id}`（正文、计数、检查结果）；`GET /ps-versions/{id}/diff?against=` | `obj.apply.ps_document`、`obj.apply.ps_version` |
| `POST /applications/{id}/ps/student-edits`；`POST /applications/{id}/ps/manual-drafts`（文件 ID），返回任务 ID | `act.apply.upload_student_edit`、`act.apply.upload_manual_draft` |
| `POST /ps-versions/{id}/record-student-review`、`/undo-student-review`、`/record-final-confirmation`、`/undo-final-confirmation` | `act.apply.record_student_review`、`act.apply.undo_student_review`、`act.apply.record_final_confirmation`、`act.apply.undo_final_confirmation` |
| 不提供接口：系统执行 | `act.apply.check_ps`、`act.apply.recheck_ps` |

### 2.7 文件与任务

- `POST /files` 上传，返回文件 ID；原始文件照常保存。
- `GET /tasks/{id}` 任务状态。
- `POST /tasks/{id}/pasted-text` 兜底链最后一步，顾问粘贴正文。
- `POST /tasks/{id}/retry` 重试“失败待处理”的任务。

### 2.8 工作台

`GET /workbench-items`：汇总项目要求有变化、冲突待确认、AI 抽取待核对、解析失败待处理、待递交等事项。偏离“查询不按页面定制”，理由：这些事项分散在 5 种对象上，工作台需要一次取齐（Q-199）。

### 2.9 F8 问 AI

- `POST /conversations` 新建会话；`GET /conversations` 只返回自己的会话（Q-136）。
- `POST /conversations/{id}/messages`（问题、对话焦点）：SSE 返回，事件依次为推理、回答，结束事件带运行 ID（Q-198）。

### 2.10 F9 观测与反馈

- `POST /runs/{id}/feedback`：顾问标“答错了”。
- `GET /runs?type=&view=&from=`、`GET /runs/{id}`：运营查看轨迹、评价、费用。

### 2.11 投影

`GET /projection/labels`：页面取用的名称和口径，页面代码不写业务名称。

## 3. 迁移

迁移语句按 `model/migrations/` 的迁移声明编写（ADR 0002），不使用比对数据库自动生成迁移的工具。

## 4. 工程工具

- 接口定义写成 OpenAPI，前端类型由它生成（ADR 0004）。
- 后端只用 Python，规则表达式复用 `model/expr.py`，只有一套实现（ADR 0004）；原先的 Go 工具（oapi-codegen、sqlc、Go 规则实现与两边一致检查）随之作废（Q-197）。
- Python 侧的接口框架、数据访问方式在实现设计时定（待定）。
- 部署环境不设 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY`（ADR 0006；从架构设计移入，Q-197），由本地检查“外发地址”核对。

这些工具从设计格式生成代码，属于工程选择，不是从模型生成代码（ADR 0003 第 2 节）。
