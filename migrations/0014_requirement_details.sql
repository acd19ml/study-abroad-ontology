-- 官网信息补充（Q-266；BA-L1 obj.apply.program、program_requirement、application_round、requirement_item_source，
-- 新对象 obj.apply.language_score_requirement、obj.apply.document_requirement）
ALTER TABLE program ADD COLUMN IF NOT EXISTS programme_code text, ADD COLUMN IF NOT EXISTS offering_unit text;
ALTER TABLE program_requirement
  ADD COLUMN IF NOT EXISTS study_mode text, ADD COLUMN IF NOT EXISTS teaching_language text,
  ADD COLUMN IF NOT EXISTS credits text, ADD COLUMN IF NOT EXISTS tuition_fee text,
  ADD COLUMN IF NOT EXISTS application_fee text, ADD COLUMN IF NOT EXISTS admission_deposit text,
  ADD COLUMN IF NOT EXISTS scholarships text, ADD COLUMN IF NOT EXISTS interview text,
  ADD COLUMN IF NOT EXISTS pre_entry_courses text, ADD COLUMN IF NOT EXISTS programme_features text,
  ADD COLUMN IF NOT EXISTS career_prospects text, ADD COLUMN IF NOT EXISTS non_local_limits text,
  ADD COLUMN IF NOT EXISTS contact_email text,
  ADD COLUMN IF NOT EXISTS language_need text CHECK (language_need IN ('required', 'not_required')),
  ADD COLUMN IF NOT EXISTS language_exemption text;
ALTER TABLE application_round ADD COLUMN IF NOT EXISTS applicant_scope text CHECK (applicant_scope IN ('local', 'non_local'));
ALTER TABLE requirement_item_source ADD COLUMN IF NOT EXISTS source_scope text CHECK (source_scope IN ('programme', 'school'));
ALTER TABLE requirement_material
  ADD COLUMN IF NOT EXISTS copies integer,
  ADD COLUMN IF NOT EXISTS necessity text CHECK (necessity IN ('required', 'optional')),
  ADD COLUMN IF NOT EXISTS note text;
ALTER TABLE requirement_material DROP CONSTRAINT IF EXISTS requirement_material_category_check;
ALTER TABLE requirement_material ADD CONSTRAINT requirement_material_category_check CHECK (category IN ('ps', 'document', 'other'));

CREATE TABLE IF NOT EXISTS language_score_requirement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  exam text NOT NULL,
  min_score text NOT NULL,
  validity text,
  not_accepted text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, exam)
);

CREATE TABLE IF NOT EXISTS document_requirement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  program_requirement_id uuid NOT NULL REFERENCES program_requirement (id) ON DELETE CASCADE,
  document_name text NOT NULL,
  necessity text CHECK (necessity IN ('required', 'optional')),
  points text,
  length_limit text,
  format text,
  submission text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  row_version integer NOT NULL DEFAULT 1,
  model_version text NOT NULL,
  UNIQUE (program_requirement_id, document_name)
);
