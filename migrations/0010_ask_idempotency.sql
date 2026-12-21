-- 发问的幂等键（ask_ai.md 第 1 节）：同一会话中同一个键只发一次问，重发时回放已有的回答。
ALTER TABLE conversation_message ADD COLUMN IF NOT EXISTS idempotency_key text;
CREATE UNIQUE INDEX IF NOT EXISTS conversation_message_key ON conversation_message (conversation_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
