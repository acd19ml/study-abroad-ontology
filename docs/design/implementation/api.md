# 接口

- 上级：[实现设计](README.md)。章节编号在 [数据表](data-tables.md)（第 1 节）、[接口](api.md)（第 2 节）、[工程约定](conventions.md)（第 3～5 节）之间连续。

## 2. 接口

有哪些接口、谁能用、输入什么、对应哪个业务活动，见由代码生成的[各模块的清单](generated/inventory.md)。本节写从清单看不出的内容：通用约定，以及各接口承诺的行为和理由。

接口以业务活动和对象为底稿，结合页面任务组织，按模块分组。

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

`GET /health` 不用登录，只说明能否访问数据库。`POST /session` 登录；`DELETE /session` 退出；`GET /me` 当前用户、角色与权限（[总架构](../architecture/overview.md) 9.2）。

### 2.3 项目知识库

- `GET /programs`：页面搜索与问 AI 共用同一组筛选条件。
- `GET /programs/{id}`：带各申请季、各分支的要求，手动修正、冲突、差异、逐项出处和待核对项。
- `GET /pending-causes`：给运营看的官网问题，同一学校、同一原因合为一行；顾问要处理的不在其中（Q-329）。
- `POST /programs/resync`：按每月同步的范围发起，返回任务 ID；不接受新项目或任意网址（Q-214）。
- `POST /requirements/{id}/pending-items/verify`：确认原值或更正一项，附官网依据（Q-215）。路径不用待核对记录的 ID，理由见[模块设计](modules/business/program_knowledge.md)第 1 节。

### 2.4 学生与背景事实

- `POST /students/{id}/corrections`：学生身份、英文姓、英文名一起提交（Q-307）。改身份前用 `GET /students/{id}/applicant-type-impact` 列出受影响的申请。
- `GET /students`：缺省只列服务中的；`status=archived` 只列已归档的，须有查看已归档学生的权限。
- `GET /students/same-name`：建立学生时查自己名下的同名学生，包括已归档的。单独提供，因为已归档的不能出现在学生列表中。
- `POST /students/{id}/archive`、`POST /students/{id}/restore`、`POST /students/{id}/delete`：归档、恢复、删除（Q-342）。删除不用 `DELETE` 方法，与其他业务活动一样返回回执、带幂等键。
- 归档前用 `GET /students/{id}/archive-impact` 列出准备中的申请，删除前用 `GET /students/{id}/deletion-impact` 列出会删除什么。两者只供确认时显示，提交时不核对。
- 打开自己负责的、已归档的学生、申请或稿件，返回 403（`kind: closed`）和学生的名称，不返回资料；其他人负责的返回 404。
- `POST /students/{id}/fact-extractions`：输入粘贴的文本或文件 ID，返回任务 ID，结果是草稿。
- 确认草稿分两个接口，因为对应两个业务活动：新增的条目用 `POST /students/{id}/background-facts`（Q-238），补充、更正或限定已有事实的用 `POST /background-facts/{id}/corrections`。不要的用 `POST /fact-extractions/{id}/discard` 丢弃。

### 2.5 申请、申请材料清单与递交

- `POST /programs/{id}/applications`：建立申请。挂在项目下，因为申请的目标是已有的项目。
- `GET /applications`：除学生和状态外，可以只取还没递交的（`unsubmitted`）、只取自己负责的（`mine`）、按目标批次的截止日期排（`order=closing`）。工作台“进行中的申请”同时用这三项。每条带当前稿件、下一步、目标批次窗口和剩余天数；目标批次已截止的，带还没截止的最早一批。
- `POST /applications/{id}/checklist-confirmations`：输入清单项 ID 列表；全部确认即传全部。

### 2.6 PS 稿件

- 上传稿件分三步：`POST /files` 解析文件；`POST /applications/{id}/ps/previews` 预览识别的语言、切分的回答、计数和是否超长，不写库（Q-210）；顾问核对后提交 `POST /applications/{id}/ps/student-edits` 或 `POST /applications/{id}/ps/manual-drafts`，内容以顾问核对后的为准（Q-147、Q-207）。
- `GET /ps-versions/{id}/diff`：不指定 `against` 时与上一版比较。

### 2.7 文件与任务

- `POST /files`：返回文件 ID 和解析任务 ID；原始文件照常保存。
- `GET /files/{id}`：正文、解析成功的步骤、是否经大模型读取（Q-207）。按写作要点切分回答属于业务内容，由 `ps` 的预览接口做（Q-210）。
- `POST /tasks/{id}/pasted-text`：解析的最后一步，由顾问粘贴正文，同一任务继续。
- `GET /changes`：变化通知（SSE），见 [notify](modules/platform/notify.md)。

### 2.8 工作台

`GET /workbench-items`：汇总项目要求有变化、冲突待确认、AI 抽取待核对、逐项待核对（Q-215）、解析失败待处理、待递交等事项。偏离“查询不按页面定制”，理由：这些事项分散在多个对象上，工作台需要一次取齐（Q-199）。

### 2.9 问 AI

- `GET /conversations` 只返回自己的会话（Q-136）。
- `POST /conversations/{id}/messages`：输入问题、对话焦点、改过的筛选，返回 SSE，事件见[回答协议](modules/ask_ai/ask-ai-answer.md)第 4 节（Q-198、Q-226）。
- `DELETE /conversations/{id}` 只隐藏会话，运行记录保留。
- `GET /instances/{object}/{id}/home`：对话中的对象在哪个页面看；自己没有页面的，沿到一关联找最近的一个。

失败与断线（[问 AI 的执行](modules/ask_ai/ask-ai-run.md)第 3、4 节）：

- `POST /conversations/{id}/messages/{message_id}/resume` 从失败的步骤继续，`POST /conversations/{id}/messages/{message_id}/rerun` 重新回答。都返回 SSE，须带幂等键；只对会话最后一问且它失败时有效，否则 409。
- `GET /conversations/{id}/messages/{message_id}/events?after=` 断线后从该编号之后接着接收；已经结束的只返回结束事件，页面重新读取会话；暂存的事件取不到时 503。
- SSE 的每个事件带 `id`，在一次执行中从 1 起连续。除回答协议中的事件外，还有正在排队 `queued`、将要重试 `retry`、清除未完成的内容 `reset`、继续 `resume`、改为重新回答 `restart`。

`GET /conversations/{id}/compactions/{compaction_id}` 查看较早问答压缩后的内容。`GET /conversations/{id}/messages` 同时返回会话的用量、上下文已用占比和压缩过的位置（[上下文压缩](modules/ask_ai/ask-ai-compaction.md)第 7 节）。

### 2.10 观测与反馈

规则见 [observe](modules/platform/observe.md)。除前两项外只给运营。运行不存在和看不到的结果相同，都是 404；状态不允许的返回 409 和原因。

- `POST /runs/{id}/feedback`：说明可不填；重复提交只更新说明。
- `GET /runs`：`view=spot&batch=` 取抽查的一批，同一时段每次相同。
- `POST /runs/{id}/reveal-advisor`：须写原因；访问记录写成功才返回含姓名的原文和提问人。
- `POST /runs/{id}/evaluation`：判断为答错时须写错在哪里。
- `PUT /runs/{id}/repeat`：前后两问相似时，写明前一问缺什么（没有数据、功能未上线），或是正常追问；可以改。回答有错的用上一个接口。
- `PUT /runs/{id}/exam`：先确认归因，才能确认考题。
- `PUT /runs/{id}/attribution`：停在“AI 查找”的，须写明应该找到的定义，或写明要找的是业务数据；模型中没有这个定义的返回 422。
- `GET /runs/{id}/lookup?want=`：没有找到这个定义的原因和改法，不保存。`GET /definitions?q=`：归因时查找定义。
- `POST /runs/{id}/recheck`：用原问题再问一次，返回新的运行 ID；由 `ask_ai` 提供。

### 2.11 投影

`GET /projection/labels`：页面取用的名称和口径，页面代码不写业务名称。

