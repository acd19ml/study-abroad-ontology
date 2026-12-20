# 05 登录、接口外壳与前端骨架

Status: ready-for-agent
Type: task
Blocked by: 03
出处：Q-230。记录：2026-12-20。

`auth`（登录、会话、数据范围）、`web`（路由挂载、同源写请求检查、工作台）；仓库根目录 `web/`：Vite + React + TypeScript，类型由 OpenAPI 生成；按元素类别的业务微组件，名称与口径取自 `/projection/labels`（白皮书 6.10）。旧 `app/web` 中可复用的组件逐个搬入。

## 完成条件
- `server/main.py` 提供 `create_app(db_url)`（`app.state.projection`、`app.state.registry`）和测试登录 `login(client, role)`，拦截返回体与回执按实现设计 2.1 末条，门禁据此启用 AA、IA 采集与基于模型的测试（工单 04）。
- 页面提交的 `row_version` 冲突检测（409）（工单 03 留下）。
- 登录后进入空工作台；未登录返回 401，越权与不存在给出相同结果。
- 微组件只接收元素类别与编号，组件代码不写业务内容。
