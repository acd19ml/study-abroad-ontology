# 接口

- 上级：[实现设计](README.md)。章节编号在 [数据表](data-tables.md)（第 1 节）、[接口](api.md)（第 2 节）、[工程约定](conventions.md)（第 3～5 节）之间连续。

## 2. 接口（定稿，Q-198、Q-199、Q-207）

接口以 BA-L1 的业务活动和对象为底稿，结合原型的页面任务，按逻辑关联组织；模块划分后定稿（Q-207）。路由按模块分组：2.3 `program_knowledge`、2.4 `student_profile`、2.5 `application`、2.6 `ps`、2.7 `files`、2.8 `web`、2.9 `ask_ai`、2.10 `observe`、2.2 `auth`、2.11 `projection`。只覆盖发布 1，不为发布 2 预留。编码时用 FastAPI 从代码生成 OpenAPI 并入库，本地检查比对与本节一致。

### 2.1 通用约定

- 接口路径统一带前缀 `/api`，本节列出的路径都相对于它。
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
  | 目标实例不存在 | 404 | 与越权访问同样的返回（入口统一判断） |
  | 请求字段格式不对 | 422 | `kind: input` 或框架的校验错误 |

- 查询不按页面层层嵌套，用关联查询（`/applications?student=`）；可按关系展开；事实随对象返回。
- 每个接口对应一个权限，编号和授权见 [auth](modules/platform/auth.md) 第 3 节。
- 耗时操作（上传解析、提取、重新同步）返回任务 ID，完成后经变化通知刷新页面（[ADR 0008](../../adr/0008-redis.md)），`GET /tasks/{id}` 供查询状态（Q-194、Q-287）。
- 基于模型的测试依赖的约定（`server/mbt`）：命令的 `operationId` 为活动 ID 的名称部分；拦截的返回体带 `kind`、`activity_id`、`failed`（前置条件时）、`rule_id`（约束时）；成功回执带 `flags`（提示、交人工的规则）；请求体中对应活动参数的字段，以 OpenAPI 的 `title` 写参数名称（如 `Body(title=…)`），执行器据此填入参数；参数的取值范围写成内联的 enum（带 `title`），执行器从中取值；路径参数的 `title` 写所指实例的对象名称（如指向“项目要求”），执行器据此准备目标。应用由 `server/main.py` 提供 `create_app(db_url)`（`app.state.projection`、`app.state.registry`）和测试登录 `login(client, role)`。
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
| `POST /requirements/{id}/pending-items/verify`（请求体给要求项，确认原值或更正，附官网依据，Q-215；为何不按待核对行 ID 放路径见[项目知识库模块设计](modules/business/program_knowledge.md)第 1 节） | `act.apply.verify_requirement_item` |
| `POST /requirements/{id}/manual-corrections` | `act.apply.record_manual_correction` |
| `POST /conflicts/{id}/confirm`（网申系统中核实的值） | `act.apply.confirm_conflict` |
| 不提供接口：后台任务执行 | `act.apply.query_requirement`、`act.apply.sync_official_site`、`act.apply.ai_extract_requirement` |

### 2.4 F2 学生与背景事实

| 接口 | BA-L1 |
|---|---|
| `GET /students`；`GET /students/{id}`（背景事实、申请列表） | `obj.apply.student`、`obj.apply.background_fact` |
| `POST /students` | `act.apply.create_student`（Q-199） |
| `POST /students/{id}/corrections`（学生身份、英文姓、英文名，三项一起提交） | `act.apply.correct_student`（Q-307） |
| `GET /students/{id}/applicant-type-impact?applicant_type=`（改身份前列出受影响的申请） | `obj.apply.application` |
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
- `GET /changes` 变化通知（SSE），见 [notify](modules/platform/notify.md)。
- `POST /tasks/{id}/pasted-text` 兜底链最后一步，顾问粘贴正文。
- `POST /tasks/{id}/retry` 重试“失败待处理”的任务。

### 2.8 工作台

`GET /workbench-items`：汇总项目要求有变化、冲突待确认、AI 抽取待核对、逐项待核对（Q-215）、解析失败待处理、待递交等事项。偏离“查询不按页面定制”，理由：这些事项分散在多个对象上，工作台需要一次取齐（Q-199）。

`GET /active-applications`：工作台“进行中的申请”。还没递交的申请，按目标批次的截止日期排序，没有截止日期的在后；每条带当前稿件、下一步（代号，说法由页面写，只是建议）、目标批次窗口、剩余天数，目标批次已截止时带还没截止的最早一批。

### 2.9 F8 问 AI

- `POST /conversations` 新建会话；`GET /conversations` 只返回自己的会话（Q-136）。
- `POST /conversations/{id}/messages`（问题、对话焦点、改过的筛选）：SSE 返回推理、回答两类内容，结束事件带运行 ID（Q-198）。事件为推理步骤、系统结果卡片、比较表、选择组件、按段解析过引用的 AI 文字、进度和结束（[回答协议](modules/ask_ai/ask-ai-answer.md)第 4 节，Q-226）。

**第 4 批（Q-222，按 Q-226 修订，已审阅）**

- 另有 `GET /conversations/{id}/messages` 取历史、`PUT /conversations/{id}/focus` 保存焦点、`POST /conversations/{id}/messages/{message_id}/stop` 停止、`DELETE /conversations/{id}` 隐藏会话。`GET /instances/{object}/{id}/home` 找到对话中的对象在哪个页面看（自己没有页面的，沿到一关联找最近的一个）。

失败与断线（[问 AI 的执行](modules/ask_ai/ask-ai-run.md)第 3、4 节）：

- `POST /conversations/{id}/messages/{message_id}/resume` 从失败的步骤继续，`POST /conversations/{id}/messages/{message_id}/rerun` 重新回答。都返回 SSE，须带幂等键；只对会话最后一问且它失败时有效，否则 409。
- `GET /conversations/{id}/messages/{message_id}/events?after=` 断线后从该编号之后接着接收；已经结束的只返回结束事件，页面重新读取会话；暂存的事件取不到时 503。
- SSE 的每个事件带 `id`，在一次执行中从 1 起连续。除回答协议中的事件外，还有正在排队 `queued`、将要重试 `retry`、清除未完成的内容 `reset`、继续 `resume`、改为重新回答 `restart`。

`GET /conversations/{id}/compactions/{compaction_id}` 查看较早问答压缩后的内容。`GET /conversations/{id}/messages` 同时返回会话的用量、上下文已用占比和压缩过的位置（[上下文压缩](modules/ask_ai/ask-ai-compaction.md)第 7 节）。

会话的存储：

- `conversation` 存所属用户与当前焦点；`conversation_message` 存问题、发送时焦点、模型版本、回答各部分的最终内容、状态、运行 ID；工具返回与引用解析结果记在 `run`。不涉及业务表。
- 按 NFR-13 建议补 `POST /runs/{id}/reveal-advisor`，仅供运营在联系核实时查看顾问身份，由 [observe](modules/platform/observe.md) 追加访问记录后才返回身份。

### 2.10 F9 观测与反馈

规则见 [observe](modules/platform/observe.md)。除前两项外只给模型负责人。运行不存在和看不到的结果相同，都是 404；状态不允许的返回 409 和原因。

| 接口 | 用途 |
|---|---|
| `POST /runs/{id}/feedback` | 提问人标“答错了”，说明可不填。重复提交只更新说明 |
| `GET /my-feedback` | 自己标过的回答：状态和结论 |
| `GET /runs?view=&type=&since=&until=` | 运行列表和合计。`view=spot&batch=` 取抽查的一批，同一时段每次相同 |
| `GET /runs/{id}` | 一次运行的步骤、请求、费用、评价和归因 |
| `GET /runs/{id}/thread` | 所在的整段对话，只读，每问带各次运行 |
| `POST /runs/{id}/reveal-advisor` | 核实时查看含姓名的原文和提问人，必须写原因；访问记录写成功才返回 |
| `POST /runs/{id}/evaluation` | 抽查的判断；答错必须写错在哪里 |
| `PUT /runs/{id}/attribution` | 确认归因，或归入同类 |
| `PUT /runs/{id}/exam` | 确认考题；先确认归因 |
| `POST /runs/{id}/recheck` | 用原问题再问一次，返回新的运行 ID；由 `ask_ai` 提供 |
| `POST /runs/{id}/fix` | 标为已改正，或撤销 |
| `GET /questions?since=&until=` | 提问统计：各类型的合计、答不了的、可能没有解决的 |
| `GET /attributions` | 归因列表和各状态的数量 |
| `GET /notices` | 需要处理的通知：费用、余额、密钥、内容过长 |

### 2.11 投影

`GET /projection/labels`：页面取用的名称和口径，页面代码不写业务名称。

