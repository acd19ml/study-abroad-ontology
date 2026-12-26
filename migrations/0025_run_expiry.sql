-- 运行记录满期后删除原来的内容，只留指标（数据保护设计第 5 节）；expired_at 为删除的时间
ALTER TABLE run ADD COLUMN expired_at timestamptz;
CREATE INDEX run_unexpired ON run (started_at) WHERE expired_at IS NULL;
