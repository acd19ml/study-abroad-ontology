# 29 前端数据层与变化通知

Status: ready-for-human
Type: task
Blocked by: 24
出处：Q-287（用户：“引入redis”“同意”）。排在工单 25、11 之前。记录：2026-12-23。

## 范围
- 后端 `notify` 模块（[后端架构](../../../docs/design/architecture/backend.md) 7.1）：业务活动提交后经 Redis 发布对象类型和编号；网页进程按数据范围过滤后用 SSE 推送。后台任务状态变化也发通知。新增 `modules/notify.md`。
- 前端数据层（[前端架构](../../../docs/design/architecture/frontend.md)第 4 节）：引入 TanStack Query；提交成功、收到通知、重新连接、切回窗口时重新查询当前显示的数据。
- 各页面自己写的 `load()` 和 4 处定时轮询换成数据层，分页面逐个替换。
- 页面的筛选条件和选中项放在网址参数中。
- `docker-compose.yml` 加 Redis，只绑定本机地址。

## 完成条件
- 测试：事务回滚不发通知；收不到其他顾问学生的通知；Redis 停止时业务写入照常成功；刷新不覆盖正在填写的表单。
- 上传稿件后不操作，检查结果自动显示；同一申请开两个窗口，一处操作，另一处自动更新。
- 门禁通过。
