# 发布 1 交付（白皮书 10.3 第 11～13 步）

出处：Q-230（2026-12-20，用户：“进入编码阶段”“都按建议”）。依据：实现设计（`docs/design/implementation/README.md`）、架构设计、模块详细设计四批（均已审阅）、回答协议（Q-226）。

做法：
- 先做地基 01～04，门禁就位后才合入业务代码；F1 打通第一条完整路径，之后按依赖推进。
- 每张工单按 `/tdd` 先写失败的测试再实现，门禁通过后本地提交；用户按功能审阅（每完成一个 F，在浏览器演示主要用例路径）。
- 本地 PostgreSQL 16 用 Docker，测试连真实库。新前端在根目录 `web/`；旧 `app/` 已删除（Q-275）。
- 编码会话不读 `evals/golden/`（验收问题、标准答案、评测记录，白皮书 7.4）；用真实模型跑题与发布验收另开会话。业务规则、状态转换、后置结果不手写测试，由基于模型的测试展开（9.7）；编码中发现 BA-L1 缺口先停下，记入 `questions.md` 交用户确认，改了模型再写代码。
- 解决的工单在文件末尾写 `## Answer`，Status 改为 resolved；改之前逐条对照 PRD 验收标准和已走查的画板（Q-256）。

| # | 工单 | 状态 | 依赖 |
|---|---|---|---|
| [01](issues/01-scaffold.md) | 工程骨架 | resolved | — |
| [02](issues/02-projection-rules.md) | 投影与规则 | resolved | 01 |
| [03](issues/03-activity-tasks.md) | 业务活动入口与任务 | resolved | 02 |
| [04](issues/04-merge-gate.md) | 合入门禁 | resolved | 03 |
| [05](issues/05-auth-web-frontend.md) | 登录、接口外壳与前端骨架 | resolved | 03 |
| [06](issues/06-f1-program-knowledge.md) | F1 项目知识库 | resolved | 04、05 |
| [07](issues/07-f2-student-profile.md) | F2 学生与背景事实 | resolved | 06 |
| [08](issues/08-f3-f7-ps-application.md) | F3～F7 PS 与申请 | resolved（工作台与 PS 页余项在 14） | 07 |
| [09](issues/09-f8-ask-ai.md) | F8 问 AI | resolved（推理图侧栏在 10 第 2 段完成，Q-246） | 08 |
| [10](issues/10-f9-observe.md) | F9 观测与反馈 | resolved | 09 |
| [11](issues/11-release-acceptance.md) | 发布验收 | ready-for-agent | 10、12、13、14、15、18～41，以及 Q-304 改到上线前的需求 |
| [12](issues/12-school-page-config.md) | 扩充学校与页面配置 | resolved | 06 |
| [13](issues/13-model-gaps-reliability.md) | 模型缺口与可靠性 | resolved | 10 |
| [14](issues/14-workbench-ps-page.md) | 补齐工作台和 PS 稿件页 | resolved | 13 |
| [15](issues/15-deployment.md) | 部署与上线准备 | ready-for-agent | 13 |
| [16](issues/16-page-layout.md) | 页面布局按原型调整 | resolved | 14 |
| [17](issues/17-theme.md) | 正式主题 | resolved | 16 |
| [18](issues/18-release1-gaps.md) | 发布 1 需求缺口与文档维护 | resolved | 17 |
| [19](issues/19-official-details-three-schools.md) | 官网信息补全：浸大、理大、城大 | resolved | 18 |
| [20](issues/20-ai-extract-lingnan-eduhk.md) | 岭南、教大用 AI 抽取 | resolved | 19 |
| [21](issues/21-empty-library-trial.md) | 空库端到端试用 | ready-for-human | 20、22、30 |
| [22](issues/22-choose-checklist-materials.md) | 发出申请材料清单前勾选适用的材料 | resolved | 20 |
| [23](issues/23-implementation-design-gaps.md) | 整理架构文档，补全实现设计 | resolved | — |
| [24](issues/24-data-scope.md) | 顾问只看自己负责的学生 | resolved | — |
| [25](issues/25-shared-queries-components.md) | 页面和问 AI 共用查询，业务组件 | resolved | 23、24、28、29 |
| [26](issues/26-two-scenes-become-rules.md) | 冲突核实与补充语言成绩改为规则 | resolved | — |
| [27](issues/27-parse-time-limit.md) | 文件解析的执行时限与子进程 | resolved | — |
| [28](issues/28-model-migration.md) | 现有模型迁移到新的元模型 | resolved | — |
| [29](issues/29-data-layer-redis.md) | 前端数据层与 Redis | resolved | 24 |
| [30](issues/30-same-name-students.md) | 同名学生的区分 | resolved | 24 |
| [31](issues/31-environments.md) | 测试环境与生产环境分开，虚构学生 | resolved | 21 |
| [32](issues/32-roles-permissions.md) | 兼任顾问和运营的账号，补全权限设计 | resolved | 31 |
| [33](issues/33-rbac.md) | 后端按授权表检查权限，页面按权限显示 | resolved | 32 |
| [34](issues/34-model-without-roles.md) | 业务模型去掉角色，AA 采集系统角色和权限 | resolved | 33 |
| [35](issues/35-mask-student-names.md) | 观测台隐去学生姓名（录入真实学生前） | resolved | 33 |
| [36](issues/36-accounts-and-roles.md) | 停用账号、越界访问留痕、按钮与区域按权限显示（录入真实学生前） | resolved | 35 |
| [37](issues/37-supervisor.md) | 主管角色：查看全部学生，修改仍限自己负责的 | resolved | 36 |
| [38](issues/38-observe-fixes.md) | 观测台：修正走查发现的问题，默认只看 AI 运行 | resolved | 37 |
| [39](issues/39-names-to-llm.md) | 发给大模型前学生姓名换成代号，显示时换回（录入真实学生前） | resolved（评测待重跑） | 40 |
| [40](issues/40-english-name.md) | 学生身份与英文姓名（录入真实学生前） | resolved（待走查） | — |
| [41](issues/41-run-retention.md) | 运行记录的原文到期删除（录入真实学生前） | resolved（待走查） | — |
| [42](issues/42-repeated-conditions.md) | 业务语义模型按元模型标准整理：重复的条件、关系（上线前） | resolved（待审阅；评测重跑在 11） | — |
| [43](issues/43-system-inventories.md) | 由代码生成各模块的清单（上线前） | resolved | — |
| [44](issues/44-tidy-documents.md) | 按标准整理现有文档，检查 PRD（上线前） | resolved（待用户看对照） | — |
| [45](issues/45-ask-ai-run.md) | 问 AI：继续与重试、完整判断、会话中的变化（上线前） | resolved（待走查；评测重跑在 11） | 40、39 |
| [46](issues/46-pending-items-by-cause.md) | 待核对项按原因分给不同的人处理（上线前） | resolved（待走查；Q-329 待审阅） | — |
| [47](issues/47-evaluation-attribution.md) | 评价记录、抽查、归因与考题、提问统计（上线前） | resolved（待走查；数值待确认） | 41、45 |
| [48](issues/48-requirements-by-applicant.md) | 各项要求按本地、非本地区分（上线前） | resolved（待走查；Q-331 待审阅） | — |
| [49](issues/49-hkbu-ps-length.md) | 浸大：从项目自己的网站补 PS 篇幅（上线前） | resolved | — |
| [50](issues/50-test-data-states.md) | 测试环境：让虚构数据覆盖各种状态（走查用） | resolved（待走查） | — |
| [51](issues/51-walkthrough-spot-and-steps.md) | 走查意见：抽查在详情中判断，工具写名称，出处不写进说明文字 | resolved（待走查；评测重跑在 11） | — |
| [52](issues/52-definition-retrieval.md) | 查定义的检索：选型、实验、归因和评测（上线前） | resolved（待审阅、待走查；评测重跑在 11） | — |
| [53](issues/53-retrieval-evaluation.md) | 检索评测：指标、重做比较、原因细分（上线前） | open（文档已写清；实验后置） | 52 |
| [56](issues/56-empty-values.md) | 空值写明是还没填写，条件查询的字段可以逐层写 | resolved（评测重跑在 11） | — |
| [57](issues/57-show-thinking.md) | 问 AI 显示思考内容，去掉进度条 | resolved（待走查） | — |
| [58](issues/58-repeated-questions.md) | 前后相似的两问由运营处理，未填写计入答不了 | resolved（待走查） | — |
| [59](issues/59-archive-students.md) | 归档、恢复和删除学生（上线前） | in-progress（模型在分支，原型待走查） | — |
| [60](issues/60-verify-parts.md) | 顾问核对申请批次、材料等分项（上线前） | open（做法已确认，先做原型） | — |

原定上线后的需求改到上线前（Q-304）。范围已确认，原型走查已通过（Q-305、Q-306），学生身份与英文姓名的业务语义模型变更已确认并在分支 `model/student-identity` 验证（Q-307），与代码同一次提交；第 6 步经用户同意跳过；现在讨论设计，失败与重试（Q-308）、上下文与缓存（Q-309）已定，运行记录（Q-310）已定，设计文档 `docs/design/implementation/modules/ask_ai/ask-ai-run.md` 待用户审阅；回答前检查全部规则、影响范围、会话中的变化已定（Q-314），见工单 45；归因和提问统计的设计待讨论。
