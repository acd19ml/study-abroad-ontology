-- 全校一般入学要求，与项目自己的入学条件并列（Q-272；BA-L1 obj.apply.program_requirement）
ALTER TABLE program_requirement ADD COLUMN IF NOT EXISTS general_requirements text;
