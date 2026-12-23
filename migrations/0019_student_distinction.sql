-- 学生的标识改为负责顾问、姓名、区分说明（Q-294）；没有区分说明的存空文本
ALTER TABLE student ADD COLUMN distinction text NOT NULL DEFAULT '';
ALTER TABLE student ALTER COLUMN distinction DROP DEFAULT;
ALTER TABLE student DROP CONSTRAINT student_name_created_on_key;
ALTER TABLE student ADD UNIQUE (responsible_consultant_id, name, distinction);
