# 模块详细设计：`student_profile` 学生与背景事实

- 状态：用户已审阅（2026-12-20，Q-212）。
- 类别：A 类；扩展点在 `server/student_profile/extensions/`（C 类）。
- 依据：架构设计 6.1、7.3；实现设计第 2.4 节；[数据表明细](../data-tables.md)；BA-L1 能力 `cap.apply.background_facts`；扩展点 `ext.apply.transcript_template`、`ext.apply.ai_extract_background_facts`（Q-211）。

## 1. 职责

学生建档、背景原文、背景事实的提取、录入与更正。写入 `student`、`background_source_text`、`background_fact`、`background_fact_correction`、`background_fact__background_source_text`。

| 业务活动 | 发起 | 接口 |
|---|---|---|
| `act.apply.create_student` 建立学生 | 顾问 | `POST /students` |
| `act.apply.extract_background_facts` 提取背景事实 | 顾问发起，后台执行 | `POST /students/{id}/fact-extractions`（返回任务 ID） |
| `act.apply.record_background_fact` 录入背景事实 | 顾问逐条确认草稿中关系为新增的条目 | `POST /students/{id}/background-facts` |
| `act.apply.correct_background_fact` 更正背景事实 | 顾问逐条确认草稿中关系为补充、更正或限定的条目 | `POST /background-facts/{id}/corrections` |

录入、更正各有自己的接口（Q-238）：发布 1 顾问的执行前确认活动在页面上直接执行（`control` 第 1 节，Q-142），基于模型的测试按每个业务活动的接口检验。

## 2. 处理函数

### 2.1 建立学生

输入姓名、学业状态；系统写建档日期（当天）和负责顾问（当前用户）。同名同日由唯一约束拒绝（标识为姓名 + 建档日期，Q-177），返回 409，页面提示改天或在姓名后加区分。

### 2.2 提取背景事实（执行前确认）

1. 接口收粘贴文本或文件 ID，登记任务。文件先等 `files` 的解析任务完成（任务依赖），取得原文。
2. 任务执行：写一行背景原文（原文不改写；来源按输入：上传文件为“学生上传的文件”，粘贴为“学生口述”）。这一行属本活动的后置结果，提取失败也保留。
3. 读成绩：上传的是成绩文件时，先按 `ext.apply.transcript_template` 找匹配的模板确定性读出成绩项和分值；没有匹配的模板，交大模型读（2.2 第 4 步，Q-193）。粘贴文本中口述的成绩不提取（Q-188）。
4. 其余内容：经 `llm` 出口调用 `ext.apply.ai_extract_background_facts`，输入原文和该学生已有的背景事实，结构化输出草稿：每条的类别、内容、依据片段、与已有事实的关系（新增、补充、更正、限定）、关联的已有事实；另有待追问、给你的事项、编造请求。
5. 草稿交 `control` 存为执行前确认的草稿（`control_draft`），不写背景事实。成绩草稿已有同一成绩项的，并排给出新旧分数和考试日期；新成绩单考试日期更早或总分没提高的标“可能传错了文件”（Q-186）。

### 2.3 顾问确认草稿

确认页逐条调用录入或更正的接口（确认、修改后确认），请求带草稿编号和条目序号，由 `control` 记下该条的处理结果；丢弃经 `POST /fact-extractions/{id}/discard`（条目序号，或整份）。按条目的关系：

- 关系为新增：`record_background_fact`，写背景事实，编号为该学生下一个序号；与背景原文的关联写关联表。
- 关系为补充、更正、限定：`correct_background_fact`，改内容、出处，追加一条更正记录（时间、旧内容、新内容）。
- 成绩：同一成绩项只留一条，确认后直接覆盖分值和日期，不记更正记录；新的成绩文件替换旧的，旧文件与旧背景原文删除（Q-186、Q-188）。

- 成绩条目一律经“录入背景事实”：同一成绩项已有的覆盖该行（编号不变），不经“更正背景事实”（Q-238 第 9 条）。

每条一个业务活动、一个事务；某条被拦截不影响其他条，结果逐条返回。

编码中的实现说明（Q-238）：

- 发起提取的接口在 OpenAPI 中声明 `x-runs-as: task`：只登记任务，活动由任务入口以系统身份执行；文件要等它的解析任务完成（任务依赖）。草稿按学生列在学生详情的 `drafts` 中。
- 大模型给出取值之外的类别（实测有，如“成绩与技能”）时，该条类别留空，由顾问选，不猜。
- 扩展点调用失败时整个活动回滚，背景原文不写；原文留在任务参数和运行记录里，任务按重试后失败处理，顾问重新提交。
- 评测样例：`tests/modules/data/extraction/`（5 份虚构文本与录下的回答，`scripts/record_extraction_samples.py` 录制，重录要花钱，先问用户）。事件“背景事实已变化”的后续策略（变化提醒、重判达标、语言成绩补充）的目标活动都不在发布 1，`activity` 不登记（见 `tasks` 第 3 节）。

## 3. 查询

| 接口 | 返回 |
|---|---|
| `GET /students` | 姓名、建档日期、学业状态、负责顾问、申请数；新建的在前 |
| `GET /students/{id}` | 背景事实（按类别分组，含来源、出处、“AI 读取”标记、更正记录）、背景原文列表、申请列表（经 `application` 的查询） |
| `GET /fact-extractions/{id}` | 草稿各条、待追问、给你的事项、编造请求 |

## 4. 扩展点

| 扩展点 | 位置 | 手写测试 |
|---|---|---|
| `ext.apply.transcript_template` 成绩单模板解析（按模板） | `extensions/transcripts/<模板编号>.py`，前期只有雅思 | 用虚构的成绩单样本：各字段、日期格式统一、不读个人信息 |
| `ext.apply.ai_extract_background_facts` AI 提取背景事实 | `extensions/ai_extract_background_facts.py` | 评测样例：原文没有的不补、口述成绩不提取、编造请求单列 |

真实雅思成绩单只在本地 `local-private/ielts/`（不进仓库），手写测试只用虚构样本。

## 5. 状态与异常

| 情形 | 处理 |
|---|---|
| 文件解析失败到最后一步 | 任务等顾问粘贴正文（`files` 的兜底链） |
| 大模型提取失败 | 重试 2 次后“失败待处理”；背景原文已保存，顾问可重试 |
| 草稿放置不确认 | 草稿保留，不过期；工作台列出待确认的草稿 |
| 确认时已有事实被别处改过 | 更正活动按当前值写入，更正记录的旧内容取当前值 |
