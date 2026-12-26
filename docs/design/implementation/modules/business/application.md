# 模块详细设计：`application` 申请与递交

- 状态：用户已审阅（2026-12-20，Q-210）。
- 类别：A 类（按设计编写）。
- 依据：架构设计 6.1；实现设计第 2.5 节；[数据表明细](../../generated/data-tables.md)；[状态机](../../generated/states.md)“申请”；BA-L1 能力 `cap.apply.submission`、`cap.apply.school_planning`。
- 清单：[入口、处理、数据、出口、配置](../../generated/inventory.md#application)，由代码生成。

## 1. 职责

申请的建立、目标批次、申请材料清单与客户确认、递交、放弃与恢复。写入 `application`、`application_submit_correction`、`material_checklist`、`checklist_item`。

| 业务活动 | 发起 | 接口 |
|---|---|---|
| `act.apply.record_intention` 记录选择意向 | 顾问 | `POST /applications` |
| `act.apply.change_target_round` 改选目标批次 | 顾问 | `POST /applications/{id}/change-target-round` |
| `act.apply.acknowledge_requirement_changes` 知悉要求变化 | 顾问 | `POST /applications/{id}/acknowledge-requirement-changes` |
| `act.apply.mark_other_materials_final` / `unmark_other_materials_final` | 顾问 | `POST /applications/{id}/mark-other-materials-final`、`/unmark-other-materials-final` |
| `act.apply.send_checklist` 发出申请材料清单 | 顾问 | `POST /applications/{id}/send-checklist` |
| `act.apply.record_checklist_confirmation` 记录清单项确认 | 顾问 | `POST /applications/{id}/checklist-confirmations` |
| `act.apply.undo_checklist_confirmation` 撤销清单项确认 | 顾问 | `POST /checklist-items/{id}/undo-confirmation` |
| `act.apply.replace_checklist_material` 更换清单项材料 | 顾问 | `POST /checklist-items/{id}/replace-material` |
| `act.apply.refresh_checklist_ps` 更新清单中的 PS 项 | 策略：PS 版本已生成、已最终确认、最终确认失效 | 无 |
| `act.apply.record_submitted` 记录已递交 | 顾问 | `POST /applications/{id}/record-submitted` |
| `act.apply.correct_submitted` 改正递交记录 | 顾问 | `POST /applications/{id}/correct-submitted` |
| `act.apply.abandon_application` / `restore_application` | 顾问 | `POST /applications/{id}/abandon`、`/restore` |

## 2. 处理函数

### 2.1 记录选择意向（建立申请）

输入：学生、项目、申请季、所选分支（项目有分支时必选一个，前置条件）、目标批次（可选）。

1. 找适用的项目要求：`(program_id, season, stream)`；没有分支的项目分支为空字符串（数据表明细）。找不到时前置条件不满足（项目要求还没取得，BA-L1 前置条件，Q-242），409。
2. 目标批次：输入了就用；没输入就在适用于该学生的批次中取还没截止的最早一批（按截止日期升序，“今天”按学校所在地，Q-209），没有时取滚动录取中开放最早的（Q-258）；都没有则留空。是否适用按业务事实 `fact.apply.round_suits_student` 求值，不在查询中另写一遍条件。
   选了不适用的批次照常建立，回执的 `flags` 带规则 `rule.apply.round_for_applicant`；改选目标批次同此。
3. 返回写入：`application`（`student_id`、`program_id`、`season`、`selected_stream`、`program_requirement_id`、`target_round_id`）。状态由 `activity` 按“（新建）→ 准备中”设置。
4. 同一学生、同一项目、同一申请季已有申请时，唯一约束拒绝，返回 409（`rule.apply.one_stream` 由数据库保证）。

### 2.2 申请材料清单

- **发出清单**（Q-241）：PS 一项（类型 PS，材料写“PS”）总是由申请的 PS 稿件生成，“最终版本”指向当前版本（此时它必然已学生最终确认，前置条件“材料已全部定稿”保证）；适用要求的材料要求中类别为“其他”的，每项照录官网原文建一项（类型其他材料，最终版本为空）；有分支的加所选分支一项（照录分支名称）。没有取得材料要求时，回执带提示“知识库中没有该项目的其他材料要求，请按官网核对”。
- **发出前勾选**（Q-274）：申请详情在清单发出前给出 `materials`（材料、是否必交、说明、是否全校统一），界面默认全选；请求只带去掉的 `left_out`，这样页面打开后新同步到的材料仍会列入。去掉的不在当前材料要求中（或是 PS）时返回 422，提示刷新。去掉了哪些随活动输入留在运行记录中。
- **记录确认**：输入清单项 ID 列表和日期（默认当天），为每项写确认日期；全部确认后“待递交”由规则现算为是，不写库。
- **撤销确认**：清空确认日期。
- **更换材料**（PS 以外的项，PS 一项由前置条件拦下，Q-243）：这些项是材料快照、没有版本（Q-241），只清空这一项的确认日期，其他项保留。
- **更新清单中的 PS 项**（策略触发）：
  - PS 出新版本、最终确认被撤销或作废：清空 PS 项的确认日期，最终版本仍指向原版本；
  - 新版本学生最终确认：PS 项改指向这一版本，确认日期保持为空，等客户再确认。
  - 前置条件“已发出清单、还没递交”不满足时，任务以拦截结束，不重试（清单还没发出时本来就不需要更新）。
  - 实现按现在的数据判断，不看是哪个事件触发，重复执行结果相同；策略按“最近一层有实例”找清单项，新版本还没被引用时经申请找到全部清单项，PS 以外的项不动。
- 跨表一致性（入口检查，数据表明细“入口检查的跨表一致性”）：PS 一项必须有最终版本，且属于本申请的 PS 稿件。在处理函数中检查，不满足抛程序错误。清单项的材料是照录的文字，不引用材料要求，同步删改材料要求不影响已发出的清单（Q-241）。

### 2.3 递交、改正、放弃、恢复

- **记录已递交**：只有状态转换（准备中 → 已递交，条件“待递交 = 是”）；事件“申请已递交”。处理函数写申请行本身（不改列），入口按它做状态转换；放弃、恢复、改正递交同此。
- **改正递交记录**：输入原因（必填）；写 `application_submit_correction` 一行；状态 已递交 → 准备中；事件“递交记录已改正”经策略重新检查 PS 当前版本（Q-255）。
- **记录放弃**、**恢复申请**：只有状态转换；恢复的事件“申请已恢复”经策略重新检查 PS 当前版本。事件携带“放弃期间有变化”：放弃之后，适用的项目要求有差异记录或手动修正，或者学生的背景事实改过，为是。
- **标记 / 撤销其他材料已定稿**：写 `other_materials_final`。

### 2.4 锁

申请的业务活动锁申请行；清单类活动先锁申请行再锁清单行，与 `ps` 模块的锁顺序一致（申请 → 下层对象）。

## 3. 查询

| 接口 | 返回 |
|---|---|
| `GET /applications?student=&status=` | 申请列表：学生、项目、申请季、分支、状态、“待递交”（现算）、目标批次与窗口（现算，`fact.apply.round_window`） |
| `GET /students/{id}/applicant-type-impact?applicant_type=` | 学生身份改为该值时受影响的申请，见下 |
| `GET /applications/{id}` | 申请详情：上述字段，加清单各项与确认情况、递交记录改正、PS 摘要（经 `ps` 的查询接口取） |

可选批次和目标批次都带 `suits`（是否适用于该学生）；目标批次已截止时提示的下一批只从适用的批次中取。

**身份影响**：列出该学生准备中的申请；已递交、已放弃的不列，身份变化不影响它们。每份给出：

| 字段 | 内容 |
|---|---|
| 目标批次、改后是否适用 | 现在的目标批次按新身份是否适用 |
| 建议批次 | 按新身份的默认批次；与现在的目标批次相同时为空 |
| 批次是否按身份区分 | 该要求的批次都没有写明适用申请人时为否，页面提示到官网核对 |

学费、入学条件目前没有按身份记录，页面对列出的每份申请都提示到官网核对。

显示状态：存的是准备中、已递交、已放弃三种；“待递交 = 是”的准备中在界面显示为待递交（Q-180）。窗口状态用目标批次窗口的取值，界面注明当地时间（Q-209）。

## 4. 状态与异常

| 情形 | 处理 |
|---|---|
| 清单没全部确认或材料没全部定稿时记已递交 | 前置条件“待递交 = 是”不满足，409（`rule.apply.checklist_before_submit` 由这条前置条件执行，Q-243） |
| 已递交后记放弃 | 前置条件不满足，409；约束 `rule.apply.no_abandon_after_submit` |
| 重复建立同一项目同一申请季的申请 | 唯一约束，409 |
| 目标批次不属于该申请的项目要求 | 复合外键拒绝；正常流程中不会出现（改选只列同一要求下的批次） |

## 5. 测试约束

- 手写：建立申请时目标批次默认值（还没截止的最早一批，没有时取滚动录取的，Q-258；只取适用学生身份的，Q-307；固定“今天”）、身份影响、清单生成（PS 一项、其他材料、所选分支、没有材料要求时的提示）、更新清单中的 PS 项的两种情形、跨表一致性检查。
- 基于模型的测试覆盖：各活动的前置条件、申请状态机 5 条转换、约束规则、“待递交”“材料已全部定稿”“目标批次窗口”的口径（正反例题）。
