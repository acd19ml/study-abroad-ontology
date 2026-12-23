-- 0001 初始结构（发布 1）。按 docs/design/generated/data-tables.md 与实现设计第 1 节转写；改动走 model/migrations/ 的迁移声明。
-- 通用列（实现设计 1.5）：created_at、updated_at、updated_by（执行者，系统执行时为空）、row_version（乐观锁）、model_version。

-- 模型之外的表（实现设计 1.3）：业务表引用的账号与文件。其余平台表由各自工单的迁移加入。
CREATE TABLE IF NOT EXISTS app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  login text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  role text NOT NULL CHECK (role IN ('consultant', 'operator')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS stored_file (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  path text NOT NULL,
  file_name text NOT NULL,
  content_type text NOT NULL,
  size_bytes bigint NOT NULL,
  sha256 text NOT NULL,
  uploaded_by uuid NOT NULL REFERENCES app_user (id) ON DELETE RESTRICT,
  parse_status text NOT NULL DEFAULT 'pending' CHECK (parse_status IN ('pending', 'parsed', 'failed')),
  parsed_by_step text,
  parsed_text text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- obj.apply.school
CREATE TABLE IF NOT EXISTS school (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  school_name text NOT NULL,
  school_en text,
  region text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (school_name)
);

-- obj.apply.school_source_policy
CREATE TABLE IF NOT EXISTS school_source_policy (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  school_id uuid NOT NULL REFERENCES school (id) ON DELETE CASCADE,
  priority text NOT NULL,
  common_pages text[] NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (school_id)
);

-- obj.apply.program
CREATE TABLE IF NOT EXISTS program (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  school_id uuid NOT NULL REFERENCES school (id) ON DELETE RESTRICT,
  program_name text NOT NULL,
  program_name_en text,
  program_page text[] NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (school_id, program_name)
);

-- obj.apply.student
CREATE TABLE IF NOT EXISTS student (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  created_on date NOT NULL,
  study_status text NOT NULL CHECK (study_status IN ('undergraduate', 'graduated')),
  responsible_consultant_id uuid NOT NULL REFERENCES app_user (id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (name, created_on)
);

-- obj.apply.background_source_text
CREATE TABLE IF NOT EXISTS background_source_text (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id uuid NOT NULL REFERENCES student (id) ON DELETE CASCADE,
  pasted_at timestamptz NOT NULL,
  text text NOT NULL,
  source text NOT NULL CHECK (source IN ('student_file', 'student_verbal')),
  file_id uuid REFERENCES stored_file (id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (student_id, pasted_at)
);

-- obj.apply.background_fact
CREATE TABLE IF NOT EXISTS background_fact (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id uuid NOT NULL REFERENCES student (id) ON DELETE CASCADE,
  fact_no text NOT NULL,
  category text NOT NULL CHECK (category IN ('experience', 'grade', 'award_skill', 'interest_motivation')),
  score_type text CHECK (score_type IN ('gpa', 'language_score', 'standardized_test')),
  content text NOT NULL,
  score_item text,
  score numeric,
  test_date date,
  report_issue_date date,
  report_number text,
  test_module text CHECK (test_module IN ('academic', 'general_training')),
  source text NOT NULL CHECK (source IN ('student_file', 'student_verbal')),
  provenance text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (student_id, fact_no)
);

-- obj.apply.program 分支选项
CREATE TABLE IF NOT EXISTS program_stream (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_id uuid NOT NULL REFERENCES program (id) ON DELETE CASCADE,
  stream text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_id, stream)
);

-- obj.apply.background_fact 更正记录
CREATE TABLE IF NOT EXISTS background_fact_correction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  background_fact_id uuid NOT NULL REFERENCES background_fact (id) ON DELETE CASCADE,
  corrected_at timestamptz NOT NULL,
  old_content text,
  new_content text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (background_fact_id, corrected_at)
);

-- rel.apply.fact_from_source_text
CREATE TABLE IF NOT EXISTS background_fact__background_source_text (
  background_fact_id uuid NOT NULL REFERENCES background_fact (id) ON DELETE CASCADE,
  background_source_text_id uuid NOT NULL REFERENCES background_source_text (id) ON DELETE CASCADE,
  PRIMARY KEY (background_fact_id, background_source_text_id)
);

-- obj.apply.program_requirement
CREATE TABLE IF NOT EXISTS program_requirement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_id uuid NOT NULL REFERENCES program (id) ON DELETE CASCADE,
  season text NOT NULL,
  stream text NOT NULL,
  min_requirements text,
  language_requirement text,
  ps_points text,
  ps_answer_mode text CHECK (ps_answer_mode IN ('single', 'per_point')),
  ps_point_word_limit integer,
  ps_submission text NOT NULL CHECK (ps_submission IN ('fill_in', 'upload', 'unspecified')),
  ps_extra text,
  curriculum text,
  ps_word_limit integer,
  ps_char_limit integer,
  ps_limit_certainty text CHECK (ps_limit_certainty IN ('found', 'not_found', 'officially_unlimited', 'not_queried')),
  obtained_by text NOT NULL CHECK (obtained_by IN ('rule_parsed', 'ai_unverified', 'ai_verified')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_id, season, stream),
  UNIQUE (id, program_id, season, stream),
  FOREIGN KEY (program_id, stream) REFERENCES program_stream (program_id, stream)  -- 分支必须是该项目的分支选项之一
);

-- obj.apply.application_round
CREATE TABLE IF NOT EXISTS application_round (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  round_name text NOT NULL,
  opens_on date,
  closes_on date,
  results_on date,
  rolling text CHECK (rolling IN ('yes', 'no')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, round_name),
  UNIQUE (id, program_requirement_id)
);

-- obj.apply.min_condition_item
CREATE TABLE IF NOT EXISTS min_condition_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  score_item text NOT NULL,
  min_value numeric NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, score_item)
);

-- obj.apply.requirement_item_source
CREATE TABLE IF NOT EXISTS requirement_item_source (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  item text NOT NULL,
  source_page text NOT NULL,
  verified_at date,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, item)
);

-- obj.apply.pending_requirement_item
CREATE TABLE IF NOT EXISTS pending_requirement_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  item text NOT NULL,
  reason text NOT NULL,
  source_page text,
  found_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, item)
);

-- obj.apply.manual_correction
CREATE TABLE IF NOT EXISTS manual_correction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  corrected_item text NOT NULL,
  corrected_value text NOT NULL,
  source text NOT NULL CHECK (source IN ('online_application')),
  corrected_by_id uuid NOT NULL REFERENCES app_user (id) ON DELETE RESTRICT,
  corrected_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, corrected_item, corrected_at)
);

-- obj.apply.requirement_conflict
CREATE TABLE IF NOT EXISTS requirement_conflict (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  item text NOT NULL,
  found_at timestamptz NOT NULL,
  official_value text NOT NULL,
  manual_value text NOT NULL,
  sources_and_times text NOT NULL,
  human_confirmation text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, item, found_at)
);

-- obj.apply.requirement_change
CREATE TABLE IF NOT EXISTS requirement_change (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  item text NOT NULL,
  old_value text NOT NULL,
  new_value text NOT NULL,
  synced_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, item, synced_at)
);

-- obj.apply.application
CREATE TABLE IF NOT EXISTS application (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id uuid NOT NULL REFERENCES student (id) ON DELETE RESTRICT,
  program_id uuid NOT NULL REFERENCES program (id) ON DELETE RESTRICT,
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE RESTRICT,
  season text NOT NULL,
  selected_stream text,
  still_apply_confirmed_on date,
  ineligible_reason text,
  other_materials_final text CHECK (other_materials_final IN ('yes', 'no')),
  target_round_id uuid REFERENCES application_round (id) ON DELETE RESTRICT,
  result text CHECK (result IN ('admitted', 'rejected')),
  status text NOT NULL CHECK (status IN ('preparing', 'submitted', 'abandoned')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (student_id, program_id, season),
  FOREIGN KEY (program_requirement_id, program_id, season, selected_stream) REFERENCES program_requirement (id, program_id, season, stream),  -- 适用的要求与项目、申请季、所选分支一致；一个项目只选一个分支
  FOREIGN KEY (target_round_id, program_requirement_id) REFERENCES application_round (id, program_requirement_id)  -- 目标批次属于该申请适用的要求
);

-- obj.apply.material_checklist
CREATE TABLE IF NOT EXISTS material_checklist (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL REFERENCES application (id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (application_id)
);

-- obj.apply.ps_document
CREATE TABLE IF NOT EXISTS ps_document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL REFERENCES application (id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (application_id)
);

-- obj.apply.ps_version
CREATE TABLE IF NOT EXISTS ps_version (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ps_document_id uuid NOT NULL REFERENCES ps_document (id) ON DELETE CASCADE,
  version_no integer NOT NULL,
  language text NOT NULL CHECK (language IN ('zh', 'en')),
  origin text NOT NULL CHECK (origin IN ('ai_draft', 'feedback_revision', 'student_edit', 'manual_upload')),
  body text NOT NULL,
  source_file_id uuid REFERENCES stored_file (id) ON DELETE RESTRICT,
  word_count integer NOT NULL,
  char_count integer NOT NULL,
  student_reviewed_on date,
  submitted_for_review_at timestamptz,
  delivery_notes text,
  status text NOT NULL CHECK (status IN ('pending_check', 'check_passed', 'check_failed', 'student_final_confirmed')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (ps_document_id, version_no)
);

-- obj.apply.ps_answer
CREATE TABLE IF NOT EXISTS ps_answer (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ps_version_id uuid NOT NULL REFERENCES ps_version (id) ON DELETE CASCADE,
  seq integer NOT NULL,
  answer_text text NOT NULL,
  word_count integer NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (ps_version_id, seq)
);

-- obj.apply.program_requirement 材料要求
CREATE TABLE IF NOT EXISTS requirement_material (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  material text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, material)
);

-- obj.apply.application 递交记录改正
CREATE TABLE IF NOT EXISTS application_submit_correction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL REFERENCES application (id) ON DELETE CASCADE,
  corrected_at timestamptz NOT NULL,
  reason text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (application_id, corrected_at)
);

-- fact.apply.ps_over_limit（留存）
CREATE TABLE IF NOT EXISTS fact_ps_over_limit (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ps_version_id uuid NOT NULL REFERENCES ps_version (id) ON DELETE CASCADE,
  value text NOT NULL CHECK (value IN ('yes', 'no', 'undetermined')),
  basis jsonb NOT NULL,
  computed_at timestamptz NOT NULL,
  model_version text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  UNIQUE (ps_version_id)
);

-- obj.apply.checklist_item
CREATE TABLE IF NOT EXISTS checklist_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  material_checklist_id uuid NOT NULL REFERENCES material_checklist (id) ON DELETE CASCADE,
  requirement_material_id uuid NOT NULL REFERENCES requirement_material (id) ON DELETE RESTRICT,
  final_version_id uuid NOT NULL REFERENCES ps_version (id) ON DELETE RESTRICT,
  confirmed_on date,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (material_checklist_id, requirement_material_id)
);

-- 索引：外键列，及按查询需要另建的（data-tables.md）
CREATE INDEX IF NOT EXISTS student_responsible_consultant_id_idx ON student (responsible_consultant_id);
CREATE INDEX IF NOT EXISTS background_source_text_file_id_idx ON background_source_text (file_id);
CREATE INDEX IF NOT EXISTS background_fact__background_source_text_background_source_text_id_idx ON background_fact__background_source_text (background_source_text_id);
CREATE INDEX IF NOT EXISTS program_requirement_program_id_idx ON program_requirement (program_id) WHERE obtained_by = 'ai_unverified';  -- 复核列表
CREATE INDEX IF NOT EXISTS manual_correction_corrected_by_id_idx ON manual_correction (corrected_by_id);
CREATE INDEX IF NOT EXISTS application_program_id_idx ON application (program_id);
CREATE INDEX IF NOT EXISTS application_program_requirement_id_idx ON application (program_requirement_id);
CREATE INDEX IF NOT EXISTS application_target_round_id_idx ON application (target_round_id);
CREATE INDEX IF NOT EXISTS application_status_idx ON application (status);
CREATE INDEX IF NOT EXISTS ps_version_source_file_id_idx ON ps_version (source_file_id);
CREATE INDEX IF NOT EXISTS checklist_item_requirement_material_id_idx ON checklist_item (requirement_material_id);
CREATE INDEX IF NOT EXISTS checklist_item_final_version_id_idx ON checklist_item (final_version_id);
