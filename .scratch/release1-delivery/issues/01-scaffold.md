# 01 工程骨架

Status: resolved
Type: task
Blocked by: —
出处：Q-230。记录：2026-12-20。

建 `server/`（实现设计 5.1 目录）与 uv 管理的 Python 项目（FastAPI、SQLAlchemy Core、psycopg）；`docker compose` 起本地 PostgreSQL 16；初始迁移按 `docs/design/implementation/generated/data-tables.md` 手写（之后的变更按 `model/migrations/` 的迁移声明，ADR 0002）；删除 Go 的 `backend/`（ADR 0004 已作废）。

## 完成条件
- `uv run pytest` 能连 Docker 中的测试库跑通一条冒烟测试。
- 迁移在空库上可重复执行；建出的表、列、唯一约束、外键与 `data-tables.md` 逐项一致（由测试核对，不靠人看）。
- `backend/` 已删除；`app/` 保留冻结。

## Answer

2026-12-20 完成。
- `pyproject.toml`（uv，FastAPI、SQLAlchemy、psycopg、PyYAML；测试只收 `tests/db`，旧切片测试随 `app/` 冻结）；`docker-compose.yml`（PostgreSQL 16，只绑定 127.0.0.1:54329）；`server/db/migrate.py`（按文件名顺序执行 `migrations/*.sql`，已执行的记在 `schema_migrations`）；`server/README.md` 写了本地运行方法。
- `migrations/0001_initial.sql`：业务表、子表、事实表、关联表，加业务表引用的 `app_user`、`stored_file`；其余平台表由各自工单加迁移。由一次性转写脚本按 `data-tables.md` 的同一份设计数据写出后入库为静态文件，此后手工维护；通用列类型记在实现设计 1.5。
- 测试（用户确认的两处测试边界）：迁移后表结构与 `model/tables.py` 推出的明细逐项一致（表、列、类型、可空、单列与复合外键、唯一约束）；迁移重复执行结构不变。反向检查：删掉一列和一个复合外键，测试失败。
- 删除 Go 的 `backend/`，以及只服务于它的 `scripts/check_no_bypass.py`、`tests/test_instances.py`；`scripts/check.sh` 去掉 Go 检查，整体由工单 04 的 `scripts/gate` 取代。
