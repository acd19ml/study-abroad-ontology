-- 运行记录在结束时写入，started_at 一直是写入时刻。改正已有的记录（Q-301）；此后由写入方按耗时倒推
UPDATE run SET started_at = started_at - duration_ms * interval '1 ms' WHERE kind IN ('ask', 'file_parse') AND duration_ms IS NOT NULL;
-- 业务活动只有先取数再写入的偏晚；以第一次大模型调用的开始时刻为准
UPDATE run r SET started_at = c.at
FROM (SELECT run_id, min(at - duration_ms * interval '1 ms') AS at FROM llm_call WHERE run_id IS NOT NULL GROUP BY 1) c
WHERE c.run_id = r.id AND r.kind = 'activity' AND r.started_at > c.at;
