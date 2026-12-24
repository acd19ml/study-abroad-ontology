# 设计阶段的未决项

> 历史记录，不再更新：计划改为按发布交付后（Q-169），未完成的事项由[发布 1 交付](../release1-delivery/map.md)和以后的发布承接。

2026-12-14 起，设计阶段（Q-120～Q-124）中提出但尚未确认或尚未完成的事项，全部记在这里，逐个解决。每项一个文件，解决后在文件末尾写 `## Answer`，把 Status 改为 resolved，并在下方“已决”中加一行。

另有两项切片 1 的待办在 [slice-1-delivery](../slice-1-delivery/issues/)：01 检索改进（越界 0 未达）、02 发布、试用与反馈闭环。业务含义的未决问题仍在 [PRD 第 9 节](../../docs/requirements/product-requirements-v0.1.md#9-未决问题)。

建议顺序：先答 01～12 和 13、16（都只需你表态，每项附了建议，可整批回复“按建议”或逐项改）；其余由 Agent 推进。

## 待你确认的设计结论

| 编号 | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [01](issues/01-bg-agent-evaluation.md) | 后台 agent 怎样评价 | grilling | resolved | — |
| [02](issues/02-attribution-order.md) | 坏例归因的顺序与裁决人 | grilling | resolved | — |
| [03](issues/03-ops-nav-and-user.md) | 观测台与运营闭环的位置和使用者 | grilling | resolved | — |
| [04](issues/04-reasoning-step-types.md) | 推理步骤的三类标注 | grilling | resolved | — |
| [05](issues/05-reasoning-graph-display.md) | 推理图的显示规则 | grilling | resolved | — |
| [06](issues/06-one-graph-three-places.md) | 同一张推理图用在三处 | grilling | resolved | — |
| [07](issues/07-streaming-rules.md) | 流式输出的交互规则 | grilling | resolved | — |
| [08](issues/08-component-sizes-states.md) | 微组件的三种尺寸与流式状态 | grilling | resolved | — |
| [09](issues/09-side-panel.md) | 推理图改为侧栏，侧栏作检视器 | grilling | resolved | — |
| [10](issues/10-session-context.md) | 会话关联业务对象 | grilling | resolved | — |
| [11](issues/11-session-visibility.md) | 会话的可见范围 | grilling | resolved | — |
| [12](issues/12-revision-c47.md) | 白皮书修订候选 C47：元模型决定前端组件集合 | grilling | resolved | — |
| [32](issues/32-permission-system.md) | 权限体系：角色 × 页面 × 数据范围 × 操作 | grilling | resolved | 11 |

## 模型缺口（设计中发现）

| 编号 | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [13](issues/13-check-policy-triggered.md) | 检查 PS、交顾问确认改为策略触发 | grilling | resolved | — |
| [14](issues/14-rule-on-result-state.md) | 规则引用活动的结果状态 | task | resolved | — |
| [15](issues/15-over-limit-undetermined.md) | 长度都未录入时“是否超长”不判定 | task | resolved | — |
| [16](issues/16-missing-preconditions.md) | 两项活动缺前置条件 | grilling | resolved | — |
| [17](issues/17-fixed-values-not-user-input.md) | 活动写入的固定取值不由用户选择 | task | resolved | — |
| [18](issues/18-titles-from-identity.md) | 页面标题按对象标识组成 | task | resolved | — |
| [34](issues/34-execution-level.md) | 业务活动的执行等级（AI 可否代办、是否需确认） | task | resolved | — |
| [31](issues/31-check-items-modeling.md) | 检查意见的逐条记录怎样建模；通用初稿的检查状态 | task | resolved | — |

## 设计待办

| 编号 | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [19](issues/19-relayout-graph-for-panel.md) | 侧栏里的推理图重新排版 | task | resolved | 09 |
| [20](issues/20-streaming-multi-turn.md) | 画板 9 补多轮追问 | task | resolved | 07, 10 |
| [21](issues/21-observe-by-session.md) | 观测台和运行详情按会话分组 | task | resolved | 11 |
| [22](issues/22-catalogue-remaining-kinds.md) | 微组件目录补齐其余类别 | task | resolved | 08 |
| [33](issues/33-apply-resolved-to-design.md) | 按已决项修改设计稿（01、03～10 起，持续追加） | task | resolved | — |
| [23](issues/23-walkthrough-and-ps-page.md) | 走查设计稿，之后细化 PS 稿件页 | grilling | resolved | — |

## 后续工程（设计定稿后）

| 编号 | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [24](issues/24-step-events-api.md) | 按步骤推送事件的接口 | task | needs-triage | 07, 08 |
| [25](issues/25-openapi-draft.md) | 假接口整理为 OpenAPI 草案 | task | needs-triage | 23 |
| [26](issues/26-backend-architecture.md) | 后端架构 | task | needs-triage | 25 |
| [27](issues/27-adr-0003-section-5.md) | 修改 ADR 0003 第 5 节 | task | resolved | 23 |
| [28](issues/28-prototype-code-fate.md) | 未提交的代码原型的去留 | grilling | resolved | — |

## 方法论

| 编号 | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [29](issues/29-batch-adopt-c41-c46.md) | 成批采纳修订候选 C41～C50 | grilling | resolved | — |
| [30](issues/30-early-leftovers.md) | 早期遗留的待确认项 | task | resolved | — |

## 已决

| 编号 | 结论 | 记录 |
|---|---|---|
| 01 | 后台结果逐条处理，评价随处理产生；不处理不计入质量 | Q-126 |
| 16 | 前置条件只防错；交顾问确认要求当前版本，录入核对确认要求还没递交 | Q-138 |
| 02 | 线上归因加“反馈不成立”“业务数据”两层在前；AI 初归因、用户确认 | Q-127、C48 |
| 03 | 同一应用、“运营”组按角色显示；新增“模型负责人”；顾问端“我的反馈” | Q-128 |
| 04 | 步骤分读取、系统、AI 三类；只有 AI 用紫色；无依据的句子标出并计入越界 | Q-129 |
| 05 | 按类别着色；未用到的元素问 AI 默认隐藏、观测台默认显示；回放只在观测台 | Q-130 |
| 06 | 同一组件三处不同默认；依据挂在每条意见上；问 AI 与后台结果用侧栏，观测台用整页 | Q-131 |
| 07 | 确定的先给、慢的后给；停止不计入评价；出错分缺信息和执行失败；离开页面生成继续 | Q-132 |
| 08 | 三种尺寸，业务页面同用；六种状态按类别取用 | Q-133 |
| 09 | 第一个节点出现时侧栏弹出；标签“推理”“依据”；按问切换 | Q-134 |
| 10 | 问 AI 是统一入口、与页面并存；对话中用组件选对象，形成焦点，指代按焦点解释 | Q-135 |
| 11 | 会话只自己可见；模型负责人在观测台只读看整段；删除只隐藏；暂不分享 | Q-136 |
| 12 | C47 按五点记入，第 6 章和 10.7 | Q-137 |
| 28 | 检查脚本修正进 main；页面原型和假接口存分支 proto/ui-pages | Q-139 |
| 19～22、33 | 设计稿按已决项修改并发布，待走查（23） | 设计稿 1797306297-2642 |
| 32 | 四类伤害原则；记录归机构、凭负责关系查看；运行记录不考核顾问；AI 权限为交集 | Q-140、C50 |
| 13 | 规则检查在录入计数时触发，内容检查在新版本产生时触发，之后自动交顾问确认 | Q-126 |
| 29 | C44 并入 C50；8 条写入白皮书 v3.10；C46 暂缓待 14 | Q-141 |
| 34 | AI 活动按把关时点定执行等级；确定性工作归“系统”；项目建议可由 AI 起草；删去 initiated_by | Q-142、C51 |
| 31 | 检查意见成为对象，逐条记录处理；对 AI 的评价放平台；通用初稿为“不检查长度” | Q-143、C52 |
| 14 | 超长规则改为 PS 版本的不变量；C46 改写为约束位置的说明 | Q-144、C46 |
| 15 | 计数未录入时“是否超长”为不判定，已超出的照样为是 | Q-145 |
| 17、18 | 活动的固定写入用 post.fixed 标出；PS 稿件两种备选标识，标题组成随切片 2 前端 | Q-146、C53 |
| 30 | 阈值、首个切片已由 Q-071、Q-114 定；就绪与完成定义挪到切片 1 待办 02 收尾 | 用户 2026-12-15 |
| 23 | PS 稿件页单独一页：正文与意见定位、版本对比、下一步；上传任意格式先解析再核对 | Q-147、设计稿 1797316337-442b |
| 27 | ADR 0003 第 5 节改为页面按任务设计、模型核对，增加微组件与问 AI 约定 | ADR 0003 |
