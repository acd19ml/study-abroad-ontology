-- 每一问带上的筛选：用户在上一个回答的组件上改过的条件和得到的条数（ask_ai.md 第 9.2 节）
ALTER TABLE conversation_message ADD COLUMN filters jsonb;
