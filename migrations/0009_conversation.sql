-- 问 AI 的会话与消息（ask_ai.md；回答协议第 7 节；实现设计 2.10）。平台表，不进数据表明细。
-- 会话：所属用户、下次提问的焦点、是否隐藏。消息：问题、发送时焦点、模型版本、回答各部分的最终内容、状态、运行 ID。
-- 工具返回与引用解析结果记在 run（kind = 'ask'）。
CREATE TABLE IF NOT EXISTS conversation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES app_user(id),
  focus jsonb,
  hidden boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversation_owner ON conversation (owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS conversation_message (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL REFERENCES conversation(id),
  seq integer NOT NULL,
  question text NOT NULL,
  focus jsonb,
  model_version text NOT NULL,
  parts jsonb NOT NULL DEFAULT '[]'::jsonb,
  status text NOT NULL CHECK (status IN ('generating', 'completed', 'stopped', 'failed')),
  failed_step text,
  run_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  UNIQUE (conversation_id, seq)
);
-- 同一会话同时只能有一问在生成（ask_ai.md 第 1 节：已有生成中的问题时拒绝，不排队）
CREATE UNIQUE INDEX IF NOT EXISTS conversation_one_generating ON conversation_message (conversation_id) WHERE status = 'generating';
