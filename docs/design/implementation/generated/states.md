# 状态机（BA-L1）

> 本文件由 `python3 model/states.py` 从 BA-L1 生成，不手改。状态列存状态编号，合法转换由业务活动入口检查（实现设计第 1 节）。

## 学生（`obj.apply.student`）

状态：服务中（`in_service`）、已归档（`archived`）；初始：服务中。

```mermaid
stateDiagram-v2
  state "服务中" as in_service
  state "已归档" as archived
  [*] --> in_service : 建立学生
  in_service --> archived : 归档学生
  in_service --> archived : 自动归档学生
  archived --> in_service : 恢复学生
```

| 从 | 到 | 业务活动 | 条件 | 出处 | 发布 |
|---|---|---|---|---|---|
| （新建） | 服务中 | `act.apply.create_student` 建立学生 | — | US-0607 | 1 |
| 服务中 | 已归档 | `act.apply.archive_student` 归档学生 | — | US-0608-AC1 | 1 |
| 服务中 | 已归档 | `act.apply.auto_archive_student` 自动归档学生 | — | US-0608-AC4 | 1 |
| 已归档 | 服务中 | `act.apply.restore_student` 恢复学生 | — | US-0608-AC3 | 1 |

说明：已归档的学生资料全部保留，但不出现在列表、待办和问 AI 中，也不能办理业务。删除不是状态，删除后没有这名学生

## 申请（`obj.apply.application`）

状态：准备中（`preparing`）、已递交（`submitted`）、已放弃（`abandoned`）；初始：准备中。

```mermaid
stateDiagram-v2
  state "准备中" as preparing
  state "已递交" as submitted
  state "已放弃" as abandoned
  [*] --> preparing : 记录选择意向
  preparing --> submitted : 记录已递交
  preparing --> abandoned : 记录放弃
  abandoned --> preparing : 恢复申请
  submitted --> preparing : 改正递交记录
```

| 从 | 到 | 业务活动 | 条件 | 出处 | 发布 |
|---|---|---|---|---|---|
| （新建） | 准备中 | `act.apply.record_intention` 记录选择意向 | — | US-1103-AC1 | 1 |
| 准备中 | 已递交 | `act.apply.record_submitted` 记录已递交 | — | BR-34, US-1103-AC3, US-0710-AC3 | 1 |
| 准备中 | 已放弃 | `act.apply.abandon_application` 记录放弃 | — | BR-20, US-1103-AC5 | 1 |
| 已放弃 | 准备中 | `act.apply.restore_application` 恢复申请 | — | BR-20, US-1103-AC5 | 1 |
| 已递交 | 准备中 | `act.apply.correct_submitted` 改正递交记录 | — | US-1103-AC6, Q-180 | 1 |

说明：待递交不是状态，由业务事实“待递交”得出，出新版本、上限变化后随之改变，不需要退回类的转换。已递交在业务上没有撤回或递交后放弃，只有记错时的改正。

## PS 版本（`obj.apply.ps_version`）

状态：待检查（`pending_check`）、检查合格（`check_passed`）、检查不合格（`check_failed`）、学生已最终确认（`student_final_confirmed`）；初始：待检查。

```mermaid
stateDiagram-v2
  state "待检查" as pending_check
  state "检查合格" as check_passed
  state "检查不合格" as check_failed
  state "学生已最终确认" as student_final_confirmed
  [*] --> pending_check : 起草 PS（发布 2）
  [*] --> pending_check : 修改 PS（发布 2）
  [*] --> pending_check : 上传学生自改稿
  [*] --> pending_check : 上传手动稿件
  pending_check --> check_passed : 检查 PS [PS 版本.是否超长 = 否]
  pending_check --> check_failed : 检查 PS [PS 版本.是否超长 = 是]
  check_passed --> student_final_confirmed : 记录学生最终确认
  student_final_confirmed --> check_passed : 撤销学生最终确认
  pending_check --> check_passed : 重新检查 PS [PS 版本.是否超长 = 否]
  pending_check --> check_failed : 重新检查 PS [PS 版本.是否超长 = 是]
  check_failed --> check_passed : 重新检查 PS [PS 版本.是否超长 = 否]
  check_passed --> check_failed : 重新检查 PS [PS 版本.是否超长 = 是]
  student_final_confirmed --> check_failed : 重新检查 PS [PS 版本.是否超长 = 是]
```

| 从 | 到 | 业务活动 | 条件 | 出处 | 发布 |
|---|---|---|---|---|---|
| （新建） | 待检查 | `act.apply.draft_ps` 起草 PS | — | BR-16 | 发布 2 |
| （新建） | 待检查 | `act.apply.revise_ps` 修改 PS | — | BR-16, US-0705-AC2 | 发布 2 |
| （新建） | 待检查 | `act.apply.upload_student_edit` 上传学生自改稿 | — | BR-16, US-0705-AC4 | 1 |
| （新建） | 待检查 | `act.apply.upload_manual_draft` 上传手动稿件 | — | BR-16, US-0705-AC5, Q-176 | 1 |
| 待检查 | 检查合格 | `act.apply.check_ps` 检查 PS | PS 版本.是否超长 = 否 | US-0706 | 1 |
| 待检查 | 检查不合格 | `act.apply.check_ps` 检查 PS | PS 版本.是否超长 = 是 | BR-17, US-0706-AC2 | 1 |
| 检查合格 | 学生已最终确认 | `act.apply.record_final_confirmation` 记录学生最终确认 | — | BR-18, US-0708-AC3 | 1 |
| 学生已最终确认 | 检查合格 | `act.apply.undo_final_confirmation` 撤销学生最终确认 | — | Q-180 | 1 |
| 待检查 | 检查合格 | `act.apply.recheck_ps` 重新检查 PS | PS 版本.是否超长 = 否 | Q-180 | 1 |
| 待检查 | 检查不合格 | `act.apply.recheck_ps` 重新检查 PS | PS 版本.是否超长 = 是 | BR-17, Q-180 | 1 |
| 检查不合格 | 检查合格 | `act.apply.recheck_ps` 重新检查 PS | PS 版本.是否超长 = 否 | BR-17, Q-261 | 1 |
| 检查合格 | 检查不合格 | `act.apply.recheck_ps` 重新检查 PS | PS 版本.是否超长 = 是 | BR-17, Q-180 | 1 |
| 学生已最终确认 | 检查不合格 | `act.apply.recheck_ps` 重新检查 PS | PS 版本.是否超长 = 是 | BR-17, Q-180 | 1 |

说明：修改不改变旧版本的状态，而是形成新版本（从“待检查”开始）。长度要求不可用时停在待检查；长度上限变化、待核对的上限经顾问核对、申请恢复时，由系统按当前要求重新检查当前版本，超长的改为检查不合格，不再超长的恢复为检查合格（作废的最终确认不自动恢复），任何时候都不出现超长而合格的版本。
