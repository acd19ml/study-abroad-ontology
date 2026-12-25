# 37 主管角色：查看全部学生，修改仍限自己负责的

Status: resolved
Type: task
Blocked by: 36
出处：Q-300；`docs/design/implementation/modules/platform/auth.md` 第 2、4、5 节。

- [x] 授权表增加权限 `student:read_all` 和角色 `supervisor`。
- [x] 有这项权限的，列表、详情、文件和问 AI 能读全部学生；工作台和进行中的申请仍只列自己负责的。
- [x] 修改别人负责的学生返回 403，不写入。
- [x] 页面标出“只能查看”，不显示修改的按钮。
- [x] 不同顾问名下的同名学生，给主管显示时加上负责顾问。

## Answer

- 范围分两份：`Queries.scope(subject)` 用于查看，`scope(subject, own=True)` 用于修改和工作台。`Scope` 缺省按归属，业务活动入口和后台任务没有改动范围的取法。
- 页面用 `Editable`（`web/src/me.tsx`）收起修改权限，按钮原有的权限判断照常生效。
- 测试：`tests/modules/test_data_scope.py` 以兼任账号走一遍全部查询和写入接口，新加的接口自动在内；`web/src/pages/permissions.test.tsx`。
