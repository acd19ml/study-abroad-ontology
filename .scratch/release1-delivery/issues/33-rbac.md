# 33 后端按授权表检查权限，页面按权限显示

Status: resolved
Type: task
Blocked by: 32
出处：Q-298；`docs/design/implementation/modules/platform/auth.md`。

- [x] `config/permissions.yaml`：角色、权限、接口、允许系统执行的活动；启动和合入时核对完整。
- [x] 接口层、业务活动入口、查询入口（含内部查询和 AI 工具）按授权表检查，不再读投影中的登录角色。
- [x] 复合接口继续检查（auth 3.4）。
- [x] 共用资料显式声明，没有声明的不能启动。
- [x] 用户发起的后台任务记录发起人，执行、重试、写入前按发起人检查。
- [x] 变更角色的命令：记录变更、撤销会话、删除缓存；缺少权限的拒绝写应用日志。
- [x] `GET /me` 返回权限；菜单、路由、按钮按权限显示，没有权限的页面显示“没有权限”。
- [x] 权限验收矩阵（auth 9.1）依据 PRD 手写。

## Answer

- 授权表 `config/permissions.yaml`，读取和核对在 `server/auth/grants.py`；接口、查询、业务对象、业务活动有一项没写明权限，应用不能启动。
- 共用资料由 `Registry.shares` 声明；用户发起的任务在执行前和写入前按发起人检查（`server/worker.py`），停止时状态为 `blocked`，原因是缺少的权限。
- 迁移 `0021_grants.sql`；变更角色用 `scripts/set-roles`。
- 页面与入口权限的对应在 `web/src/pages/Shell.tsx`，菜单和路由同用。
- 按权限隐藏的是业务活动按钮组件和“更多”菜单。个别直接写的按钮（上传文件、提交正文、确认和丢弃提取结果、已知悉）没有按权限隐藏：现有两个角色中，能打开这些页面的都有这些权限。新增只能查看的角色时要补上；后端始终检查。
