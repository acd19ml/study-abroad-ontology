-- 会话中较早问答的压缩（ask-ai-compaction.md 第 7 节）
CREATE TABLE conversation_compaction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL REFERENCES conversation(id),
  until_seq integer NOT NULL,
  message text,
  summarized boolean,
  policy text NOT NULL,
  status text NOT NULL CHECK (status IN ('running', 'done', 'failed')),
  trigger text NOT NULL CHECK (trigger IN ('background', 'before', 'too_long')),
  fault text,
  tokens_before integer NOT NULL,
  tokens_after integer,
  run_id uuid REFERENCES run(id),
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE UNIQUE INDEX conversation_compaction_running ON conversation_compaction (conversation_id) WHERE status = 'running';
CREATE INDEX conversation_compaction_done ON conversation_compaction (conversation_id, started_at) WHERE status = 'done';
ALTER TABLE run ADD COLUMN compaction_id uuid REFERENCES conversation_compaction(id),
  DROP CONSTRAINT run_kind_check,
  ADD CONSTRAINT run_kind_check CHECK (kind IN ('ask', 'ai_activity', 'file_parse', 'activity', 'compaction'));
