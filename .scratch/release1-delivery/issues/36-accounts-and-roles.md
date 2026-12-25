# 36 停用账号、越界访问留痕、按钮与区域按权限显示

Status: resolved
Type: task
Blocked by: 35
出处：Q-299；`docs/design/implementation/modules/platform/auth.md` 3.6、第 4、7 节。

排期：录入真实学生前完成。

- [x] 命令行停用和恢复账号、重置密码：撤销全部会话，留账号变更记录；停用后不能登录，其发起的后台任务不再执行。
- [x] 查询和操作的对象不存在或不在数据范围内时留痕：业务活动记入运行记录，查询记入应用日志；对用户的返回不变。目前页面命令在进入业务活动入口之前就返回，没有记录（`server/web/__init__.py`）。
- [x] 直接写在页面上的按钮（上传文件、提交正文、确认和丢弃提取结果、“已知悉”等）和页面内的区域逐个按权限显示，没有权限的区域不请求数据。
- [x] 汇总多种资源的查询缺少其中一项查看权限时，只省去该部分，不拒绝整页（auth 3.4），例如申请详情中的 PS 部分。
- [x] 有哪些角色以授权表为准，去掉代码和数据库约束中写死的角色名称。
- [x] 用只在测试中使用的只读角色走完各页面和接口：能看、看不到操作按钮、直接调用命令返回 403。

## Answer

- 账号：`scripts/account create|roles|disable|enable|reset-password`，取代 `create-user` 和 `set-roles`；本机两个环境用 `scripts/env <环境> account …`。迁移 `0022_accounts.sql`，`role_change` 改名为 `account_change`。
- 角色：建账号和变更角色按授权表核对，代码和数据库不再列角色名称。
- 留痕：页面命令的目标不可见时用 `activity.refuse` 记一条运行；其余在返回 404 时写 `server.access` 日志，含用户、接口和编号，不含业务数据。问 AI 查不到的对象随该次运行记录。
- 查询：汇总时先用 `Context.can` 问有没有权限，没有的部分为空。`tests/modules/test_data_scope.py` 逐项去掉一个查看权限，走一遍全部查询接口和问 AI 的查询，新加的接口自动在内。
- 页面：`Only`、`useCan`、`MoreMenu`（`web/src/me.tsx`、`web/src/model/actions.tsx`）；测试在 `web/src/pages/permissions.test.tsx`。
