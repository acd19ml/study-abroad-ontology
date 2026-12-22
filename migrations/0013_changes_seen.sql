-- 申请：要求变化已知悉到（Q-260；BA-L1 obj.apply.application/changes_seen_until）
ALTER TABLE application ADD COLUMN IF NOT EXISTS changes_seen_until timestamptz;
