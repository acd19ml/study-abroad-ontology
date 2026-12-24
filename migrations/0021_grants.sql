-- 用户发起的任务记录发起人和所用的权限，执行时按他检查；角色变更留记录（Q-298）
ALTER TABLE task ADD COLUMN initiated_by uuid REFERENCES app_user(id);
ALTER TABLE task ADD COLUMN permission text;
ALTER TABLE task ADD CONSTRAINT task_initiator_check CHECK ((initiated_by IS NULL) = (permission IS NULL));
ALTER TABLE run ADD COLUMN initiated_by uuid REFERENCES app_user(id);
CREATE TABLE role_change (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES app_user(id),
  before text[] NOT NULL,
  after text[] NOT NULL,
  changed_by text NOT NULL,
  changed_at timestamptz NOT NULL
);
