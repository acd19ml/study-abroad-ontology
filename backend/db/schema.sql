-- A 类，按设计编写（ADR 0003 第 1 节）：编码 agent 按实现设计（docs/design/implementation.md）第 1 节的数据库映射手写。
-- 模型：model/contexts/apply/objects.yaml。范围：切片 2 第一步的 PS 链（Q-157）。
-- 表名取对象 ID 的名称部分；列名取成员编号；枚举和状态存取值编号。
-- 标识的组成部分是记录属性或关系（Q-158），标识即唯一约束。
-- 写法兼容 SQLite 与 PostgreSQL。

-- 每张对象表的公共列：id, created_at, updated_at, updated_by, row_version, model_version

CREATE TABLE program (
  id TEXT PRIMARY KEY,
  school TEXT NOT NULL,          -- 标识：学校
  program_name TEXT NOT NULL,    -- 标识：项目名称
  school_en TEXT,                      -- 学校英文名称（Q-161）
  program_name_en TEXT,                -- 项目英文名称（Q-161）
  streams TEXT,                        -- 分支选项（JSON 列表）
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (school, program_name)
);

CREATE TABLE program_requirement (
  id TEXT PRIMARY KEY,
  program_id TEXT NOT NULL REFERENCES program(id) ON DELETE CASCADE,  -- 组合：program_has_requirements
  season TEXT NOT NULL,          -- 标识：申请季
  stream TEXT NOT NULL DEFAULT '', -- 标识：分支（没有分支为空）
  deadline TEXT,
  min_requirements TEXT,
  language_requirement TEXT,
  ps_points TEXT,                      -- PS 写作要点（JSON 列表，保留顺序）
  ps_answer_mode TEXT CHECK (ps_answer_mode IN ('single','per_point')),
  ps_point_word_limit INTEGER,
  ps_submission TEXT CHECK (ps_submission IN ('fill_in','upload','unspecified')),
  ps_extra TEXT,
  curriculum TEXT,
  required_materials TEXT,
  ps_word_limit INTEGER,
  ps_char_limit INTEGER,
  ps_limit_certainty TEXT CHECK (ps_limit_certainty IN ('found','not_found','officially_unlimited','not_queried')),
  source_page TEXT,
  verified_at TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (program_id, season, stream)
);

CREATE TABLE ps_writing_standard (
  id TEXT PRIMARY KEY,
  version TEXT NOT NULL UNIQUE,  -- 标识：版本
  content TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL
);

CREATE TABLE student (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,            -- 标识：学生
  study_status TEXT CHECK (study_status IN ('undergraduate','graduated')),
  responsible_consultant TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL
);

CREATE TABLE background_fact (
  id TEXT PRIMARY KEY,
  student_id TEXT NOT NULL REFERENCES student(id) ON DELETE CASCADE,  -- 组合：student_has_facts
  fact_no TEXT NOT NULL,              -- 标识：编号
  category TEXT CHECK (category IN ('experience','grade','language_score','other')),
  content TEXT,
  score_item TEXT,
  score REAL,
  source TEXT CHECK (source IN ('student_file','student_verbal')),
  corrections TEXT,                    -- 更正记录（JSON 列表）
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (student_id, fact_no)
);

CREATE TABLE application (
  id TEXT PRIMARY KEY,
  student_id TEXT NOT NULL REFERENCES student(id),                         -- 引用：application_of_student
  program_requirement_id TEXT NOT NULL REFERENCES program_requirement(id), -- 引用：application_uses_requirement
  status TEXT NOT NULL CHECK (status IN ('preparing','ready_to_submit','submitted','abandoned')),
  selected_stream TEXT,
  still_apply_confirmed_on TEXT,
  ineligible_reason TEXT,
  other_materials_final TEXT CHECK (other_materials_final IN ('yes','no')),
  status_before_abandon TEXT CHECK (status_before_abandon IN ('preparing','ready_to_submit')),
  result TEXT CHECK (result IN ('admitted','rejected')),
  progress TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (student_id, program_requirement_id)
);

CREATE TABLE ps_document (
  id TEXT PRIMARY KEY,
  application_id TEXT NOT NULL UNIQUE REFERENCES application(id),  -- 引用：application_has_ps；标识：申请
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL
);

CREATE TABLE ps_version (
  id TEXT PRIMARY KEY,
  ps_document_id TEXT NOT NULL REFERENCES ps_document(id) ON DELETE CASCADE,  -- 组合：document_has_versions
  version_no INTEGER NOT NULL,   -- 标识：版本号
  status TEXT NOT NULL CHECK (status IN ('pending_check','check_passed','check_failed','student_final_confirmed')),
  language TEXT CHECK (language IN ('zh','en')),
  origin TEXT CHECK (origin IN ('ai_draft','feedback_revision','student_edit')),
  body TEXT,
  source_file TEXT,
  word_count INTEGER,
  char_count INTEGER,
  student_reviewed_on TEXT,
  submitted_for_review_at TEXT,     -- 交顾问确认时间（Q-160）
  delivery_notes TEXT,
  ps_writing_standard_id TEXT REFERENCES ps_writing_standard(id),  -- 引用：version_uses_standard
  reviewed_ps_id TEXT REFERENCES ps_version(id),                    -- 引用：version_refers_reviewed_ps
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (ps_document_id, version_no)
);

-- 引用关系 version_cites_facts 是一对多，用关联表承载
CREATE TABLE ps_version__background_fact (
  ps_version_id TEXT NOT NULL REFERENCES ps_version(id) ON DELETE CASCADE,
  background_fact_id TEXT NOT NULL REFERENCES background_fact(id),
  PRIMARY KEY (ps_version_id, background_fact_id)
);

CREATE TABLE ps_answer (
  id TEXT PRIMARY KEY,
  ps_version_id TEXT NOT NULL REFERENCES ps_version(id) ON DELETE CASCADE,  -- 组合：version_has_answers
  seq INTEGER NOT NULL,
  word_count INTEGER,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (ps_version_id, seq)
);

CREATE TABLE check_comment (
  id TEXT PRIMARY KEY,
  ps_version_id TEXT NOT NULL REFERENCES ps_version(id) ON DELETE CASCADE,  -- 组合：version_has_comments
  seq INTEGER NOT NULL,
  text TEXT,
  quote TEXT,
  basis TEXT,
  category TEXT CHECK (category IN ('bottom_line','to_confirm','quality')),
  origin TEXT CHECK (origin IN ('ai','consultant')),
  handling TEXT CHECK (handling IN ('agreed','rejected')),
  reject_reason TEXT CHECK (reject_reason IN ('fact_unrecorded','wrong_judgment','student_insists','other')),
  wording TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL,
  row_version INTEGER NOT NULL DEFAULT 1, model_version TEXT NOT NULL,
  UNIQUE (ps_version_id, seq)
);

-- 留存的业务事实（retained: true）
CREATE TABLE fact_ps_over_limit (
  ps_version_id TEXT NOT NULL REFERENCES ps_version(id) ON DELETE CASCADE,
  value TEXT NOT NULL CHECK (value IN ('yes','no','undetermined')),
  basis TEXT NOT NULL,                 -- 依据（JSON：参与计算的成员取值）
  computed_at TEXT NOT NULL,
  model_version TEXT NOT NULL,
  PRIMARY KEY (ps_version_id, computed_at)
);

CREATE TABLE event (
  id TEXT PRIMARY KEY,
  event_type TEXT NOT NULL,            -- 事件 ID 的名称部分
  object_id TEXT NOT NULL,
  payload TEXT NOT NULL,               -- JSON
  occurred_at TEXT NOT NULL,
  model_version TEXT NOT NULL
);

-- 运行记录（docs/design/architecture.md 第 3 节）：每次业务活动一条
CREATE TABLE run_record (
  id TEXT PRIMARY KEY,
  activity TEXT NOT NULL,              -- 活动 ID 的名称部分
  actor TEXT NOT NULL,                 -- 角色名称部分:用户
  idempotency_key TEXT UNIQUE,
  object_id TEXT,
  outcome TEXT NOT NULL,               -- ok / rejected / failed
  violated TEXT,                       -- 违反的规则 ID
  written TEXT,                        -- 写入的成员编号（JSON 列表）
  transition TEXT,                     -- 状态转换（from→to）
  events TEXT,                         -- 产生的事件 ID（JSON 列表）
  receipt TEXT,                        -- 回执（JSON），幂等重放时原样返回
  started_at TEXT NOT NULL,
  seconds REAL,
  model_version TEXT NOT NULL
);
