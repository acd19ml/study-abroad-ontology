-- 学生归档（Q-342）：已有学生都是服务中。默认值保留，上一版本的程序不写这一列也能新建学生，因此可以退回。
ALTER TABLE student ADD COLUMN status text NOT NULL DEFAULT 'in_service' CHECK (status IN ('in_service', 'archived'));
ALTER TABLE student ADD COLUMN archived_at timestamptz;
ALTER TABLE student ADD COLUMN archive_mode text CHECK (archive_mode IN ('manual', 'automatic'));
CREATE INDEX student_status_idx ON student (status);

-- 任务和草稿的内容满保存期后删除的时间（数据保护设计第 5 节）
ALTER TABLE task ADD COLUMN expired_at timestamptz;
ALTER TABLE control_draft ADD COLUMN expired_at timestamptz;
