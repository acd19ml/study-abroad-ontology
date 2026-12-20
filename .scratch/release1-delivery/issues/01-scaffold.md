# 01 工程骨架

Status: ready-for-agent
Type: task
Blocked by: —
出处：Q-230。记录：2026-12-20。

建 `server/`（实现设计 5.1 目录）与 uv 管理的 Python 项目（FastAPI、SQLAlchemy Core、psycopg）；`docker compose` 起本地 PostgreSQL 16；初始迁移按 `docs/design/data-tables.md` 手写（之后的变更按 `model/migrations/` 的迁移声明，ADR 0002）；删除 Go 的 `backend/`（ADR 0004 已作废）。

## 完成条件
- `uv run pytest` 能连 Docker 中的测试库跑通一条冒烟测试。
- 迁移在空库上可重复执行；建出的表、列、唯一约束、外键与 `data-tables.md` 逐项一致（由测试核对，不靠人看）。
- `backend/` 已删除；`app/` 保留冻结。
