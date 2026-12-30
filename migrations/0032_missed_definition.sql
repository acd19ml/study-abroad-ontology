-- 归因停在“AI 查找”的，记下应该找到的定义和没有找到的原因（Q-335）：{want, cause, keywords}。以前确认的没有这一项，保持为空。
ALTER TABLE run_attribution ADD COLUMN missed jsonb;
