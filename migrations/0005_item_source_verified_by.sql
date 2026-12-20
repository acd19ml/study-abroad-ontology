-- 要求项出处的核实方式（Q-237）：区分同步按解析规则取得与顾问核对；已有的出处都来自同步
ALTER TABLE requirement_item_source ADD COLUMN IF NOT EXISTS verified_by text CHECK (verified_by IN ('rule_parsed', 'consultant'));
UPDATE requirement_item_source SET verified_by = 'rule_parsed' WHERE verified_by IS NULL AND verified_at IS NOT NULL;
