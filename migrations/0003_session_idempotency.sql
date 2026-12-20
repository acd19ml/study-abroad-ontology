-- 0003 登录会话与命令幂等（工单 05；实现设计 1.3，模块设计 auth.md、web.md）。

CREATE TABLE IF NOT EXISTS user_session (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,      -- 只存令牌哈希
  expires_at timestamptz NOT NULL,      -- 绝对有效期
  last_seen_at timestamptz NOT NULL,    -- 无操作超时从这里算
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS idempotency_key (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  subject uuid NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
  method text NOT NULL,
  path text NOT NULL,
  key text NOT NULL,
  params_hash text NOT NULL,
  status_code integer,
  receipt jsonb,                        -- 命令提交时同一事务写入；失败回滚不留回执
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (subject, method, path, key)
);
