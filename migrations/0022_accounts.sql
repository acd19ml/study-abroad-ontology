-- 停用账号；变更记录包含停用、恢复和重置密码；有哪些角色以授权表为准，数据库不再列名称（Q-299）
ALTER TABLE app_user ADD COLUMN disabled_at timestamptz;
ALTER TABLE app_user DROP CONSTRAINT app_user_roles_check;
ALTER TABLE app_user ADD CONSTRAINT app_user_roles_check CHECK (cardinality(roles) > 0);
ALTER TABLE role_change RENAME TO account_change;
ALTER TABLE account_change ADD COLUMN action text NOT NULL DEFAULT 'roles';
ALTER TABLE account_change ALTER COLUMN action DROP DEFAULT;
ALTER TABLE account_change ALTER COLUMN before DROP NOT NULL;
ALTER TABLE account_change ALTER COLUMN after DROP NOT NULL;
ALTER TABLE account_change ADD CONSTRAINT account_change_action_check CHECK (action IN ('roles', 'disable', 'enable', 'reset_password'));
ALTER TABLE account_change ADD CONSTRAINT account_change_roles_check CHECK ((action = 'roles') = (before IS NOT NULL AND after IS NOT NULL));
