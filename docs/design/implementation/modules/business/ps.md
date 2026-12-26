# 模块详细设计：`ps` PS 稿件

- 状态：用户已审阅（2026-12-20，Q-210）。
- 类别：A 类（按设计编写）；扩展点在 `server/ps/extensions/`（C 类）。
- 依据：架构设计 6.1、7.1；实现设计第 2.6 节；[数据表明细](../../generated/data-tables.md)；[状态机](../../generated/states.md)“PS 版本”；BA-L1 能力 `cap.apply.writing`。
- 清单：[入口、处理、数据、出口、配置](../../generated/inventory.md#ps)，由代码生成。

## 1. 职责

PS 稿件的版本、计数与长度检查、学生核对与最终确认。写入 `ps_document`、`ps_version`、`ps_answer`、`fact_ps_over_limit`，其他模块不写这些表。

| 业务活动 | 发起 | 接口 |
|---|---|---|
| `act.apply.upload_student_edit` 上传学生自改稿 | 顾问 | `POST /applications/{id}/ps/student-edits` |
| `act.apply.upload_manual_draft` 上传手动稿件 | 顾问 | `POST /applications/{id}/ps/manual-drafts` |
| `act.apply.check_ps` 检查 PS | 策略：计数已记录 → 检查 PS | 无 |
| `act.apply.recheck_ps` 重新检查 PS | 策略：要求已变化、要求已核对、申请已恢复 → 重新检查 PS | 无 |
| `act.apply.record_student_review` / `undo_student_review` | 顾问 | `POST /ps-versions/{id}/record-student-review`、`/undo-student-review` |
| `act.apply.record_final_confirmation` / `undo_final_confirmation` | 顾问 | `POST /ps-versions/{id}/record-final-confirmation`、`/undo-final-confirmation` |

## 2. 处理函数

处理函数只返回写入（`Writes`），前置条件、状态转换、约束、事件和运行记录由 `activity` 完成。

### 2.1 上传（学生自改稿、手动稿件）

输入：`file_id`；顾问核对后的 `body`（正文）、`language`（语言编号）、`answers`（按要点作答时的 `[{seq, answer_text}]`）。

1. 取申请的 PS 稿件；还没有就新建一行 `ps_document`（只有外键）。已有时也把稿件行列入写入（不改列），入口据此定事件的所属实例，策略“计数即检查”才能找到新版本。
2. 版本号 = 该稿件已有最大版本号 + 1。
3. 计数：调扩展点 `count(text) -> (words, chars)`（BR-40），对正文计数；按要点作答的，对每个回答分别计数。
4. 返回写入：`ps_version`（`version_no`、`origin` = `student_edit` 或 `manual_upload`、`source_file_id`、`language`、`body`、`word_count`、`char_count`）和 `ps_answer` 各行。
5. 状态由 `activity` 按“（新建）→ 待检查”设置；事件“PS 版本已生成”“计数已记录”。

“计数已记录”经策略登记“检查 PS”任务，检查在提交后由后台执行（与 BA-L1 的策略一致）；页面先显示“检查中”，任务完成后刷新。

### 2.2 检查 PS、重新检查 PS

1. 调 `rules.compute("是否超长", 版本)` 现算（留存的事实，`rules.fact` 只读事实表；投影为此也带上留存事实的口径）：取 PS 版本的计数、各回答词数和适用要求的长度上限（手动修正已写入要求本身，见 `act.apply.record_manual_correction`）。
2. 返回写入：`fact_ps_over_limit` 一行（取值、依据 = 口径在该版本上读到的上限与计数、计算时间、模型版本），重新检查时覆盖该版本原有的一行；再写版本行本身（不改列），入口按事实表的取值选状态转换。
3. 状态转换由 `activity` 按转换的条件选：否 → 检查合格；是 → 检查不合格；不判定 → 没有匹配的转换，状态不变（停在待检查，要求不可用时列为待核对）。
4. 重新检查只针对当前版本；原状态是“学生已最终确认”而变为“检查不合格”时，处理函数声明发生了“最终确认失效”事件，经策略更新清单中的 PS 项，工作台列出。

长度要求以当前生效的核实结果为准（Q-215）。本次未能核实某一项时，如有上次核实值，继续使用。首次未知的上限不能用于判合格，首次 AI 抽取标为待核对的“官方明确没有限制”也不能用于放行。上传前预览、检查和问 AI 预判使用相同口径。单项提醒不触发重查，不改变已有版本状态。

### 2.3 学生核对确认、最终确认及撤销

- 记录学生核对确认：写 `student_reviewed_on`（输入的日期，默认当天）。撤销：清空该列；撤销记录即这次业务活动的运行记录。
- 记录学生最终确认、撤销：只有状态转换，没有列写入（处理函数写版本行本身，入口按它做状态转换）；事件“已最终确认”“最终确认失效”经策略更新清单中的 PS 项。“最终确认只能对已检查合格的当前版本”由前置条件执行（Q-244）。

### 2.4 锁

PS 的业务活动先锁申请行、再锁 PS 稿件行（顺序固定，避免死锁）：前置条件要读“申请.还没递交”，锁住申请可防止与“记录放弃”“记录已递交”并发时读到过期的状态。

## 3. 查询

| 接口 | 返回 |
|---|---|
| `GET /applications/{id}/ps` | 稿件、版本时间线（版本号、来源、语言、状态、计数、是否当前版本、学生核对确认）、`next` 下一步的代号（由状态推出，只是建议，C49；与工作台“进行中的申请”同一口径，由 `application` 提供；已递交、已放弃的为空） |
| `GET /ps-versions/{id}` | 正文、各回答、计数、是否超长及依据、检查时用的上限、原始文件（`{id, name}`，粘贴的为空） |
| `GET /ps-versions/{id}/diff?against=` | 与另一版本的差异：按词比较（Python `difflib`），默认与上一版比；返回 `{against, changes: [{op: equal/delete/insert, text}]}`，保留分段，第一版 `against` 为空；页面总是从旧稿比到新稿 |
| `POST /applications/{id}/ps/previews` | 上传前的预览：输入正文（文件解析结果，顾问可先改），按适用要求给出识别的语言、切分的回答、计数和是否超长的预判（与检查同一口径，`rules.compute` 以计数为给定值）；不写库（Q-210） |

预览归本模块而不归 `files`：切分回答要按项目要求的写作要点，属于业务内容，`files`（B 类）不能做。

## 4. 扩展点

声明在 BA-L1 的 PS 版本上（Q-211），签名、含义和出错处理以模型为准，这里只写位置和测试。预览（`preview.py`，A 类）调用后两个扩展点。

| 扩展点 | 位置 | 手写测试 |
|---|---|---|
| `ext.apply.count` 稿件计数，实现 `rule.apply.count_algorithm` | `extensions/count.py` | BR-40 的每一条和关键例子各一组用例 |
| `ext.apply.split_answers` 回答切分 | `extensions/split_answers.py` | 有标题、标题措辞略有差异、没有标题三类 |

## 5. 状态与异常

| 情形 | 处理 |
|---|---|
| 申请已递交或已放弃时上传、记录确认 | 前置条件不满足，409 |
| 对不是当前版本或未检查合格的版本记最终确认 | 前置条件不满足，409（`act.apply.record_final_confirmation`） |
| 超长却要判合格 | 不会发生：状态由“是否超长”决定；约束 `rule.apply.over_limit_not_pass` 在写入后再查一次 |
| 计数扩展点出错 | 回滚，上传失败，页面提示重试 |
| 长度要求不可用 | 停在待检查；工作台列出待核对 |

## 6. 测试约束

- 手写：计数、回答切分、差异比较、预览。发布 1 只上传英文稿，语言固定写“英文”（Q-228）。
- 基于模型的测试覆盖：上传、检查、重新检查、确认与撤销的前置条件和状态转换（状态机 12 条转换中发布 1 的 10 条）、约束“超长不得判合格”。
