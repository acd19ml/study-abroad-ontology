# 05 登录、接口外壳与前端骨架

Status: resolved
Type: task
Blocked by: 03
出处：Q-230。记录：2026-12-20。

`auth`（登录、会话、数据范围）、`web`（路由挂载、同源写请求检查、工作台）；仓库根目录 `web/`：Vite + React + TypeScript，类型由 OpenAPI 生成；按元素类别的业务微组件，名称与口径取自 `/projection/labels`（白皮书 6.10）。旧 `app/web` 中可复用的组件逐个搬入。

## 完成条件
- `server/main.py` 提供 `create_app(db_url)`（`app.state.projection`、`app.state.registry`）和测试登录 `login(client, role)`，拦截返回体与回执按实现设计 2.1 末条，门禁据此启用 AA、IA 采集与基于模型的测试（工单 04）。
- 页面提交的 `row_version` 冲突检测（409）（工单 03 留下）。
- 登录后进入空工作台；未登录返回 401，越权与不存在给出相同结果。
- 微组件只接收元素类别与编号，组件代码不写业务内容。

## Answer

2026-12-20 完成。测试边界（用户确认）：登录与会话；接口外壳；前端骨架。
- `migrations/0003`：`user_session`（只存令牌哈希、绝对与无操作两种过期）、`idempotency_key`。
- `server/auth`：argon2 哈希；登录失败不区分账号不存在与密码错；会话 12 小时、无操作 2 小时失效；退出即撤销。`scripts/create-user` 建账号，密码在终端输入。
- `server/web`：`/api` 前缀；写请求同源检查（`APP_ORIGINS`）；`/api/session`、`/api/me`、`/api/projection/labels`、`/api/workbench-items`（提供方失败时标明未取到）；`web.command` 统一处理业务命令：入口拦截映射 403/409/422 并带说明文字、`Idempotency-Key`（同键同参返回原回执，异参 409，拦截不留回执）、`If-Match` 的 `row_version` 冲突 409；`NotVisible` 让越权与不存在都返回 404。
- `server/main.py`：`create_app`、测试登录 `login`；门禁的 AA、IA 采集与基于模型的测试已实际运行（无业务接口，77 个元素均无法测试）。
- 投影加入界面名称与口径（元素 279、成员 125）。
- `web/`：Vite + React + TypeScript + Ant Design，类型由后端 OpenAPI 生成（`npm run gen:api`）；微组件 `MemberLabel`、`MemberValue`、`ElementName` 只接收类别和编号；登录页、空工作台。门禁加入前端类型检查与 Vitest，业务内容检查扩到 `web/src`（页面 `pages/` 与生成的 `gen/` 除外）。
- 测试：后端 83 个、前端 4 个通过。浏览器演示：登录失败提示、登录进入空工作台、退出后回到登录页。
- 过程说明：微组件的测试与实现是同一步写的，没有先看到失败；登录、接口外壳按先红后绿。
- 依赖：`argon2-cffi`、`uvicorn`；前端 TypeScript 固定在 5（`openapi-typescript` 不兼容 7）。
