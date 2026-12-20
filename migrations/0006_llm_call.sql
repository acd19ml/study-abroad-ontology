-- 大模型调用的用量与费用（模块设计 llm.md 第 4 节）：运行记录的一部分，按运行 ID 关联；另起连接写入，任务回滚也保留。
CREATE TABLE IF NOT EXISTS llm_call (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid,
  task text NOT NULL,
  model text NOT NULL,
  tokens_in integer NOT NULL,
  tokens_out integer NOT NULL,
  duration_ms integer NOT NULL,
  cost numeric(12, 6) NOT NULL,
  retries integer NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('ok', 'error')),
  error text,
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS llm_call_at_idx ON llm_call (at);
CREATE INDEX IF NOT EXISTS llm_call_run_id_idx ON llm_call (run_id);
