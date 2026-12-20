-- 0002 平台表（工单 03）：事件、任务、运行记录（实现设计 1.2、1.3；ADR 0005）。记录里只用 ID 和编号（ADR 0002）。

CREATE TABLE IF NOT EXISTS event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  event_id text NOT NULL,           -- 模型中的事件 ID
  object_table text NOT NULL,       -- 事件所属对象的表
  object_pk text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  run_id uuid,
  model_version text NOT NULL,
  occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS event_object_idx ON event (object_table, object_pk);

CREATE TABLE IF NOT EXISTS task (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind text NOT NULL,
  params jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'running', 'done', 'blocked', 'failed', 'waiting_input')),
  idempotency_key text NOT NULL UNIQUE,
  after_tasks uuid[] NOT NULL DEFAULT '{}',
  run_after timestamptz NOT NULL DEFAULT now(),
  lease_until timestamptz,
  attempts integer NOT NULL DEFAULT 0,
  error text,
  rule_id text,
  result jsonb,
  run_id uuid,
  object_table text,
  object_pk text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS task_ready_idx ON task (status, run_after);

CREATE TABLE IF NOT EXISTS run (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind text NOT NULL CHECK (kind IN ('ask', 'ai_activity', 'file_parse', 'activity')),
  activity_id text,
  actor text,
  via text,
  request jsonb NOT NULL DEFAULT '{}'::jsonb,
  outcome text NOT NULL CHECK (outcome IN ('ok', 'rejected', 'error')),
  detail jsonb NOT NULL DEFAULT '{}'::jsonb,
  model_version text NOT NULL,
  parent_run_id uuid,
  started_at timestamptz NOT NULL DEFAULT now(),
  duration_ms integer
);
