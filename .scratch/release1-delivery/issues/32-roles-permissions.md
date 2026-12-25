# 32 兼任顾问和运营的账号，补全权限设计

Status: resolved
Type: task
Blocked by: 31
出处：Q-297（用户，2026-12-24）。

- [x] 一个账号可以有多个角色，权限为各角色之和，数据范围不变。
- [x] 测试环境建一个兼任账号（`admin`）。
- [x] 与用户讨论角色、功能点、权限点、数据范围的明细，确认后写入 `docs/design/implementation/modules/platform/auth.md`。

## Answer

权限设计写在 `docs/design/implementation/modules/platform/auth.md`，语义模型怎样记录权限写在 `docs/design/architecture/semantic-model.md` 2.5（Q-298）。实现分为工单 33～35。
