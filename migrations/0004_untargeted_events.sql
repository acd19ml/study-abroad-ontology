-- 事件可以没有所属实例（Q-233）：如顾问要求同步官网、同步时发现库中还没有的项目；事件内容在 payload
ALTER TABLE event ALTER COLUMN object_table DROP NOT NULL;
ALTER TABLE event ALTER COLUMN object_pk DROP NOT NULL;
