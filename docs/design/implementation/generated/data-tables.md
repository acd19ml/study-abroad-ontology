# 数据表明细（发布 1）

> 本文件由 `python3 model/tables.py` 从 BA-L1 生成，不手改。映射规则、模型之外的表、偏离与待确认见[数据表](../data-tables.md)。

- 每张业务表另有通用列：`id uuid PK`、`created_at`、`updated_at`、`updated_by`、`row_version`（乐观锁）、`model_version`；子表、事实表同样带通用列，关联表只有两侧外键。
- 可空：身份成员不可空；外键按关系基数，终点为 0..1 的可空；模型写了“为空时”的成员可空；其余不可空（Q-204）。
- 枚举列和状态列带 CHECK 约束，取值为模型的取值编号。
- 索引：外键列都建索引，已是主键或唯一约束首列的不重复建；另按查询需要建的在各表末尾列出。

## ER 图

鸦脚记法：`||` 恰好一个，`|o` 零或一个，`o{` 零或多个，`o|` 零或一个（被引用方唯一）；外键不可空的一端画 `||`，可空的画 `|o`。连线上的文字是 BA-L1 关系或外键的说明。复合外键见各表明细。

### 项目知识库

```mermaid
erDiagram
  school ||--o| school_source_policy : "包含"
  school ||--o{ program : "开设"
  program ||--o{ program_stream : "申请项目"
  program ||--o{ program_requirement : "包含"
  program_requirement ||--o{ requirement_item_source : "包含"
  program_requirement ||--o{ pending_requirement_item : "包含"
  program_requirement ||--o{ requirement_material : "包含"
  program_requirement ||--o{ application_round : "包含"
  program_requirement ||--o{ min_condition_item : "包含"
  program_requirement ||--o{ language_score_requirement : "包含"
  program_requirement ||--o{ document_requirement : "包含"
  program_requirement ||--o{ manual_correction : "包含"
  app_user ||--o{ manual_correction : "修正人"
  program_requirement ||--o{ requirement_conflict : "包含"
  program_requirement ||--o{ requirement_change : "包含"
  school {
    uuid id PK
    text school_name UK "学校名称"
    text school_en "学校英文名称 可空"
    text[] short_names "学校简称 可空"
    text region "国家或地区"
  }
  school_source_policy {
    uuid id PK
    uuid school_id FK,UK "包含"
    text priority "来源优先规则"
    text[] common_pages "学校公共页面"
  }
  program {
    uuid id PK
    uuid school_id FK,UK "开设"
    text program_name UK "项目名称"
    text program_name_en "项目英文名称 可空"
    text[] program_page "官网页面集合"
    text programme_code "项目代码 可空"
    text offering_unit "开设学院 可空"
  }
  program_stream {
    uuid id PK
    uuid program_id FK,UK "申请项目"
    text stream UK "分支；没有分支的项目记一行空字符串，作为唯一的默认分支"
  }
  program_requirement {
    uuid id PK
    uuid program_id FK,UK "包含"
    text season UK "申请季"
    text stream FK,UK "分支"
    text min_requirements "最低申请条件 可空"
    text general_requirements "全校一般入学要求 可空"
    text language_requirement "语言要求 可空"
    text ps_points "PS 写作要点 可空"
    text ps_answer_mode "PS 作答方式 可空"
    integer ps_point_word_limit "每个回答的词数上限 可空"
    text ps_submission "PS 提交方式"
    text ps_extra "PS 附带要求 可空"
    text curriculum "课程 可空"
    integer ps_word_limit "PS 词数上限 可空"
    integer ps_char_limit "PS 字符数上限 可空"
    text ps_limit_certainty "PS 长度要求确定程度 可空"
    text study_mode "学制与修读方式 可空"
    text teaching_language "授课语言 可空"
    text credits "学分 可空"
    text tuition_fee "学费 可空"
    text application_fee "申请费 可空"
    text admission_deposit "留位费 可空"
    text scholarships "奖学金 可空"
    text interview "面试 可空"
    text pre_entry_courses "预修课 可空"
    text programme_features "项目特色与培养目标 可空"
    text career_prospects "就业方向 可空"
    text non_local_limits "非本地生限制 可空"
    text contact_email "咨询邮箱 可空"
    text language_need "语言成绩是否需要 可空"
    text language_exemption "语言豁免条件 可空"
    text obtained_by "取得方式"
  }
  requirement_item_source {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text item UK "要求项"
    text source_page "来源页面"
    text source_scope "来源范围 可空"
    text quote "引文 可空"
    date verified_at "核实日期 可空"
    text verified_by "核实方式 可空"
  }
  pending_requirement_item {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text item UK "要求项"
    text reason "待核对原因"
    text cause "原因类别"
    text source_page "来源页面 可空"
    timestamptz found_at "发现时间"
  }
  requirement_material {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text material UK "材料"
    text category "类别"
    integer copies "份数 可空"
    text necessity "是否必交 可空"
    text note "说明 可空"
  }
  application_round {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text round_name UK "批次名称"
    text applicant_scope "适用申请人 可空"
    date opens_on "开放日期 可空"
    date closes_on "截止日期 可空"
    date results_on "结果公布日期 可空"
    text rolling "滚动录取 可空"
  }
  min_condition_item {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text score_item UK "成绩项"
    numeric min_value "最低值"
  }
  language_score_requirement {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text exam UK "考试"
    text min_score "最低分"
    text validity "成绩有效期 可空"
    text not_accepted "不接受的形式 可空"
  }
  document_requirement {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text document_name UK "文书名称"
    text necessity "是否必交 可空"
    text points "写作要点 可空"
    text length_limit "篇幅 可空"
    text format "文件格式 可空"
    text submission "提交方式 可空"
  }
  manual_correction {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text corrected_item UK "修正的要求项"
    text corrected_value "修正值"
    text source "来源"
    timestamptz corrected_at UK "修正时间"
    uuid corrected_by_id FK "修正人"
  }
  requirement_conflict {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text item UK "要求项"
    timestamptz found_at UK "发现时间"
    text official_value "官网值"
    text manual_value "手动修正值"
    text sources_and_times "来源与时间"
    text human_confirmation "人工确认 可空"
  }
  requirement_change {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text item UK "要求项"
    text old_value "旧值"
    text new_value "新值"
    timestamptz synced_at UK "同步时间"
  }
  app_user {
    uuid id PK
    text login UK "登录名"
    text[] roles "角色，可以有多个"
  }
```

### 学生与背景事实

```mermaid
erDiagram
  app_user ||--o{ student : "负责顾问"
  student ||--o{ background_source_text : "包含"
  stored_file |o--o{ background_source_text : "原始文件"
  student ||--o{ background_fact : "包含"
  background_fact ||--o{ background_fact_correction : "包含"
  background_fact ||--o{ background_fact__background_source_text : "背景事实"
  background_source_text ||--o{ background_fact__background_source_text : "背景原文"
  app_user {
    uuid id PK
    text login UK "登录名"
    text[] roles "角色，可以有多个"
  }
  student {
    uuid id PK
    text name UK "姓名"
    text distinction UK "区分说明"
    date created_on "建档日期"
    text study_status "学业状态"
    text applicant_type "学生身份"
    text surname_en "英文姓 可空"
    text given_name_en "英文名 可空"
    uuid responsible_consultant_id FK,UK "负责顾问"
    timestamptz archived_at "归档时间 可空"
    text archive_mode "归档方式 可空"
    text status "状态"
  }
  background_source_text {
    uuid id PK
    uuid student_id FK,UK "包含"
    timestamptz pasted_at UK "粘贴时间"
    text text "原文"
    text source "来源"
    uuid file_id FK "原始文件 可空"
  }
  background_fact {
    uuid id PK
    uuid student_id FK,UK "包含"
    text fact_no UK "编号"
    text category "类别"
    text score_type "成绩类型 可空"
    text content "内容"
    text score_item "成绩项 可空"
    numeric score "分值 可空"
    date test_date "考试日期 可空"
    date report_issue_date "签发日期 可空"
    text report_number "成绩单编号 可空"
    text test_module "考试类别 可空"
    text source "来源"
    text provenance "出处 可空"
  }
  background_fact_correction {
    uuid id PK
    uuid background_fact_id FK,UK "包含"
    timestamptz corrected_at UK "更正时间"
    text old_content "旧内容 可空"
    text new_content "新内容"
  }
  background_fact__background_source_text {
    uuid background_fact_id PK,FK "背景事实"
    uuid background_source_text_id PK,FK "背景原文"
  }
  stored_file {
    uuid id PK
    text path "数据盘路径"
    text sha256 "哈希"
  }
```

### 申请、申请材料清单与 PS

```mermaid
erDiagram
  program_requirement ||--o{ requirement_material : "包含"
  program_requirement ||--o{ application_round : "包含"
  student ||--o{ application : "属于"
  program_requirement ||--o{ application : "适用"
  application_round |o--o{ application : "目标批次"
  application ||--o{ application_submit_correction : "包含"
  application ||--o| material_checklist : "包含"
  material_checklist ||--o{ checklist_item : "包含"
  ps_version |o--o{ checklist_item : "最终版本"
  application ||--o| ps_document : "用于"
  ps_document ||--o{ ps_version : "包含"
  stored_file |o--o{ ps_version : "原始文件"
  ps_version ||--o{ ps_answer : "包含"
  ps_version ||--o| fact_ps_over_limit : "PS 版本"
  student {
    uuid id PK
    text name UK "姓名"
    text distinction UK "区分说明"
    date created_on "建档日期"
    text study_status "学业状态"
    text applicant_type "学生身份"
    text surname_en "英文姓 可空"
    text given_name_en "英文名 可空"
    uuid responsible_consultant_id FK,UK "负责顾问"
    timestamptz archived_at "归档时间 可空"
    text archive_mode "归档方式 可空"
    text status "状态"
  }
  program_requirement {
    uuid id PK
    uuid program_id FK,UK "包含"
    text season UK "申请季"
    text stream FK,UK "分支"
    text min_requirements "最低申请条件 可空"
    text general_requirements "全校一般入学要求 可空"
    text language_requirement "语言要求 可空"
    text ps_points "PS 写作要点 可空"
    text ps_answer_mode "PS 作答方式 可空"
    integer ps_point_word_limit "每个回答的词数上限 可空"
    text ps_submission "PS 提交方式"
    text ps_extra "PS 附带要求 可空"
    text curriculum "课程 可空"
    integer ps_word_limit "PS 词数上限 可空"
    integer ps_char_limit "PS 字符数上限 可空"
    text ps_limit_certainty "PS 长度要求确定程度 可空"
    text study_mode "学制与修读方式 可空"
    text teaching_language "授课语言 可空"
    text credits "学分 可空"
    text tuition_fee "学费 可空"
    text application_fee "申请费 可空"
    text admission_deposit "留位费 可空"
    text scholarships "奖学金 可空"
    text interview "面试 可空"
    text pre_entry_courses "预修课 可空"
    text programme_features "项目特色与培养目标 可空"
    text career_prospects "就业方向 可空"
    text non_local_limits "非本地生限制 可空"
    text contact_email "咨询邮箱 可空"
    text language_need "语言成绩是否需要 可空"
    text language_exemption "语言豁免条件 可空"
    text obtained_by "取得方式"
  }
  requirement_material {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text material UK "材料"
    text category "类别"
    integer copies "份数 可空"
    text necessity "是否必交 可空"
    text note "说明 可空"
  }
  application_round {
    uuid id PK
    uuid program_requirement_id FK,UK "包含"
    text round_name UK "批次名称"
    text applicant_scope "适用申请人 可空"
    date opens_on "开放日期 可空"
    date closes_on "截止日期 可空"
    date results_on "结果公布日期 可空"
    text rolling "滚动录取 可空"
  }
  application {
    uuid id PK
    uuid student_id FK,UK "属于"
    uuid program_id FK,UK "申请项目"
    uuid program_requirement_id FK "适用"
    uuid target_round_id FK "目标批次 可空"
    text season FK,UK "申请季"
    text selected_stream FK "所选分支 可空"
    date still_apply_confirmed_on "客户确认仍申请 可空"
    text ineligible_reason "未达标原因 可空"
    text other_materials_final "其他材料已定稿 可空"
    timestamptz changes_seen_until "要求变化已知悉到 可空"
    text result "申请结果 可空"
    text status "状态"
  }
  application_submit_correction {
    uuid id PK
    uuid application_id FK,UK "包含"
    timestamptz corrected_at UK "改正时间"
    text reason "原因"
  }
  material_checklist {
    uuid id PK
    uuid application_id FK,UK "包含"
  }
  checklist_item {
    uuid id PK
    uuid material_checklist_id FK,UK "包含"
    uuid final_version_id FK "最终版本 可空"
    text material UK "材料"
    text kind "清单项类型"
    date confirmed_on "确认日期 可空"
  }
  ps_document {
    uuid id PK
    uuid application_id FK,UK "用于"
  }
  ps_version {
    uuid id PK
    uuid ps_document_id FK,UK "包含"
    integer version_no UK "版本号"
    text language "语言"
    text origin "来源"
    text body "正文"
    uuid source_file_id FK "原始文件 可空"
    integer word_count "词数"
    integer char_count "字符数"
    date student_reviewed_on "学生核对确认 可空"
    timestamptz submitted_for_review_at "交顾问确认时间 可空"
    text delivery_notes "交付说明 可空"
    text status "状态"
  }
  ps_answer {
    uuid id PK
    uuid ps_version_id FK,UK "包含"
    integer seq UK "序号"
    text answer_text "回答正文"
    integer word_count "词数"
  }
  fact_ps_over_limit {
    uuid id PK
    uuid ps_version_id FK,UK "PS 版本"
    text value "取值编号"
    jsonb basis "依据：检查时的上限与计数"
    timestamptz computed_at "计算时间"
    text model_version "模型版本"
  }
  stored_file {
    uuid id PK
    text path "数据盘路径"
    text sha256 "哈希"
  }
```

## 表明细

### `school`

对应：obj.apply.school

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `school_name` | text | 否 |  | 学校名称 |
| `school_en` | text | 是 |  | 学校英文名称 |
| `short_names` | text[] | 是 |  | 学校简称 |
| `region` | text | 否 |  | 国家或地区 |

- 唯一：`(school_name)`

### `school_source_policy`

对应：obj.apply.school_source_policy

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `school_id` | uuid | 否 | FK → school.id ON DELETE CASCADE | rel.apply.school_has_source_policy |
| `priority` | text | 否 |  | 来源优先规则 |
| `common_pages` | text[] | 否 |  | 学校公共页面 |

- 唯一：`(school_id)`

### `program`

对应：obj.apply.program

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `school_id` | uuid | 否 | FK → school.id ON DELETE RESTRICT | rel.apply.program_of_school |
| `program_name` | text | 否 |  | 项目名称 |
| `program_name_en` | text | 是 |  | 项目英文名称 |
| `program_page` | text[] | 否 |  | 官网页面集合 |
| `programme_code` | text | 是 |  | 项目代码 |
| `offering_unit` | text | 是 |  | 开设学院 |

- 唯一：`(school_id, program_name)`

### `program_requirement`

对应：obj.apply.program_requirement

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_id` | uuid | 否 | FK → program.id ON DELETE CASCADE | rel.apply.program_has_requirements |
| `season` | text | 否 |  | 申请季 |
| `stream` | text | 否 |  | 分支 |
| `min_requirements` | text | 是 |  | 最低申请条件 |
| `general_requirements` | text | 是 |  | 全校一般入学要求 |
| `language_requirement` | text | 是 |  | 语言要求 |
| `ps_points` | text | 是 |  | PS 写作要点 |
| `ps_answer_mode` | text | 是 | CHECK (ps_answer_mode IN ('single', 'per_point')) | PS 作答方式 |
| `ps_point_word_limit` | integer | 是 |  | 每个回答的词数上限 |
| `ps_submission` | text | 否 | CHECK (ps_submission IN ('fill_in', 'upload', 'unspecified')) | PS 提交方式 |
| `ps_extra` | text | 是 |  | PS 附带要求 |
| `curriculum` | text | 是 |  | 课程 |
| `ps_word_limit` | integer | 是 |  | PS 词数上限 |
| `ps_char_limit` | integer | 是 |  | PS 字符数上限 |
| `ps_limit_certainty` | text | 是 | CHECK (ps_limit_certainty IN ('found', 'not_found', 'officially_unlimited', 'not_queried')) | PS 长度要求确定程度 |
| `study_mode` | text | 是 |  | 学制与修读方式 |
| `teaching_language` | text | 是 |  | 授课语言 |
| `credits` | text | 是 |  | 学分 |
| `tuition_fee` | text | 是 |  | 学费 |
| `application_fee` | text | 是 |  | 申请费 |
| `admission_deposit` | text | 是 |  | 留位费 |
| `scholarships` | text | 是 |  | 奖学金 |
| `interview` | text | 是 |  | 面试 |
| `pre_entry_courses` | text | 是 |  | 预修课 |
| `programme_features` | text | 是 |  | 项目特色与培养目标 |
| `career_prospects` | text | 是 |  | 就业方向 |
| `non_local_limits` | text | 是 |  | 非本地生限制 |
| `contact_email` | text | 是 |  | 咨询邮箱 |
| `language_need` | text | 是 | CHECK (language_need IN ('required', 'not_required')) | 语言成绩是否需要 |
| `language_exemption` | text | 是 |  | 语言豁免条件 |
| `obtained_by` | text | 否 | CHECK (obtained_by IN ('rule_parsed', 'ai_unverified', 'ai_verified')) | 取得方式 |

- 唯一：`(program_id, season, stream)`
- 唯一：`(id, program_id, season, stream)`
- 复合外键：`(program_id, stream)` → `program_stream (program_id, stream)`：分支必须是该项目的分支选项之一
- 索引：`(program_id) WHERE obtained_by = 'ai_unverified'  -- 复核列表`

### `application_round`

对应：obj.apply.application_round

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_rounds |
| `round_name` | text | 否 |  | 批次名称 |
| `applicant_scope` | text | 是 | CHECK (applicant_scope IN ('local', 'non_local')) | 适用申请人 |
| `opens_on` | date | 是 |  | 开放日期 |
| `closes_on` | date | 是 |  | 截止日期 |
| `results_on` | date | 是 |  | 结果公布日期 |
| `rolling` | text | 是 | CHECK (rolling IN ('yes', 'no')) | 滚动录取 |

- 唯一：`(program_requirement_id, round_name)`
- 唯一：`(id, program_requirement_id)`

### `min_condition_item`

对应：obj.apply.min_condition_item

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_min_conditions |
| `score_item` | text | 否 |  | 成绩项 |
| `min_value` | numeric | 否 |  | 最低值 |

- 唯一：`(program_requirement_id, score_item)`

### `language_score_requirement`

对应：obj.apply.language_score_requirement

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_language_scores |
| `exam` | text | 否 |  | 考试 |
| `min_score` | text | 否 |  | 最低分 |
| `validity` | text | 是 |  | 成绩有效期 |
| `not_accepted` | text | 是 |  | 不接受的形式 |

- 唯一：`(program_requirement_id, exam)`

### `document_requirement`

对应：obj.apply.document_requirement

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_documents |
| `document_name` | text | 否 |  | 文书名称 |
| `necessity` | text | 是 | CHECK (necessity IN ('required', 'optional')) | 是否必交 |
| `points` | text | 是 |  | 写作要点 |
| `length_limit` | text | 是 |  | 篇幅 |
| `format` | text | 是 |  | 文件格式 |
| `submission` | text | 是 |  | 提交方式 |

- 唯一：`(program_requirement_id, document_name)`

### `requirement_material`

对应：obj.apply.requirement_material

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_materials |
| `material` | text | 否 |  | 材料 |
| `category` | text | 否 | CHECK (category IN ('ps', 'document', 'other')) | 类别 |
| `copies` | integer | 是 |  | 份数 |
| `necessity` | text | 是 | CHECK (necessity IN ('required', 'optional')) | 是否必交 |
| `note` | text | 是 |  | 说明 |

- 唯一：`(program_requirement_id, material)`

### `requirement_item_source`

对应：obj.apply.requirement_item_source

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_item_sources |
| `item` | text | 否 |  | 要求项 |
| `source_page` | text | 否 |  | 来源页面 |
| `source_scope` | text | 是 | CHECK (source_scope IN ('programme', 'school')) | 来源范围 |
| `quote` | text | 是 |  | 引文 |
| `verified_at` | date | 是 |  | 核实日期 |
| `verified_by` | text | 是 | CHECK (verified_by IN ('rule_parsed', 'consultant')) | 核实方式 |

- 唯一：`(program_requirement_id, item)`

### `pending_requirement_item`

对应：obj.apply.pending_requirement_item

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_pending_items |
| `item` | text | 否 |  | 要求项 |
| `reason` | text | 否 |  | 待核对原因 |
| `cause` | text | 否 | CHECK (cause IN ('unreadable', 'unclear', 'not_modeled')) | 原因类别 |
| `source_page` | text | 是 |  | 来源页面 |
| `found_at` | timestamptz | 否 |  | 发现时间 |

- 唯一：`(program_requirement_id, item)`

### `manual_correction`

对应：obj.apply.manual_correction

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_corrections |
| `corrected_item` | text | 否 |  | 修正的要求项 |
| `corrected_value` | text | 否 |  | 修正值 |
| `source` | text | 否 | CHECK (source IN ('online_application')) | 来源 |
| `corrected_at` | timestamptz | 否 |  | 修正时间 |
| `corrected_by_id` | uuid | 否 | FK → app_user.id ON DELETE RESTRICT | 修正人 |

- 唯一：`(program_requirement_id, corrected_item, corrected_at)`
- 索引：`(corrected_by_id)`

### `requirement_conflict`

对应：obj.apply.requirement_conflict

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_conflicts |
| `item` | text | 否 |  | 要求项 |
| `found_at` | timestamptz | 否 |  | 发现时间 |
| `official_value` | text | 否 |  | 官网值 |
| `manual_value` | text | 否 |  | 手动修正值 |
| `sources_and_times` | text | 否 |  | 来源与时间 |
| `human_confirmation` | text | 是 |  | 人工确认 |

- 唯一：`(program_requirement_id, item, found_at)`

### `requirement_change`

对应：obj.apply.requirement_change

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE CASCADE | rel.apply.requirement_has_changes |
| `item` | text | 否 |  | 要求项 |
| `old_value` | text | 否 |  | 旧值 |
| `new_value` | text | 否 |  | 新值 |
| `synced_at` | timestamptz | 否 |  | 同步时间 |

- 唯一：`(program_requirement_id, item, synced_at)`

### `student`

对应：obj.apply.student

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `name` | text | 否 |  | 姓名 |
| `distinction` | text | 否 |  | 区分说明 |
| `created_on` | date | 否 |  | 建档日期 |
| `study_status` | text | 否 | CHECK (study_status IN ('undergraduate', 'graduated')) | 学业状态 |
| `applicant_type` | text | 否 | CHECK (applicant_type IN ('local', 'non_local')) | 学生身份 |
| `surname_en` | text | 是 |  | 英文姓 |
| `given_name_en` | text | 是 |  | 英文名 |
| `responsible_consultant_id` | uuid | 否 | FK → app_user.id ON DELETE RESTRICT | 负责顾问 |
| `archived_at` | timestamptz | 是 |  | 归档时间 |
| `archive_mode` | text | 是 | CHECK (archive_mode IN ('manual', 'automatic')) | 归档方式 |
| `status` | text | 否 | CHECK (status IN ('in_service', 'archived')) | 状态 |

- 唯一：`(responsible_consultant_id, name, distinction)`

### `background_source_text`

对应：obj.apply.background_source_text

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `student_id` | uuid | 否 | FK → student.id ON DELETE CASCADE | rel.apply.student_has_source_texts |
| `pasted_at` | timestamptz | 否 |  | 粘贴时间 |
| `text` | text | 否 |  | 原文 |
| `source` | text | 否 | CHECK (source IN ('student_file', 'student_verbal')) | 来源 |
| `file_id` | uuid | 是 | FK → stored_file.id ON DELETE RESTRICT | 原始文件 |

- 唯一：`(student_id, pasted_at)`
- 索引：`(file_id)`

### `background_fact`

对应：obj.apply.background_fact

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `student_id` | uuid | 否 | FK → student.id ON DELETE CASCADE | rel.apply.student_has_facts |
| `fact_no` | text | 否 |  | 编号 |
| `category` | text | 否 | CHECK (category IN ('experience', 'grade', 'award_skill', 'interest_motivation')) | 类别 |
| `score_type` | text | 是 | CHECK (score_type IN ('gpa', 'language_score', 'standardized_test')) | 成绩类型 |
| `content` | text | 否 |  | 内容 |
| `score_item` | text | 是 |  | 成绩项 |
| `score` | numeric | 是 |  | 分值 |
| `test_date` | date | 是 |  | 考试日期 |
| `report_issue_date` | date | 是 |  | 签发日期 |
| `report_number` | text | 是 |  | 成绩单编号 |
| `test_module` | text | 是 | CHECK (test_module IN ('academic', 'general_training')) | 考试类别 |
| `source` | text | 否 | CHECK (source IN ('student_file', 'student_verbal')) | 来源 |
| `provenance` | text | 是 |  | 出处 |

- 唯一：`(student_id, fact_no)`

### `background_fact_correction`

对应：obj.apply.background_fact_correction

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `background_fact_id` | uuid | 否 | FK → background_fact.id ON DELETE CASCADE | rel.apply.fact_has_corrections |
| `corrected_at` | timestamptz | 否 |  | 更正时间 |
| `old_content` | text | 是 |  | 旧内容 |
| `new_content` | text | 否 |  | 新内容 |

- 唯一：`(background_fact_id, corrected_at)`

### `application`

对应：obj.apply.application

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `student_id` | uuid | 否 | FK → student.id ON DELETE RESTRICT | rel.apply.application_of_student |
| `program_id` | uuid | 否 | FK → program.id ON DELETE RESTRICT | 申请项目（申请的身份，Q-202） |
| `program_requirement_id` | uuid | 否 | FK → program_requirement.id ON DELETE RESTRICT | rel.apply.application_uses_requirement |
| `target_round_id` | uuid | 是 | FK → application_round.id ON DELETE RESTRICT | rel.apply.application_targets_round |
| `season` | text | 否 |  | 申请季（申请的身份，Q-202） |
| `selected_stream` | text | 是 |  | 所选分支 |
| `still_apply_confirmed_on` | date | 是 |  | 客户确认仍申请 |
| `ineligible_reason` | text | 是 |  | 未达标原因 |
| `other_materials_final` | text | 是 | CHECK (other_materials_final IN ('yes', 'no')) | 其他材料已定稿 |
| `changes_seen_until` | timestamptz | 是 |  | 要求变化已知悉到 |
| `result` | text | 是 | CHECK (result IN ('admitted', 'rejected')) | 申请结果 |
| `status` | text | 否 | CHECK (status IN ('preparing', 'submitted', 'abandoned')) | 状态 |

- 唯一：`(student_id, program_id, season)`
- 复合外键：`(program_requirement_id, program_id, season, selected_stream)` → `program_requirement (id, program_id, season, stream)`：适用的要求与项目、申请季、所选分支一致；一个项目只选一个分支
- 复合外键：`(target_round_id, program_requirement_id)` → `application_round (id, program_requirement_id)`：目标批次属于该申请适用的要求
- 索引：`(program_id)`
- 索引：`(program_requirement_id)`
- 索引：`(target_round_id)`
- 索引：`(status)`

### `application_submit_correction`

对应：obj.apply.application_submit_correction

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `application_id` | uuid | 否 | FK → application.id ON DELETE CASCADE | rel.apply.application_has_submit_corrections |
| `corrected_at` | timestamptz | 否 |  | 改正时间 |
| `reason` | text | 否 |  | 原因 |

- 唯一：`(application_id, corrected_at)`

### `material_checklist`

对应：obj.apply.material_checklist

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `application_id` | uuid | 否 | FK → application.id ON DELETE CASCADE | rel.apply.application_has_checklist |

- 唯一：`(application_id)`

### `checklist_item`

对应：obj.apply.checklist_item

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `material_checklist_id` | uuid | 否 | FK → material_checklist.id ON DELETE CASCADE | rel.apply.checklist_has_items |
| `final_version_id` | uuid | 是 | FK → ps_version.id ON DELETE RESTRICT | rel.apply.item_refers_version |
| `material` | text | 否 |  | 材料 |
| `kind` | text | 否 | CHECK (kind IN ('ps', 'branch', 'other')) | 清单项类型 |
| `confirmed_on` | date | 是 |  | 确认日期 |

- 唯一：`(material_checklist_id, material)`
- 索引：`(final_version_id)`

### `ps_document`

对应：obj.apply.ps_document

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `application_id` | uuid | 否 | FK → application.id ON DELETE RESTRICT | rel.apply.application_has_ps |

- 唯一：`(application_id)`

### `ps_version`

对应：obj.apply.ps_version

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `ps_document_id` | uuid | 否 | FK → ps_document.id ON DELETE CASCADE | rel.apply.document_has_versions |
| `version_no` | integer | 否 |  | 版本号 |
| `language` | text | 否 | CHECK (language IN ('zh', 'en')) | 语言 |
| `origin` | text | 否 | CHECK (origin IN ('ai_draft', 'feedback_revision', 'student_edit', 'manual_upload')) | 来源 |
| `body` | text | 否 |  | 正文 |
| `source_file_id` | uuid | 是 | FK → stored_file.id ON DELETE RESTRICT | 原始文件 |
| `word_count` | integer | 否 |  | 词数 |
| `char_count` | integer | 否 |  | 字符数 |
| `student_reviewed_on` | date | 是 |  | 学生核对确认 |
| `submitted_for_review_at` | timestamptz | 是 |  | 交顾问确认时间 |
| `delivery_notes` | text | 是 |  | 交付说明 |
| `status` | text | 否 | CHECK (status IN ('pending_check', 'check_passed', 'check_failed', 'student_final_confirmed')) | 状态 |

- 唯一：`(ps_document_id, version_no)`
- 索引：`(source_file_id)`

### `ps_answer`

对应：obj.apply.ps_answer

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `ps_version_id` | uuid | 否 | FK → ps_version.id ON DELETE CASCADE | rel.apply.version_has_answers |
| `seq` | integer | 否 |  | 序号 |
| `answer_text` | text | 否 |  | 回答正文 |
| `word_count` | integer | 否 |  | 词数 |

- 唯一：`(ps_version_id, seq)`

### `program_stream`

对应：obj.apply.program 分支选项

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `program_id` | uuid | 否 | FK → program.id ON DELETE CASCADE | 申请项目 |
| `stream` | text | 否 |  | 分支；没有分支的项目记一行空字符串，作为唯一的默认分支 |

- 唯一：`(program_id, stream)`

### `fact_ps_over_limit`

对应：fact.apply.ps_over_limit（留存）

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK |  |
| `ps_version_id` | uuid | 否 | FK → ps_version.id ON DELETE CASCADE | PS 版本 |
| `value` | text | 否 | CHECK (value IN ('yes', 'no', 'undetermined')) | 取值编号 |
| `basis` | jsonb | 否 |  | 依据：检查时的上限与计数 |
| `computed_at` | timestamptz | 否 |  | 计算时间 |
| `model_version` | text | 否 |  | 模型版本 |

- 唯一：`(ps_version_id)`

### `background_fact__background_source_text`

对应：rel.apply.fact_from_source_text

| 列 | 类型 | 可空 | 约束 | 说明 |
|---|---|---|---|---|
| `background_fact_id` | uuid | 否 | FK → background_fact.id ON DELETE CASCADE | 背景事实 |
| `background_source_text_id` | uuid | 否 | FK → background_source_text.id ON DELETE CASCADE | 背景原文 |

- 主键：`(background_fact_id, background_source_text_id)`
- 索引：`(background_source_text_id)`

## 入口检查的跨表一致性

复合外键做不到的，由业务活动入口检查：

- `checklist_item.final_version_id`：PS 一项必须有最终版本，且属于同一申请的 PS 稿件（跨申请材料清单、申请、PS 稿件三张表，Q-241）

## 发布 1 不建表的对象

所属功能不在发布 1：
- PS 编写标准（`obj.apply.ps_writing_standard`）
- 追问清单（`obj.apply.followup_list`）
- 客户材料（`obj.apply.client_material`）
- 项目建议（`obj.apply.program_recommendation`）
- 申请进展（`obj.apply.application_progress`）
- 检查意见（`obj.apply.check_comment`）
- 其他文书（`obj.apply.other_document`）
- 语言准备跟进（`obj.apply.language_followup`）
- 变化（`obj.apply.change`）
- 提醒（`obj.apply.reminder`）
