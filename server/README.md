# server：发布 1 后端

设计见 `docs/design/implementation/conventions.md` 第 5 节，工单见 `.scratch/release1-delivery/`。

```bash
docker compose up -d                 # 本地 PostgreSQL 16（127.0.0.1:54329）和 Redis（127.0.0.1:63790）
uv sync                              # Python 依赖
uv run pytest                        # 测试（每个测试新建空库，测完删除）
uv run python -m server.db.migrate postgresql://apply:apply-local@127.0.0.1:54329/apply   # 对开发库执行迁移
```

启动服务、管理账号、测试环境和生产环境的命令见根目录 `README.md`。
