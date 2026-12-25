# 44 按标准整理现有文档

Status: needs-info
Type: task
Blocked by: 43
出处：Q-311。上线前完成，在 `docs/` 目录调整之后。架构、接口、数据表、模块标准定稿后开始。只拆分和移动，不改变含义；改完给用户看对照。

- [ ] 门禁检查 PRD：编号唯一、有出处、已排期、引用的编号存在；提示超过 200 字的条目和实现用语（`docs/standards/requirements.md` 第 5 节）。
- [ ] PRD：拆开超过 200 字、混有多个要求的验收标准；做法移到设计，界面做法移到 `docs/ux/conventions.md`。拆分后的引用（`model/coverage.yaml`、工单、`questions.md`）同步。
- [ ] 门禁检查设计文档：链接有效；提示工单编号和进度用语（`docs/standards/architecture.md` 第 7 节）。
- [ ] 总架构：重试次数移到模块设计；手写的业务活动对应表改为生成；去掉 11 处工单；“问 AI 直接向顾问显示失败”改为与 Q-308 一致。
- [ ] 实现设计：第 1 节“带结构的记录用 `jsonb`，如更正记录”与第 1.2 节和数据库不符，改正；移除第 1.6 节等处的讨论过程。
- [ ] 代码：`/active-applications` 只比 `/applications` 多一个筛选条件，合并为一个接口，页面和接口清单同步。
- [ ] 数据表设计补上含个人信息的表的保存期限（`docs/standards/data-tables.md` 问题 5）。
- [ ] 其余设计文档按各自的标准整理。
