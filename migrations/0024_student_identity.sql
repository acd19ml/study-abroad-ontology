-- 学生身份与英文姓名（Q-307）：已有学生都是测试用的虚构学生，用户确认按非本地补上；英文姓名留空，由顾问补填
ALTER TABLE student ADD COLUMN applicant_type text NOT NULL DEFAULT 'non_local' CHECK (applicant_type IN ('local', 'non_local'));
ALTER TABLE student ALTER COLUMN applicant_type DROP DEFAULT;
ALTER TABLE student ADD COLUMN surname_en text;
ALTER TABLE student ADD COLUMN given_name_en text;
