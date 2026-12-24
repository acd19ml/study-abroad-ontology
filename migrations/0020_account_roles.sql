-- 一个账号可以有多个角色（Q-297）；原有账号各保留原来的角色
ALTER TABLE app_user ADD COLUMN roles text[];
UPDATE app_user SET roles = ARRAY[role];
ALTER TABLE app_user ALTER COLUMN roles SET NOT NULL;
ALTER TABLE app_user ADD CONSTRAINT app_user_roles_check CHECK (cardinality(roles) > 0 AND roles <@ ARRAY['consultant', 'operator']);
ALTER TABLE app_user DROP COLUMN role;
