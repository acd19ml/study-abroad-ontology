# 实现设计

- 状态：接口、数据表和工程约定已定稿（Q-207、Q-208）；模块设计的审阅状态见第 6 节。
- 上层：[总架构](architecture.md)、[后端架构](architecture/backend.md)、[agent 架构](architecture/agent.md)、[前端架构](architecture/frontend.md)。
- 对应的模型：`model/contexts/apply/` 的 BA-L1。运行使用的模型版本由[投影](modules/projection.md)记录，写入每次运行的记录。
- 范围：[PRD](../requirements/product-requirements-v0.1.md) 发布 1 的 F1～F9。
- 成员编号的唯一来源是 [ADR 0002](../adr/0002-stable-member-keys-and-evolution.md)。

发布 1 中 AI 的能力：

| 能力 | 范围 | 设计 |
|---|---|---|
| 解释 | 名词、规则、流程、能力边界 | [语义服务](modules/semantic.md)、[工具与查询](modules/agent-tools.md) |
| 查询 | 提问人数据范围内的学生、申请、稿件，以及共用的项目资料 | 同上 |
| 判断 | 真实对象能否执行、缺什么；假设的情况 | 同上，由[规则](modules/rules.md)求值 |
| 提取 | 背景事实，顾问确认后写入；岭南、教大的项目要求，写入后待核对 | [student_profile](modules/student_profile.md)、[program_knowledge](modules/program_knowledge.md) |
| 执行业务操作 | 不提供 | — |

## 1. 数据表（定稿，Q-200～Q-207）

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
| 引用类型的属性、用户类型的属性 | 外键列 `<成员编号>_id`（用户指向 `app_user`） |
| 文件类型的属性 | 外键列 `<成员编号>_id`，指向 `stored_file` |
| 列表类型的属性 | 简单文本列表用 `text[]`；带结构的记录（如更正记录、递交记录改正）用 `jsonb`，结构在模块详细设计中定 |
| 没有留存的业务事实 | 不建表，查询时由求值器现算 |

### 1.1 数据表明细与 ER 图

发布 1 业务表的列、类型、可空、约束、索引和物理 ER 图在 [数据表明细](generated/data-tables.md)，由 `python3 model/tables.py` 从 BA-L1 生成，不手改（Q-203、Q-204）；`python3 model/tables.py --check` 核对是否与模型一致，列入本地检查清单。表设计决定（建哪些表、外键、唯一约束、子表、复合外键）写在脚本中，每处注明出处。

### 1.2 表设计原则核对（Q-204）

| 原则 | 做法 |
|---|---|
| 键 | 代理主键 UUID；模型身份建唯一约束；关联表用两侧外键作联合主键 |
| 第一范式 | 被引用的列表拆子表：`program_stream`（分支选项）、`requirement_material`（材料要求）；带结构的历史记录拆子表：`background_fact_correction`、`application_submit_correction`；官网页面列表保留 `text[]` 记录同步结果（第 1.7 节） |
| 第三范式 | 可推算的业务事实不存；保留的冗余写明理由：计数是检查当时的快照（计数算法可能变）；冲突记录的两个值是发现时的快照；`application.program_requirement_id` 由复合外键保证与项目、申请季、所选分支一致 |
| 完整性 | 可空按模型推出；枚举和状态带 CHECK；目标批次、所选分支、要求的分支用复合外键约束在同一条项目要求内；复合外键做不到的（清单项的最终版本、材料）由入口检查 |
| 删除 | 组合关系级联删除；引用关系禁止删除被引用方；不做软删除 |
| 索引 | 外键列都建索引（PostgreSQL 不自动建）；申请状态、待核对的项目要求另建索引 |
| 命名 | 小写下划线、单数表名；避开保留字（`app_user`） |
| 留痕 | 乐观锁 `row_version`、`model_version`；业务活动的执行记在运行记录；手动修正每次留一条 |

### 1.3 模型之外的表

这些表不对应 BA-L1 元素，用途如下（Q-200）。没有业务元素对应的接口、表和列都登记在 `config/technical.yaml` 并写明原因，由合入检查核对。

| 表 | 用途 | 主要列 |
|---|---|---|
| `app_user` | 登录账号（顾问、运营，架构设计 9.2） | 登录名、密码哈希、角色（可以有多个） |
| `user_session` | 会话 | 用户、令牌哈希、过期时间 |
| `stored_file` | 上传文件；原始文件存数据盘，表中只记元数据 | 路径、文件名、类型、大小、哈希、上传人、解析状态、解析成功的步骤、解析出的文字 |
| `task` | 任务表（ADR 0005、架构设计 9.4） | 类型、参数（`jsonb`）、状态、租约到期时间、尝试次数、错误、幂等键、关联对象、发起人与所用权限（用户发起的） |
| `control_draft` | 控制层的草稿（执行前确认），如提取背景事实的结果 | 业务活动 ID、对象、草稿内容（`jsonb`）、状态（待确认、已确认、已放弃）、确认人与时间、运行 ID |
| `run` | 运行记录（架构设计 9.5）：问 AI、后台 AI 活动、文件解析、业务活动入口的每次执行 | 见第 1 节运行记录字段；业务活动的执行（含撤销记录）也记在这里 |
| `run_feedback` | “答错了” | 运行 ID、反馈人、说明 |
| `llm_call` | 大模型调用的用量与费用，属运行记录（`llm` 第 4 节）；另起连接写入，调用方回滚也保留 | 运行 ID、任务类别、模型、输入输出 token、耗时、费用、重试次数、结果 |
| `conversation`、`conversation_message` | 问 AI 的会话与消息 | 会话存所属用户与最近选定的焦点（可空）。消息保留发送时焦点、回答快照、引用关系和运行 ID（Q-221） |
| `account_change` | 账号的变更记录，只追加（[auth](modules/auth.md) 第 7 节） | 账号、操作（变更角色、停用、恢复、重置密码）、变更前后的角色、操作人、时间 |
| `run_access` | 查看运行原文和顾问身份的访问记录（NFR-13） | 运行 ID、查看人、理由、时间 |
| `site_snapshot` | 抓取到的官网页面及抓取结果（Q-251） | 见 [program_knowledge](modules/program_knowledge.md) |
| `idempotency_key` | 命令接口的幂等键 | 键、接口、回执、过期时间 |

### 1.4 业务事实

只有模型标为留存的事实建表：发布 1 只有“是否超长”（`fact_ps_over_limit`），检查时写入，供追溯当时的结论。其余（还没递交、材料已全部定稿、待递交、全部确认、是当前版本、PS 长度要求可用、要求存在冲突、目标批次窗口）查询时由求值器现算，不存。

### 1.5 数据访问与迁移

- 不用 ORM：表由模型推出，写入只经业务活动入口，用不到对象映射（Q-200）；直接用 psycopg 写 SQL（Q-259）。
- 迁移按 `model/migrations/` 的迁移声明手写（第 3 节、ADR 0002），不用比对数据库自动生成迁移的工具。首次生成数据库结构时成员编号生效，此后改编号要写迁移声明。
- 通用列的类型（工单 01，Q-230）：`created_at`、`updated_at` 为 `timestamptz` 非空；`updated_by` 为 `uuid` 可空，记执行者，系统执行时为空，不建外键（执行者也可能是 agent）；`row_version` 为 `integer` 非空，从 1 起；`model_version` 为 `text` 非空。事实表自带的 `model_version` 即此列。
- 初始迁移 `migrations/0001_initial.sql` 由本节和 `data-tables.md` 转写；`tests/db/test_migrations.py` 在空库上执行迁移，与 `model/tables.py` 推出的明细逐项比对表、列、类型、可空、外键（含复合外键）和唯一约束。

### 1.6 偏离 BA-L1 底稿之处

无。初版曾有两处，已消除（Q-202）：

- 学校来源策略用文本成员“学校”关联学校：是 BA-L1 的缺口，已改为组合关系 `rel.apply.school_has_source_policy`。
- 申请的唯一约束只用“学生 + 项目要求”，约束不住“同一项目同一申请季一条申请”：是表设计问题，已改为按模型身份 `(student_id, program_id, season)` 建唯一约束，用复合外键指向项目要求；“一个项目只选一个分支”（`rule.apply.one_stream`）由数据库直接保证。

### 1.7 官网页面配置与入库结果（Q-214）

- 来源配置随代码部署，发布 1 无需维护表和配置接口。配置文件与解析规则的分工见[项目知识库模块](modules/program_knowledge.md)第 2 节。
- `school_source_policy.common_pages`、`program.program_page` 记录同步取得的学校公共页面和项目页面。下次允许访问哪些页面仍由配置和解析规则决定，数据库中的链接不能扩大访问范围。页面清单不能替代逐项出处。
- 每项的来源和核实日期放在 `requirement_item_source`（BA-L1 组合对象“要求项出处”，Q-223），按项目要求和要求项唯一。两项分别核实，不得用整条记录的日期覆盖未核实项的旧日期。来源还未知时不建该项出处行，首次 AI 抽取有出处但尚未核实的日期为空（Q-215）。
- `pending_requirement_item` 是项目要求的组合成员，每项最多一行。保存本次无法核实的原因、页面（可空）、发现时间。旧值仍在原成员上，旧出处留在出处表。解除只移除该项的待核对行，结果可从运行记录复盘。两表使用相同的要求项标识，见[项目知识库模块](modules/program_knowledge.md)第 2.6 节。

## 2. 接口（定稿，Q-198、Q-199、Q-207）

接口以 BA-L1 的业务活动和对象为底稿，结合原型的页面任务，按逻辑关联组织；模块划分后定稿（Q-207）。路由按模块分组：2.3 `program_knowledge`、2.4 `student_profile`、2.5 `application`、2.6 `ps`、2.7 `files`、2.8 `web`、2.9 `ask_ai`、2.10 `observe`、2.2 `auth`、2.11 `projection`。只覆盖发布 1，不为发布 2 预留。编码时用 FastAPI 从代码生成 OpenAPI 并入库，本地检查比对与本节一致。

### 2.1 通用约定

- 接口路径统一带前缀 `/api`，本节列出的路径都相对于它（工单 05）。
- 每个业务活动一个命令接口，按活动命名、挂在所属资源下（`POST /applications/{id}/record-submitted`），不做通用的活动接口；请求是活动的输入和参数（字段名用成员编号），请求头带幂等键。
- 成功：返回回执——状态转换、写入的成员编号、产生的事件、模型版本。
- 失败：

  | 情形 | 状态码 | 返回 |
  |---|---|---|
  | 前置条件不满足 | 409 | 活动 ID、未满足的条件，说明文字从模型取 |
  | 违反约束规则 | 422 | 规则 ID（如 `rule.apply.checklist_before_submit`），说明文字从模型取 |
  | 没有权限 | 403 | 缺少的权限编号 |
  | 看得到，但由其他人负责 | 403 | 说明只能查看（Q-300） |
  | 未登录 | 401 | — |
  | 目标实例不存在 | 404 | 与越权访问同样的返回（入口统一判断，工单 06） |
  | 请求字段格式不对 | 422 | `kind: input` 或框架的校验错误 |

- 查询不按页面层层嵌套，用关联查询（`/applications?student=`）；可按关系展开；事实随对象返回。
- 每个接口对应一个权限，编号和授权见 [auth](modules/auth.md) 第 3 节。
- 耗时操作（上传解析、提取、重新同步）返回任务 ID，完成后经变化通知刷新页面（[ADR 0008](../adr/0008-redis.md)），`GET /tasks/{id}` 供查询状态（Q-194、Q-287）。
- 基于模型的测试依赖的约定（工单 04，`server/mbt`）：命令的 `operationId` 为活动 ID 的名称部分；拦截的返回体带 `kind`、`activity_id`、`failed`（前置条件时）、`rule_id`（约束时）；成功回执带 `flags`（提示、交人工的规则）；请求体中对应活动参数的字段，以 OpenAPI 的 `title` 写参数名称（如 `Body(title=…)`），执行器据此填入参数；参数的取值范围写成内联的 enum（带 `title`），执行器从中取值；路径参数的 `title` 写所指实例的对象名称（如指向“项目要求”），执行器据此准备目标（工单 06）。应用由 `server/main.py` 提供 `create_app(db_url)`（`app.state.projection`、`app.state.registry`）和测试登录 `login(client, role)`（工单 05）。
- 模型中逻辑工具对应的 8 个查询接口声明返回结构（`server/shapes.py`、各模块的 `returns.py`）：字段的名称、类型和取值从投影取，只用于说明，不过滤返回；测试核对实际返回与说明一致。
- 接口不按页面定制；接口版本随模型版本整体发布，不另设 v2。

### 2.2 登录

`POST /session` 登录；`DELETE /session` 退出；`GET /me` 当前用户、角色与权限（架构设计 9.2）。

### 2.3 F1 项目要求

| 接口 | BA-L1 |
|---|---|
| `GET /programs?country=&school=&college=&name=&closed=`（页面搜索与问 AI 共用）；`GET /programs/{id}`（各申请季、分支的要求，手动修正、冲突、差异、逐项出处与待核对项） | `obj.apply.program`、`obj.apply.program_requirement` 等 |
| `GET /programs/sync`（最近一次同步的进度和没取到的项目） | — |
| `POST /programs/resync`（按每月同步范围发起，返回任务 ID，不传新项目或任意网址，Q-214） | `act.apply.request_resync` |
| `POST /requirements/{id}/verify` | `act.apply.verify_ai_requirement` |
| `POST /requirements/{id}/pending-items/verify`（请求体给要求项，确认原值或更正，附官网依据，Q-215；为何不按待核对行 ID 放路径见[项目知识库模块设计](modules/program_knowledge.md)第 1 节） | `act.apply.verify_requirement_item` |
| `POST /requirements/{id}/manual-corrections` | `act.apply.record_manual_correction` |
| `POST /conflicts/{id}/confirm`（网申系统中核实的值） | `act.apply.confirm_conflict` |
| 不提供接口：后台任务执行 | `act.apply.query_requirement`、`act.apply.sync_official_site`、`act.apply.ai_extract_requirement` |

### 2.4 F2 学生与背景事实

| 接口 | BA-L1 |
|---|---|
| `GET /students`；`GET /students/{id}`（背景事实、申请列表） | `obj.apply.student`、`obj.apply.background_fact` |
| `POST /students` | `act.apply.create_student`（Q-199） |
| `POST /students/{id}/fact-extractions`（粘贴文本或文件 ID），返回任务 ID | `act.apply.extract_background_facts`（出草稿） |
| `GET /fact-extractions/{id}`（草稿）；`POST /fact-extractions/{id}/discard`（丢弃条目或整份） | 控制层草稿 |
| `POST /students/{id}/background-facts`（确认草稿中新增的条目，带草稿编号和条目序号） | `act.apply.record_background_fact`（Q-238） |
| `POST /background-facts/{id}/corrections`（确认草稿中补充、更正或限定的条目） | `act.apply.correct_background_fact` |

### 2.5 F6 申请、申请材料清单与递交

| 接口 | BA-L1 |
|---|---|
| `GET /applications?student=&status=`；`GET /applications/{id}` | `obj.apply.application`、`obj.apply.material_checklist`、`obj.apply.checklist_item` |
| `POST /programs/{id}/applications`（学生、申请季、分支、目标批次；挂在项目下，执行器才能按路径参数准备目标） | `act.apply.record_intention` |
| `POST /applications/{id}/change-target-round` | `act.apply.change_target_round` |
| `POST /applications/{id}/acknowledge-requirement-changes` | `act.apply.acknowledge_requirement_changes` |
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
| `GET /applications/{id}/ps`（稿件、版本时间线、状态和下一步）；`GET /ps-versions/{id}`（正文、计数、检查结果、原始文件）；`GET /ps-versions/{id}/diff?against=`；`POST /applications/{id}/ps/previews`（上传前预览：识别的语言、切分的回答、计数、是否超长预判，不写库，Q-210） | `obj.apply.ps_document`、`obj.apply.ps_version` |
| `POST /applications/{id}/ps/student-edits`；`POST /applications/{id}/ps/manual-drafts`：请求是文件 ID 和顾问核对后的正文、语言、各回答（按要点作答时）；文件先经 `POST /files` 解析（第 2.7 节），解析结果由顾问核对后再提交本命令（Q-147、Q-207） | `act.apply.upload_student_edit`、`act.apply.upload_manual_draft` |
| `POST /ps-versions/{id}/record-student-review`、`POST /ps-versions/{id}/undo-student-review`、`POST /ps-versions/{id}/record-final-confirmation`、`POST /ps-versions/{id}/undo-final-confirmation` | `act.apply.record_student_review`、`act.apply.undo_student_review`、`act.apply.record_final_confirmation`、`act.apply.undo_final_confirmation` |
| 不提供接口：系统执行 | `act.apply.check_ps`、`act.apply.recheck_ps` |

### 2.7 文件与任务

- `POST /files` 上传，返回文件 ID 和解析任务 ID；原始文件照常保存。
- `GET /files/{id}`：解析结果——正文、解析成功的步骤、是否经大模型读取（Q-207）。按写作要点切分回答属于业务内容，由 `ps` 的预览接口做（Q-210）。
- `GET /files/{id}/content`：下载原始文件，出处可以点开核对。
- `GET /tasks/{id}` 任务状态。
- `GET /changes` 变化通知（SSE），见 [notify](modules/notify.md)。
- `POST /tasks/{id}/pasted-text` 兜底链最后一步，顾问粘贴正文。
- `POST /tasks/{id}/retry` 重试“失败待处理”的任务。

### 2.8 工作台

`GET /workbench-items`：汇总项目要求有变化、冲突待确认、AI 抽取待核对、逐项待核对（Q-215）、解析失败待处理、待递交等事项。偏离“查询不按页面定制”，理由：这些事项分散在多个对象上，工作台需要一次取齐（Q-199）。

`GET /active-applications`：工作台“进行中的申请”。还没递交的申请，按目标批次的截止日期排序，没有截止日期的在后；每条带当前稿件、下一步（代号，说法由页面写，只是建议）、目标批次窗口、剩余天数，目标批次已截止时带还没截止的最早一批（工单 14）。

### 2.9 F8 问 AI

- `POST /conversations` 新建会话；`GET /conversations` 只返回自己的会话（Q-136）。
- `POST /conversations/{id}/messages`（问题、对话焦点）：SSE 返回推理、回答两类内容，结束事件带运行 ID（Q-198）。事件为推理步骤、系统结果卡片、比较表、选择组件、按段解析过引用的 AI 文字、进度和结束（[回答协议](modules/ask-ai-answer.md)第 4 节，Q-226）。

**第 4 批（Q-222，按 Q-226 修订，已审阅）**

- 另有 `GET /conversations/{id}/messages` 取历史、`PUT /conversations/{id}/focus` 保存焦点、`POST /conversations/{id}/messages/{message_id}/stop` 停止、`DELETE /conversations/{id}` 隐藏会话。`GET /instances/{object}/{id}/home` 找到对话中的对象在哪个页面看（自己没有页面的，沿到一关联找最近的一个；工单 18）。断线续传、继续和重新回答见[问 AI 的执行](modules/ask-ai-run.md)。
- `conversation` 存所属用户与当前焦点；`conversation_message` 存问题、发送时焦点、模型版本、回答各部分的最终内容、状态、运行 ID；工具返回与引用解析结果记在 `run`。不涉及业务表。
- 按 NFR-13 建议补 `POST /runs/{id}/reveal-advisor`，仅供运营在联系核实时查看顾问身份，由 [observe](modules/observe.md) 追加访问记录后才返回身份。

### 2.10 F9 观测与反馈

- `POST /runs/{id}/feedback`：顾问标“答错了”。
- `GET /runs?type=&view=&from=`、`GET /runs/{id}`：运营查看轨迹、评价、费用。
- 第 4 批（Q-222，已审阅）：按 NFR-13 补 `POST /runs/{id}/reveal-advisor`，仅供运营在核实时查看含学生姓名的原文和顾问身份。由 [observe](modules/observe.md) 在该运行下追加访问记录，记录成功才返回。

### 2.11 投影

`GET /projection/labels`：页面取用的名称和口径，页面代码不写业务名称。

## 3. 迁移

迁移语句按 `model/migrations/` 的迁移声明编写（ADR 0002），不使用比对数据库自动生成迁移的工具。

## 4. 工程工具

- 接口定义写成 OpenAPI，前端类型由它生成（ADR 0004）。
- 后端只用 Python，规则表达式复用 `model/expr.py`，只有一套实现（ADR 0004）；原先的 Go 工具（oapi-codegen、sqlc、Go 规则实现与两边一致检查）随之作废（Q-197）。
- 接口用 FastAPI（Q-198）；数据访问用 psycopg 直接写 SQL（Q-259）。
- 部署环境不设 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY`（ADR 0006；从架构设计移入，Q-197），由本地检查“外发地址”核对。

这些工具从设计格式生成代码，属于工程选择，不是从模型生成代码（ADR 0003 第 2 节）。

## 5. 工程约定（Q-208）

本节的命名约定使模型元素与接口、表、处理函数的对应关系（实现边）大部分能从代码直接推出。具体设计可以偏离，偏离写理由。

### 5.1 目录

```
server/
  <业务模块>/            A 类：按设计编写，含业务内容
    __init__.py          业务活动的处理函数与注册；篇幅大的另起文件（如 extract.py、sync.py）
    api.py               FastAPI 路由（第 2 节对应分组）
    queries.py           查询函数和登记（modules/query.md）；读取其他模块的表只写在这里
    extensions/          C 类：扩展点实现（如按学校的解析规则 site_parsers/）；小的直接放模块内
  <平台模块>/            B 类：读模型运行，不含业务内容
  main.py                组装：加载投影、注册各模块的处理函数和路由
  worker.py              后台进程
tests/
  modules/             业务模块：扩展点、对接、业务链路，文件名 test_<模块或功能>.py
  platform/            平台机制，使用不含业务内容的假投影
  db/                  迁移与数据表明细
config/                  学校配置、登记的外发地址、无法测试元素的交代
migrations/              按 model/migrations/ 的迁移声明手写的迁移
```

业务模块：`program_knowledge`、`student_profile`、`application`、`ps`；平台模块见架构设计 6.1。

### 5.2 BA-L1 元素到技术产物的默认对应

| BA-L1 元素 | 技术产物 | 命名（用于推出实现边） |
|---|---|---|
| 业务活动 | 命令接口 + 处理函数 + 权限 | 路由 `operationId` = 活动 ID 的名称部分（`record_submitted`）；处理函数用 `@handles("act.apply.record_submitted")` 注册；权限 `<资源>:<名称部分>` |
| 业务对象 | 表 + 查询接口 | 表名 = 对象 ID 的名称部分 |
| 记录属性 | 列 | 列名 = 成员编号 |
| 状态 | `status` 列 + 转换检查 | 状态编号；转换见[状态机](generated/states.md)，由业务活动入口按投影检查 |
| 业务事实 | 现算或事实表 | 留存的建 `fact_<名称部分>`，其余由规则模块现算 |
| 前置条件、约束规则 | 规则库（运行时读取） | 拦截时返回规则 ID 或活动 ID |
| 策略 | 任务 | 由业务活动入口按投影登记，任务类型 = 目标活动 ID |
| 事件 | `event` 表 | 事件 ID 的名称部分 |
| 扩展点 | `extensions/<名称部分>.py`，用 `Registry.provides(扩展点 ID, 实现方式)` 登记 | 签名按 BA-L1 的 `input`、`output` |
| 页面字段 | 名称和口径取自 `/projection/labels` | 页面代码只写成员编号 |

各类元素怎样被 AI 使用，怎样测试：

| BA-L1 元素 | 工具 | 测试 |
|---|---|---|
| 所有元素 | 查定义的三个工具 | 索引与投影一致 |
| 业务对象、记录属性、对象关系 | 预定义查询、条件查询 | 表结构与数据表明细一致；级联删除和引用完整 |
| 状态与转换 | 查询返回状态名称 | 基于模型的测试逐个执行转换 |
| 业务活动 | 发布 1 只判断能否执行，不提供执行工具 | 基于模型的测试检查授权、前置条件、写入和事件 |
| 业务事实、规则 | 查询返回取值和不满足的条件；假设判断 | 表达式用关键例子；取数和拦截由基于模型的测试检查 |
| 事件、策略 | 不提供工具 | 基于模型的测试检查事件写入和任务登记 |
| 扩展点 | 不直接提供给问 AI | 手写测试（5.4） |
| 权限与数据范围（不属于 BA-L1） | 工具使用提问人的登录身份 | 以另一位顾问和运营账号执行全部接口和工具 |

无法自动测试的元素写入 `config/untestable.yaml`，注明原因和替代的检查方式。

### 5.3 三种来源的分辨（ADR 0003）

- A 类在 `server/<业务模块>/`（`extensions/` 除外），可以出现元素 ID 和成员编号。
- B 类在 `server/<平台模块>/`，不得出现元素 ID、成员编号、成员名称、业务术语（“B 类无业务”检查按目录判断）。
- C 类在 `server/<业务模块>/extensions/`。
- 生成的文件（`docs/design/generated/data-tables.md`、`docs/design/generated/states.md`、投影）不手改；不从模型生成代码（ADR 0003 第 2 节），`schema.py` 手写，由测试与数据表明细核对。

### 5.4 手写测试范围

- 扩展点：BA-L1 中声明的 7 个（Q-211），每个按登记的实现方式测：计算用固定样例，外部适配用录下的页面或文件，大模型调用用评测样例。
- 平台的文件解析兜底链（`files`）。
- 对接：大模型出口、OCR、学校官网抓取（用录下的样本，不连外网）。
- 平台机制：业务活动入口的步骤、规则求值取数、任务租约与重试、控制层草稿（用不含业务内容的假投影）。
- 页面：主要用例路径的端到端测试。问 AI 另测引用解析（含编造的路径标“无依据”）、判定卡片先于文字、多对象时生成比较表并复用卡片、结果未齐时的进度和统计限制、生成中选择对象、停止时未收齐的段不显示、刷新取回保存的回答、会话间切换、上传新版后回看与追问（Q-226、Q-213、Q-221）。
- 业务规则、状态转换不另写手写测试：由基于模型的测试从 BA-L1 和实现边展开。

## 6. 模块详细设计

每个模块一个文件，按依赖顺序写，写完一批审一批（Q-208）。

| 批次 | 模块 | 状态 |
|---|---|---|
| 1 | [`activity` 业务活动入口](modules/activity.md)、[`rules` 规则与事实](modules/rules.md)、[`projection` 投影](modules/projection.md) | 已审阅 |
| 2 | [`ps` PS 稿件](modules/ps.md)、[`application` 申请与递交](modules/application.md) | 已审阅 |
| 3 | [`program_knowledge`](modules/program_knowledge.md)、[`student_profile`](modules/student_profile.md)、[`control`](modules/control.md)、[`tasks`](modules/tasks.md)、[`files`](modules/files.md)、[`llm`](modules/llm.md) | 已审阅 |
| 4 | [`ask_ai`](modules/ask_ai.md)、[`semantic`](modules/semantic.md)、[`observe`](modules/observe.md)、[`auth`](modules/auth.md)、[`web`](modules/web.md) | 已审阅，共用[回答协议](modules/ask-ai-answer.md)；[工具与查询](modules/agent-tools.md) |
| 编码阶段增补 | [`query` 查询入口](modules/query.md)、[`notify` 变化通知](modules/notify.md) | 随工单 24、29 编写 |

## 7. 文档怎样跟上代码（Q-264）

- 改动接口、表或模块职责的提交，同时改对应的文档；接口清单由门禁核对，数据表明细和状态机由脚本生成。
- 能从代码直接读出的事实（文件名、函数、字段）不在文档中逐项抄写；确需写的，写在模块文档的“实现说明”中。

## 8. 待确认

| 问题 | 谁定 | 什么时候定 |
|---|---|---|
| 问 AI 发给大模型的内容中是否替换学生姓名 | 用户 | 接入真实学生信息之前 |

各任务使用的大模型、运行记录的保存期限见[总架构](architecture.md)第 14 节。
