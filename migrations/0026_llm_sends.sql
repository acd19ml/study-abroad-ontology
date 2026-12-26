-- 每次向大模型发送记一条，包括重试（llm.md 第 4 节）。以前一次调用连同重试只有一条，按最后一次发送处理
ALTER TABLE llm_call
  ADD COLUMN step_id uuid,
  ADD COLUMN attempt integer NOT NULL DEFAULT 1,
  ADD COLUMN fault text,
  ADD COLUMN wait_ms integer,
  ADD COLUMN queued_ms integer,
  ADD COLUMN first_ms integer,
  ADD COLUMN tokens_cached integer,
  ADD COLUMN request_hash text;
UPDATE llm_call SET attempt = retries + 1;
ALTER TABLE llm_call DROP COLUMN retries;
