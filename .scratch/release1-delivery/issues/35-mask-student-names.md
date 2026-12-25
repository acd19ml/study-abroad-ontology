# 35 观测台隐去学生姓名

Status: resolved
Type: task
Blocked by: 33
出处：Q-298；`docs/design/implementation/modules/platform/auth.md`。

排期：录入真实学生前完成。

- [x] 运行列表和详情中的学生姓名用代号代替。
- [x] 查看原文须填写原因，先留访问记录再返回。

## Answer

- 替换在 `server/observe/mask.py`，读取时进行，运行记录不改；姓名和代号由 `student_profile` 用 `Registry.hides` 登记。
- “查看原文和身份”合用一个接口和一条访问记录；离开该页后恢复隐去。
- 测试环境中不含官网同步、要求查询和 AI 提取的 121 条运行，9 条含学生姓名，隐去后都不再出现。
- 已知限制：只写名不写姓、昵称、错别字识别不了。发给大模型的内容不在本工单内，接入真实学生前另定。
