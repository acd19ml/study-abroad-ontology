-- 观测与反馈（observe.md；Q-246）。
-- 运行的执行者：actor 存角色，actor_id 存用户 ID（观测台默认不显示，查看身份时才给出并留痕）。
ALTER TABLE run ADD COLUMN IF NOT EXISTS actor_id uuid;
-- 问 AI 会话隐藏的时间：观测台经消息读会话的隐藏标记，标“顾问已删除”（Q-136 第 3 项）。
ALTER TABLE conversation ADD COLUMN IF NOT EXISTS hidden_at timestamptz;

-- “答错了”反馈（US-1901-AC5）：只记录，不改规则、模型或金标；同一人同一幂等键只记一次。
CREATE TABLE IF NOT EXISTS run_feedback (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid NOT NULL REFERENCES run(id),
  user_id uuid NOT NULL REFERENCES app_user(id),
  verdict text NOT NULL CHECK (verdict IN ('wrong')),
  note text,
  idempotency_key text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS run_feedback_run ON run_feedback (run_id);

-- 查看顾问身份的留痕（Q-140 第 3 项）：追加，不改运行记录。
CREATE TABLE IF NOT EXISTS run_access (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid NOT NULL REFERENCES run(id),
  viewer_id uuid NOT NULL REFERENCES app_user(id),
  reason text NOT NULL CHECK (length(trim(reason)) > 0),
  at timestamptz NOT NULL DEFAULT now()
);
