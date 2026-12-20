-- 控制层的草稿（模块设计 control.md 第 3 节、实现设计 1.3）：执行前确认的 AI 产出，逐条由人确认或丢弃。
CREATE TABLE IF NOT EXISTS control_draft (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  activity_id text NOT NULL,
  object_table text,
  object_pk text,
  content jsonb NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'discarded')),
  confirmed_by uuid REFERENCES app_user (id) ON DELETE RESTRICT,
  confirmed_at timestamptz,
  run_id uuid,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS control_draft_pending_idx ON control_draft (activity_id) WHERE status = 'pending';
