# 实现设计（草稿）

- 状态：草稿。内容来自 [ADR 0003](../adr/0003-engineering-conventions.md) 原第 2 节，用户已于 Q-117 确认；2026-12-16 按三类决策层级移入本文（Q-166），只搬原文，去掉翻译层，未加新的设计决定。
- 进度：接口初版（Q-199）、数据表初版（Q-200）已写，待用户审阅；模块划分、定稿、详细设计待做。尚未按六步法评审（Q-162 第 3、4 条）。现有代码（`backend/`、`app/`）按 ADR 0004 重写，不作本文依据；接口初版、数据表、模块划分时在本文上修改，偏离模型推出的形状处记理由。
- 成员编号的唯一来源是 [ADR 0002](../adr/0002-stable-member-keys-and-evolution.md)。

## 1. 数据表（初版）

### 映射规则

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

运行记录的字段（从架构设计移入，Q-197）：运行 ID、时间、运行类型（问 AI、后台 AI 活动、文件解析、业务活动）、模型版本、所用大模型、问题或输入引用、工具调用（工具名、参数、返回的元素 ID 与返回内容或实例快照）、回答、引用的元素 ID 与成员编号、文件解析成功的步骤、耗时、用量与费用。记录里只用 ID 和编号，不用名称（ADR 0002）。反馈：运行 ID、反馈人、说明（可不填）。

每张对象表另有：主键 `id`（UUID）、`created_at`、`updated_at`、`updated_by`、`row_version`（乐观锁）、`model_version`。不做软删除：“放弃”“废弃”是状态，不是删除。

补充规则（数据表初版，Q-200）：

| 模型 | 数据库 |
|---|---|
| 身份（identity） | 唯一约束 |
| 引用类型的属性、角色类型的属性 | 外键列 `<成员编号>_id`（角色指向 `app_user`） |
| 文件类型的属性 | 外键列 `<成员编号>_id`，指向 `stored_file` |
| 列表类型的属性 | 简单文本列表用 `text[]`；带结构的记录（如更正记录、递交记录改正）用 `jsonb`，结构在模块详细设计中定 |
| 没有留存的业务事实 | 不建表，查询时由求值器现算 |

### 1.1 ER 图（发布 1 的业务表）

```mermaid
erDiagram
  school ||--o{ program : "项目所属学校"
  school ||--o| school_source_policy : "来源策略"
  program ||--o{ program_requirement : "各申请季的要求"
  program_requirement ||--o{ application_round : "申请批次"
  program_requirement ||--o{ min_condition_item : "最低申请条件项"
  program_requirement ||--o{ manual_correction : "手动修正"
  program_requirement ||--o{ requirement_conflict : "冲突记录"
  program_requirement ||--o{ requirement_change : "差异记录"
  student ||--o{ background_source_text : "背景原文"
  student ||--o{ background_fact : "背景事实"
  background_fact }o--o{ background_source_text : "依据的原文"
  student ||--o{ application : "申请"
  program_requirement ||--o{ application : "适用的要求"
  application_round ||--o{ application : "目标批次"
  application ||--o| material_checklist : "申请材料清单"
  material_checklist ||--o{ checklist_item : "清单项"
  application ||--|| ps_document : "项目最终稿"
  ps_document ||--o{ ps_version : "版本"
  ps_version ||--o{ ps_answer : "回答"
  ps_version ||--o| fact_ps_over_limit : "是否超长（留存）"
  checklist_item }o--o| ps_version : "最终版本"
  stored_file ||--o{ ps_version : "原始文件"
  stored_file ||--o{ background_source_text : "原始文件"
  app_user ||--o{ student : "负责顾问"
```

### 1.2 业务表清单

列名取成员编号（见 `model/contexts/apply/objects.yaml`），下表只列外键、唯一约束和要说明的列；每张表另有通用列。

| 表 | BA-L1 | 外键 | 唯一约束 | 说明 |
|---|---|---|---|---|
| `school` | `obj.apply.school` | — | `school_name` | |
| `program` | `obj.apply.program` | `school_id` | `school_id, program_name` | `program_page`、`streams` 为 `text[]`；官网页面的维护方式待 OQ-32 |
| `school_source_policy` | `obj.apply.school_source_policy` | `school_id` | `school_id` | `common_pages` 为 `text[]`；成员 `school`（文本）由外键代替，见第 1.6 节 |
| `program_requirement` | `obj.apply.program_requirement` | `program_id` | `program_id, season, stream` | `required_materials` 为 `text[]`；`obtained_by` 为 `ai_unverified` 的即复核列表 |
| `application_round` | `obj.apply.application_round` | `program_requirement_id` | `program_requirement_id, round_name` | |
| `min_condition_item` | `obj.apply.min_condition_item` | `program_requirement_id` | `program_requirement_id, score_item` | |
| `manual_correction` | `obj.apply.manual_correction` | `program_requirement_id`、`corrected_by_id` | `program_requirement_id, corrected_item` | |
| `requirement_conflict` | `obj.apply.requirement_conflict` | `program_requirement_id` | `program_requirement_id, item, found_at` | |
| `requirement_change` | `obj.apply.requirement_change` | `program_requirement_id` | `program_requirement_id, item, synced_at` | |
| `student` | `obj.apply.student` | `responsible_consultant_id` | `name, created_on` | |
| `background_source_text` | `obj.apply.background_source_text` | `student_id`、`file_id` | `student_id, pasted_at` | |
| `background_fact` | `obj.apply.background_fact` | `student_id` | `student_id, fact_no` | `corrections` 为 `jsonb` |
| `background_fact__background_source_text` | `rel.apply.fact_from_source_text` | 两侧 | 两侧 | 关联表 |
| `application` | `obj.apply.application` | `student_id`、`program_requirement_id`、`target_round_id` | `student_id, program_requirement_id` | `status`；`submit_corrections` 为 `jsonb`；见第 1.6 节 |
| `material_checklist` | `obj.apply.material_checklist` | `application_id` | `application_id` | |
| `checklist_item` | `obj.apply.checklist_item` | `material_checklist_id`、`final_version_id` | `material_checklist_id, material` | |
| `ps_document` | `obj.apply.ps_document` | `application_id` | `application_id` | |
| `ps_version` | `obj.apply.ps_version` | `ps_document_id`、`source_file_id` | `ps_document_id, version_no` | `status`；`body` 为核对过的正文 |
| `ps_answer` | `obj.apply.ps_answer` | `ps_version_id` | `ps_version_id, seq` | 见第 1.7 节 |
| `fact_ps_over_limit` | `fact.apply.ps_over_limit`（留存） | `ps_version_id` | `ps_version_id` | 取值编号、依据（检查时的上限与计数）、计算时间、模型版本 |
| `event` | 事件 | — | — | 事件 ID、对象表名与主键、携带数据（`jsonb`）、发生时间、模型版本 |

发布 1 不建表的对象（随所属发布再建）：PS 编写标准、追问清单、PS 检查意见（发布 2）；客户材料、项目建议、其他文书、语言准备跟进、变化、提醒（后续）。留存的事实“达标判断”随判断达标（后续）再建表。

### 1.3 模型之外的表

这些表不对应 BA-L1 元素，按白皮书第 10 步写明用途（Q-200）。

| 表 | 用途 | 主要列 |
|---|---|---|
| `app_user` | 登录账号（顾问、运营，架构设计 9.2） | 登录名、密码哈希、角色 |
| `user_session` | 会话 | 用户、令牌哈希、过期时间 |
| `stored_file` | 上传文件；原始文件存数据盘，表中只记元数据 | 路径、文件名、类型、大小、哈希、上传人、解析状态、解析成功的步骤、解析出的文字 |
| `task` | 任务表（ADR 0005、架构设计 9.4） | 类型、参数（`jsonb`）、状态、租约到期时间、尝试次数、错误、幂等键、关联对象 |
| `control_draft` | 控制层的草稿（执行前确认），如提取背景事实的结果 | 业务活动 ID、对象、草稿内容（`jsonb`）、状态（待确认、已确认、已放弃）、确认人与时间、运行 ID |
| `run` | 运行记录（架构设计 9.5）：问 AI、后台 AI 活动、文件解析、业务活动入口的每次执行 | 见第 1 节运行记录字段；业务活动的执行（含撤销记录）也记在这里 |
| `run_feedback` | “答错了” | 运行 ID、反馈人、说明 |
| `conversation`、`conversation_message` | 问 AI 的会话与消息 | 所属用户；每问的对话焦点、运行 ID |
| `idempotency_key` | 命令接口的幂等键 | 键、接口、回执、过期时间 |
| `site_parse_rule`（占位） | 各校官网解析规则与页面的后台维护 | 待 OQ-32 定后设计 |

### 1.4 业务事实

只有模型标为留存的事实建表：发布 1 只有“是否超长”（`fact_ps_over_limit`），检查时写入，供追溯当时的结论。其余（还没递交、材料已全部定稿、待递交、全部确认、是当前版本、PS 长度要求可用、要求存在冲突、目标批次窗口）查询时由求值器现算，不存。

### 1.5 数据访问与迁移

- 用 SQLAlchemy Core 写 SQL，不用 ORM：表由模型推出，写入只经业务活动入口，用不到对象映射（Q-200）。
- 迁移按 `model/migrations/` 的迁移声明手写（第 3 节、ADR 0002），不用比对数据库自动生成迁移的工具。首次生成数据库结构时成员编号生效，此后改编号要写迁移声明。

### 1.6 偏离 BA-L1 底稿之处

| 位置 | 偏离 | 理由 |
|---|---|---|
| `school_source_policy.school` | 文本成员改为外键 `school_id` | 身份就是学校，用外键才能保证与 `school` 一致 |
| `application` 身份 | 模型身份为“学生 + 项目要求.申请项目 + 项目要求.申请季”，表上用 `student_id, program_requirement_id` | 项目要求的身份含分支；一个项目只选一个分支（`rule.apply.one_stream`）要另加约束：同一学生、同一项目、同一申请季只有一条申请，在入口检查 |

### 1.7 待确认

- `ps_answer` 在模型中只有序号和词数，没有回答正文；按要点分别作答时，每个回答的正文从哪里来（从版本正文切分，还是单独存）模型没写。建议回第 4 步补成员“回答正文”，待用户确认后改模型（Q-200）。
- 官网页面与解析规则的维护表等 OQ-32。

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
- 接口用 FastAPI（Q-198）；数据访问用 SQLAlchemy Core（Q-200）。
- 部署环境不设 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY`（ADR 0006；从架构设计移入，Q-197），由本地检查“外发地址”核对。

这些工具从设计格式生成代码，属于工程选择，不是从模型生成代码（ADR 0003 第 2 节）。
