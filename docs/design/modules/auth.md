# 模块详细设计：`auth` 登录与权限

- 状态：用户已审阅（2026-12-24，Q-298）。
- 依据：[PRD](../../requirements/product-requirements-v0.1.md) US-1805、US-1906、NFR-07、11～14，[架构设计](../architecture.md) 9.2、9.3，[后端架构](../architecture/backend.md)第 3、4 节，Q-136、Q-140、Q-196、Q-197、Q-256、Q-278、Q-290、Q-297、Q-298。
- 本文是角色、权限和数据范围的唯一定义处。语义模型怎样记录系统的权限，见[语义模型架构](../architecture/semantic-model.md) 2.5。

## 1. 模型

功能权限采用基于角色的访问控制（RBAC）：用户拥有角色，角色拥有权限，权限决定能调用哪些接口。能看到哪些数据由数据范围另行限定。

```mermaid
flowchart LR
  U[用户] -->|多对多| R[角色] -->|多对多| P[权限] -->|一对多| I[接口]
  U -->|负责| D[学生及其关联数据]
```

| 概念 | 定义 | 例子 |
|---|---|---|
| 用户 | 一个登录账号 | — |
| 角色 | 一组权限。一个用户可以有多个角色，权限为各角色之和 | 顾问 |
| 权限 | 对一类资源的一种操作，编号为 `资源:操作` | `application:record_submitted` |
| 数据范围 | 用户能访问哪些数据，不随角色增多而扩大 | 只能访问自己负责的学生 |

以下判断不属于权限，各由其他模块负责：

| 判断 | 回答的问题 | 负责 |
|---|---|---|
| 前置条件、约束规则 | 当前状态和输入是否允许执行 | [规则](rules.md) |
| 执行等级 | AI 的结果要不要人确认 | [控制层](control.md) |

## 2. 角色

| 编号 | 名称 | 用途 | 能看到的页面 |
|---|---|---|---|
| `consultant` | 顾问 | 处理自己负责的学生，维护共用的项目资料 | “工作”组 |
| `operator` | 运营 | 查看 AI 的运行记录 | “运营”组 |

- 同时有两个角色的用户，两组页面都能看到，学生仍只限自己负责的。执行业务活动时，运行记录中的角色记为顾问。
- 学生和客户不登录系统。AI 和后台任务不是角色，处理方式见第 6 节。

## 3. 权限

编号规则：查看操作为 `read`；执行业务活动的操作，与接口的 `operationId` 相同。每个业务活动单独一个权限，每类资源的查看合为一个权限。这样拆分角色时只改授权表，不改接口。

下表按页面功能分组，分组只便于阅读，不参与判断。

### 3.1 顾问的权限

**工作台**

| 权限 | 名称 | 接口 |
|---|---|---|
| `workspace:read` | 查看工作台 | `workbench_items`、`changes`、`locate_instance` |


**项目知识库**

| 权限 | 名称 | 接口 |
|---|---|---|
| `program:read` | 查看学校、项目和要求 | `program_list`、`program_detail`、`sync_progress` |
| `program:request_resync` | 重新同步官网 | `request_resync` |
| `program:verify_ai_requirement` | 核对 AI 抽取的要求 | `verify_ai_requirement` |
| `program:verify_requirement_item` | 核对单项要求 | `verify_requirement_item` |
| `program:record_manual_correction` | 录入手动修正 | `record_manual_correction` |
| `program:confirm_conflict` | 人工确认冲突 | `confirm_conflict` |

**学生**

| 权限 | 名称 | 接口 |
|---|---|---|
| `student:read` | 查看学生和背景事实 | `student_list`、`student_detail`、`fact_extraction` |
| `student:create_student` | 建立学生 | `create_student` |
| `student:record_background_fact` | 录入背景事实 | `record_background_fact` |
| `student:correct_background_fact` | 更正背景事实 | `correct_background_fact` |
| `student:extract_background_facts` | 提取背景事实 | `extract_background_facts`、`discard_fact_extraction` |

**申请与递交**

| 权限 | 名称 | 接口 |
|---|---|---|
| `application:read` | 查看申请和材料清单 | `application_list`、`active_applications`、`application_detail` |
| `application:record_intention` | 记录选择意向 | `record_intention` |
| `application:change_target_round` | 改选目标批次 | `change_target_round` |
| `application:acknowledge_requirement_changes` | 知悉要求变化 | `acknowledge_requirement_changes` |
| `application:mark_other_materials_final` | 标记其他材料已定稿 | `mark_other_materials_final` |
| `application:unmark_other_materials_final` | 撤销其他材料已定稿 | `unmark_other_materials_final` |
| `application:send_checklist` | 发出申请材料清单 | `send_checklist` |
| `application:record_checklist_confirmation` | 记录清单项确认 | `record_checklist_confirmation` |
| `application:undo_checklist_confirmation` | 撤销清单项确认 | `undo_checklist_confirmation` |
| `application:replace_checklist_material` | 更换清单项材料 | `replace_checklist_material` |
| `application:record_submitted` | 记录已递交 | `record_submitted` |
| `application:correct_submitted` | 改正递交记录 | `correct_submitted` |
| `application:abandon_application` | 记录放弃 | `abandon_application` |
| `application:restore_application` | 恢复申请 | `restore_application` |

**PS**

| 权限 | 名称 | 接口 |
|---|---|---|
| `ps:read` | 查看稿件、比较版本、预览计数 | `ps_of_application`、`ps_version_detail`、`ps_version_diff`、`ps_preview` |
| `ps:upload_student_edit` | 上传学生自改稿 | `upload_student_edit` |
| `ps:upload_manual_draft` | 上传手动稿件 | `upload_manual_draft` |
| `ps:record_student_review` | 记录学生核对确认 | `record_student_review` |
| `ps:undo_student_review` | 撤销学生核对确认 | `undo_student_review` |
| `ps:record_final_confirmation` | 记录学生最终确认 | `record_final_confirmation` |
| `ps:undo_final_confirmation` | 撤销学生最终确认 | `undo_final_confirmation` |

**问 AI、文件与任务**

| 权限 | 名称 | 接口 |
|---|---|---|
| `conversation:use` | 使用问 AI | `list_conversations`、`create_conversation`、`hide_conversation`、`conversation_messages`、`save_focus`、`ask`、`stop_answer`、`mark_run_wrong` |
| `file:upload` | 上传文件 | `upload_file` |
| `file:read` | 查看和下载文件 | `file_detail`、`file_content` |
| `task:read` | 查看任务进度 | `task_status` |
| `task:retry` | 继续失败或等待输入的任务 | `task_retry`、`task_pasted_text` |

### 3.2 运营的权限

| 权限 | 名称 | 接口 |
|---|---|---|
| `run:read` | 查看运行记录和当时的对话 | `list_runs`、`get_run` |
| `run:reveal_run_actor` | 查看运行属于哪位顾问，或含学生姓名的原文；须填写原因，并留下访问记录 | `reveal_run_actor` |

### 3.3 不需要权限的接口

| 接口 | 要求 |
|---|---|
| `session_login` | 无 |
| `session_logout`、`me`、`projection_labels` | 已登录 |

### 3.4 需要多项检查的接口

表中的权限是调用接口的入口权限。接口还涉及其他资源或操作的，继续检查：

| 接口 | 入口权限之后的检查 |
|---|---|
| 工作台 | 每个事项来源对应资源的查看权限，没有的不返回 |
| 打开对话中的对象 | 该对象对应资源的查看权限和数据范围 |
| 文件查看和下载 | 文件关联的业务数据的查看权限和数据范围 |
| 继续失败或等待输入的任务 | 任务由用户发起的，检查当前用户对原操作的权限和数据范围 |
| 问 AI | 每次工具调用对应资源的查看权限和数据范围 |

### 3.5 页面

页面不另设权限。每个页面写明一个入口权限，即它的主要数据的查看权限；菜单和路由使用同一份对应关系。

| 页面 | 地址 | 入口权限 |
|---|---|---|
| 工作台、从对话打开对象 | `/`、`/open` | `workspace:read` |
| 学生列表、学生详情 | `/students`、`/students/:id` | `student:read` |
| 申请详情 | `/applications/:id` | `application:read` |
| PS 稿件 | `/applications/:id/ps` | `ps:read` |
| 项目知识库、项目详情 | `/programs`、`/programs/:id` | `program:read` |
| 问 AI | `/ask` | `conversation:use` |
| 观测台、运行详情 | `/observe`、`/observe/runs/:id` | `run:read` |

| 情况 | 页面的处理 |
|---|---|
| 登录后 | 按 `GET /me` 返回的权限显示菜单，进入第一个有权限的页面 |
| 未登录或登录失效 | 显示登录页，登录后回到原地址 |
| 直接输入没有权限的地址 | 显示“没有权限”，不请求该页数据，也不自动跳转 |
| 对象不存在或不在数据范围内 | 显示“不存在”，不区分两种原因 |
| 页面中某个区域或按钮没有权限 | 不显示该区域或按钮，其余照常 |

页面控制只影响显示。前端代码不含业务数据，数据都来自后端接口，由后端按第 5 节检查，因此绕过页面直接调用接口的结果相同。

## 4. 数据范围

有权限只说明能做这种操作，还须检查数据是否在范围内。

| 数据 | 范围 |
|---|---|
| 学生、背景原文、背景事实、更正记录、申请、递交记录改正、申请材料清单、清单项、PS 稿件、PS 版本、PS 回答 | 学生的负责顾问是当前用户 |
| 学校、学校来源策略、申请项目、项目要求及其各项要求、出处、待核对项、手动修正记录、冲突记录、差异记录 | 声明为共用：有权限即可访问 |
| 文件 | 已关联业务数据的，随该数据；未关联的，只限上传人 |
| 后台任务、提取草稿 | 随任务或草稿所属的对象 |
| 问 AI 会话、“答错了”反馈 | 仅本人 |
| 运行记录 | 有 `run:read` 的用户可查看全部，默认不显示顾问身份，学生姓名用代号代替。查看原文须填写原因并留下访问记录 |

工作台的事项按对象分配：

| 事项 | 显示给 |
|---|---|
| 学生、申请、PS 的事项 | 负责顾问 |
| 待核对的项目要求 | 有学生正在申请该项目的顾问 |
| 要求冲突、官网同步失败 | 所有顾问 |

- 业务对象的范围沿数据表的外键推出，例如 PS 版本 → 稿件 → 申请 → 学生 → 负责顾问，实现见 [query](query.md)。
- 每类业务对象都必须有明确的范围，否则应用不能启动：

  | 情况 | 处理 |
  |---|---|
  | 能推出归属的学生 | 按负责顾问限定 |
  | 声明为共用 | 有权限即可访问 |
  | 既推不出归属，也没有声明为共用 | 应用不能启动 |
  | 能推出归属，又声明为共用 | 声明矛盾，应用不能启动 |

- 列表、计数、关联内容、文件和单个对象使用同一份范围。范围作为条件写入 SQL，不在取出数据后过滤。
- 范围外的对象与不存在的对象返回相同结果，不透露对象是否存在。

## 5. 检查

```mermaid
flowchart LR
  A[请求] --> B{已登录}
  B -->|否| E1[401]
  B -->|是| C{有权限}
  C -->|否| E2[403，写明缺少的权限]
  C -->|是| D{在数据范围内}
  D -->|否| E3[404]
  D -->|是| F[业务规则与执行]
```

### 5.1 结果

| 结果 | 由谁判断 | 返回 | 依据 |
|---|---|---|---|
| 允许 | `auth`、查询入口、业务活动入口 | 执行 | — |
| 未登录 | `auth` | 401 | — |
| 拒绝：缺少权限 | `auth` | 403 | 缺少的权限编号 |
| 拒绝：不在数据范围内 | 查询入口、业务活动入口 | 404，与不存在相同 | 对外不说明，运行记录中为 `not_found` |
| 需要确认 | [控制层](control.md)，仅用于 AI 的结果 | 存为草稿，等人确认 | 业务活动的执行等级 |

`auth` 只给出允许或拒绝。需要确认的草稿不会写入业务数据；用户确认时，再按确认人检查一次权限和数据范围。

### 5.2 位置

| 检查 | 位置 |
|---|---|
| 登录 | 接口层。用户只取自会话，不接受请求体或工具参数中的用户和角色 |
| 权限 | 接口层按接口检查；业务活动入口按活动、查询入口按资源再查一次，因为后台进程和 agent 不经过接口层 |
| 数据范围 | [业务活动入口](activity.md)和[查询入口](query.md)；活动要引用的其他对象同样检查 |

- 默认拒绝：接口、查询或业务活动没有写明权限的，应用不能启动。
- 三处使用同一份授权表，按权限判断，不按角色名称判断。
- 查询调用另一个查询时，后者的权限和数据范围照样检查。
- 前置条件和约束规则按全部数据求值，不检查权限，结果只说明规则是否满足。

## 6. AI 与后台任务

| 情形 | 例子 | 授权依据 |
|---|---|---|
| 用户直接操作 | 记录已递交 | 当前用户的权限和数据范围 |
| 用户提问，AI 查询 | 问 AI | 提问人的权限和数据范围；工具只读 |
| 用户发起，后台执行 | 提取背景事实、解析文件 | 发起人的权限和数据范围；只处理登记的对象 |
| 策略或定时触发 | 检查 PS、月度同步 | 授权表中允许系统执行的活动；只由后台进程发起，用户不能直接调用 |

用户发起的任务：

- 记录发起人、业务活动和目标对象，运行记录同时写明发起人和执行者。
- 登记时检查一次；每次开始执行（包括重试）和写入前，按发起人当时的权限和数据范围再检查。
- 发起人已失去权限的，任务停止，不写入，也不自动重试。
- 由另一位用户继续的，改按这位用户检查，并记为新的发起人。

用户的操作引发的策略任务属于系统任务，例如上传稿件后检查 PS，不沿用用户的权限。

## 7. 授权的保存与管理

| 内容 | 位置 | 变更方式 |
|---|---|---|
| 权限与接口、角色与权限、允许系统执行的活动 | `config/permissions.yaml` | 随代码评审和发布 |
| 用户与角色 | `app_user.roles` | 只由系统负责人在服务器上用命令行操作 |
| 负责关系 | `student.responsible_consultant_id` | 建立学生时写入 |
| 共用资料的声明 | 业务模块登记归属处，见 [query](query.md) 第 2 节 | 随代码评审和发布 |

共用的项目资料由所有顾问维护，修改都有记录；以后需要专人维护时，新增角色并调整授权表即可。

角色只有两个且很少变化，授权表放在配置文件中即可评审和追溯，不设角色管理页面。

合入检查：

| 检查对象 | 要求 |
|---|---|
| 接口 | 写明入口权限，或列为不需要权限 |
| 查询，包括只在内部调用的和 AI 工具调用的 | 写明所需的查看权限和数据范围 |
| 已上线的业务活动 | 人工执行的，至少有一个角色能执行；由 AI 或系统执行的，列在允许系统执行的活动中 |
| 业务对象 | 能推出归属，或声明为共用 |
| 授权表 | 角色、权限、接口和活动都存在，每个权限至少授予一个角色 |

**变更角色**：同一事务中修改角色、记录变更、撤销该用户的全部会话，提交后删除会话缓存，用户须重新登录。

**留痕**：

| 事件 | 记录在 | 内容 |
|---|---|---|
| 执行业务活动，包括被拒绝的 | 运行记录 | 执行者、发起人、活动、对象、结果和拒绝原因 |
| 接口或查询因缺少权限被拒绝 | 应用日志 | 用户、权限、接口、时间 |
| 查看运行所属的顾问或含学生姓名的原文 | `run_access` | 查看人、原因、时间 |
| 变更角色 | 角色变更记录，只追加 | 账号、变更前后的角色、操作人、时间 |

顾问查看自己负责的学生不逐次记录。日志中不写学生资料。

## 8. 登录与会话

| 接口 | 行为 |
|---|---|
| `POST /session` | 校验应用账号的密码哈希，生成随机会话令牌，数据库仅存令牌哈希和过期时间。通过 HTTPS 设置 Secure、HttpOnly、SameSite Cookie。失败统一返回登录失败。同一登录名 15 分钟内输错 5 次，锁定 15 分钟，返回 429；登录名不存在时处理相同，不透露账号是否存在（Q-290）。 |
| `GET /me` | 返回当前用户、角色、权限编号和运行环境 |
| `DELETE /session` | 先在数据库撤销登录会话，再删除缓存，清除 Cookie。何时生效见下表。问 AI 的会话历史另由 `ask_ai` 管理。 |

这里处理系统登录密码。PRD NFR-06 所属的客户网申账号管理不在发布 1（Q-197）。

会话以 PostgreSQL 为准，Redis 中缓存 5 分钟（[ADR 0008](../../adr/0008-redis.md)）。

| 时机 | 处理 |
|---|---|
| 过期 | 登录 12 小时后失效，不因使用而延长；2 小时没有访问也失效，误差不超过 5 分钟 |
| 每次请求 | 先查缓存，没有再查数据库并写入缓存。缓存键是令牌的哈希，内容是用户编号、登录名、角色和过期时间 |
| 最后访问时间 | 最多每 5 分钟写一次数据库 |
| 退出登录、变更角色 | 数据库标记失效后删除缓存。删除成功的立即生效；Redis 故障导致删除失败的，旧会话最多再有效 5 分钟（Q-288） |
| Redis 不可用 | 直接查数据库 |

长连接和历史：

- `web` 在接收请求时解析登录会话并检查同源写请求。长连接每 15 秒重新核对登录和权限，失效即关闭；数据范围在每次推送前检查。重新登录后取回保存的回答。
- `ask_ai` 在读取、发布、回看或跳转时重新核对数据范围。失去权限时撤下受限内容及其派生项，预览、计数、引用卡和历史快照中都不保留。
- [观测台](observe.md)不提供到工作页面的跳转（Q-262）。

## 9. 测试

| 内容 | 方法 |
|---|---|
| 授权表正确 | 按 9.1 的验收矩阵逐项检查。期望结果依据 PRD 手写，不从授权表读取 |
| 授权表得到执行 | 从实际挂载的路由逐个检查：每个角色调用全部接口，结果与授权表一致（`tests/platform/test_operator_scope.py`） |
| 数据范围 | 以另一位顾问的身份执行全部查询和工具，取不到数据（`tests/modules/test_data_scope.py`） |
| 后台任务 | 发起人在执行前、重试前、写入前失去权限，任务停止且不写入；用户不能直接调用系统活动 |
| 登录与会话 | 登录、退出、令牌过期、输错锁定、退出和变更角色后旧会话失效、同源检查、伪造角色 |
| 问 AI 与历史 | 会话与消息错配、跨负责范围的关联查询、订阅期间撤权、已隐藏会话恢复、通过反馈猜测运行 |

断言拒绝时返回体、提示和推理图均不包含受限数据。

### 9.1 权限验收矩阵

| 场景 | 仅顾问 | 仅运营 | 顾问和运营 | 依据 |
|---|:---:|:---:|:---:|---|
| 查看自己负责的学生 | 允许 | 拒绝 | 允许 | NFR-12、US-1906 |
| 查看其他顾问的学生 | 拒绝 | 拒绝 | 拒绝 | NFR-12、Q-297 |
| 维护共用的项目资料 | 允许 | 拒绝 | 允许 | Q-278、Q-256 |
| 使用问 AI | 允许 | 拒绝 | 允许 | Q-256 |
| 接收工作数据的变化 | 允许 | 拒绝 | 允许 | Q-256、Q-297 |
| 查看观测台的运行记录 | 拒绝 | 允许 | 允许 | US-1906 |
| 在问 AI 中打开其他人的会话 | 拒绝 | 拒绝 | 拒绝 | Q-136 |

运营在观测台只读查看当时的对话，不等于能打开顾问的会话（Q-136）。

## 10. 不包含

发布 1 不包含：角色继承、字段级权限、组织层级、多租户、学生交接与协作、账号停用、角色管理页面。
