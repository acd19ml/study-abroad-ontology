-- AI 抽取的引文（Q-266、Q-270；BA-L1 obj.apply.requirement_item_source）
ALTER TABLE requirement_item_source ADD COLUMN IF NOT EXISTS quote text;
