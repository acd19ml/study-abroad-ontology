# 底线：元模型要求的内容与口径约定

本文件有两个用途：

- 列出元模型中与定时任务相关的全部字段和关系，它们是抽取内容的底线；
- 列出遇到元模型口径问题时的约定。

任务文档末尾的“元模型覆盖对照”必须逐行覆盖下表中每个用反引号标出的字段路径，`validate_doc.py` 从本文件读取这份清单。元模型改版时，只改本文件，不重抽。

文档不按元模型的结构组织。元模型表达不了的内容（如 cron、分片、misfire）照样完整写在扩展维度里，下面的约定只影响覆盖对照和以后的映射。

## 字段清单

### Job 定时任务（系统按周期或被引用触发的后台业务处理任务）

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `Job.code` | 任务编码 | 来自调度配置制品的任务名 |
| `Job.name` | 业务人员可识别的中文名 | — |
| `Job.nameEn` | 英文名 | — |
| `Job.aliases` | 别名 | — |
| `Job.applicationCode` | 所属应用 | — |
| `Job.category` | 周期任务 PERIOD / 引用任务 REF | — |
| `Job.description` | 一句话：处理什么对象、完成什么、达到什么业务结果 | — |
| `Job.carrier` | 任务数据表 + 归属标志 | — |
| `Job.switchConfig` | 开关键 + 默认值 + 关闭的业务后果 | 答业务会怎样；借用他业务开关要标耦合 |
| `Job.scheduleSpec` | 调度登记列表 | — |
| `Job.processingLogic` | 执行步骤列表 | — |
| `Job.dataOperations` | 数据操作列表 | — |
| `Job.stateTransitions` | 状态迁移列表 | — |
| `Job.businessRules` | 业务规则列表 | — |
| `Job.relatedConfigurations` | 配置依赖列表 | — |
| `Job.potentialIssues` | 异常诊断列表 | — |
| `Job.tags` | 检索标签 | — |

### JobScheduleSpec 调度登记（全部从制品抽取，禁止从代码猜）

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobScheduleSpec.scheduleCode` | 登记编码 | — |
| `JobScheduleSpec.period` | 执行周期 | 秒数转人类可读 |
| `JobScheduleSpec.periodType` | fixedRate / fixedDelay | — |
| `JobScheduleSpec.concurrencyPolicy` | 上轮没跑完时怎么办 | 写含义，不只写取值 |
| `JobScheduleSpec.renterPolicy` | 全部租户 / 默认租户 | 语义挖到框架层，不抄字母 |
| `JobScheduleSpec.parameters` | key:类型:默认值 | 业务含义引用业务规则 |

### JobProcessingStep 执行步骤

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobProcessingStep.stepCode` | 步骤编码 | — |
| `JobProcessingStep.sequence` | 步骤顺序 | — |
| `JobProcessingStep.stepName` | 业务动作名 | — |
| `JobProcessingStep.description` | 查什么 → 判什么 → 执行什么 | 含分页、防丢页、停机检查点、无界风险 |

### JobDataOperation 数据操作

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobDataOperation.operationCode` | 操作编码 | — |
| `JobDataOperation.operationName` | 操作名称 | — |
| `JobDataOperation.targetEntity` | 表名或外部接口 | 外部标非本地表 |
| `JobDataOperation.readWrite` | 读、写、删 | 硬删显式标注不可恢复 |
| `JobDataOperation.operationContent` | 读什么条件、写什么字段、状态变化 | — |
| `JobDataOperation.frequency` | 每轮次数 × 批量 | — |
| `JobDataOperation.failureImpact` | 失败对业务数据的影响 | — |

### JobStateTransition 状态迁移（三方写入，每条必须写清谁触发）

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobStateTransition.transitionCode` | 迁移编码 | — |
| `JobStateTransition.fromState` | 起始状态 | — |
| `JobStateTransition.toState` | 目标状态 | — |
| `JobStateTransition.triggerBy` | 定时任务 / 常驻线程 / handler / 人工接口 | 必填 |
| `JobStateTransition.triggerCondition` | 触发时机 | — |
| `JobStateTransition.precondition` | 前置条件 | — |
| `JobStateTransition.postAction` | 后置动作 | — |

### JobBusinessRule 业务规则；JobConstrainedEntity 约束实体

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobBusinessRule.ruleKey` | 规则编码 | — |
| `JobBusinessRule.ruleName` | 规则名称 | — |
| `JobBusinessRule.ruleLogic` | 当什么条件则什么结果 | — |
| `JobBusinessRule.ruleResult` | 什么被阻断、滞留、清理 | — |
| `JobBusinessRule.preconditions` | 规则生效的前提 | — |
| `JobBusinessRule.applicableScenario` | 适用场景 | — |
| `JobBusinessRule.businessPurpose` | 业务目的 | — |
| `JobBusinessRule.scope` | STANDARD 标品 / TENANT 租户 | — |
| `JobBusinessRule.type` | 校验 / 约束 / 计算 / 聚合 | — |
| `JobBusinessRule.constrainedEntities` | 约束实体列表 | — |
| `JobConstrainedEntity.entityCode` | 实体编码 | — |
| `JobConstrainedEntity.entityName` | 实体名称 | — |
| `JobConstrainedEntity.description` | 规则对该实体的约束内容 | — |

### JobConfiguration 配置依赖

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobConfiguration.code` | 配置标识 | — |
| `JobConfiguration.configName` | 配置名称 | — |
| `JobConfiguration.configType` | 快码 / 值列表 / 配置项 / 其他 | — |
| `JobConfiguration.applicableScope` | 全局 / 租户 / 组织 / 业务单元 | — |
| `JobConfiguration.valueRange` | 取值及含义，含默认值 | — |
| `JobConfiguration.description` | 业务含义及控制行为 | 引用业务规则 |
| `JobConfiguration.misconfigurationImpact` | 配错的业务影响 | — |
| `JobConfiguration.pageCode` | 配置维护页面 | — |

### JobIssue 异常诊断（三类必答：入口校验失败、静默失败、静默滞留）

| 字段 | 含义 | 定义中的硬要求 |
|---|---|---|
| `JobIssue.issueCode` | 异常编码 | — |
| `JobIssue.issueName` | 异常名称 | — |
| `JobIssue.problem` | 触发步骤与条件，用户看到什么 | — |
| `JobIssue.cause` | 错误码或日志关键字，数据所处状态 | — |
| `JobIssue.errorCode` | 错误码 | 有显式码原样保留，无码写日志特征 |
| `JobIssue.solution` | 看哪里、改什么、能否等自动重试 | — |

### 特性与子特性下的定时任务摘要

结构相同，分别挂在业务特性和业务子特性上，各自都要覆盖。

| 字段 | 含义 |
|---|---|
| `FeatureScheduledTask.scheduleCode` | 特性内的任务编码 |
| `FeatureScheduledTask.scheduleName` | 任务业务名称 |
| `FeatureScheduledTask.schedule` | 调度周期 |
| `FeatureScheduledTask.taskContent` | 扫什么、做什么、结果，以及失败怎么办 |
| `FeatureScheduledTask.description` | 为什么需要定时执行、与实时处理的分工、业务价值 |
| `SubFeatureScheduledTask.scheduleCode` | 同上，挂在子特性上 |
| `SubFeatureScheduledTask.scheduleName` | 同上 |
| `SubFeatureScheduledTask.schedule` | 同上 |
| `SubFeatureScheduledTask.taskContent` | 同上 |
| `SubFeatureScheduledTask.description` | 同上 |

### 关系

| 关系 | 含义 |
|---|---|
| `BusinessFeatures-ASSOCIATION-Job` | 业务特性关联的定时任务。Job 自身没有出向关系，这是它在元模型中仅有的两条关系之一 |
| `BusinessSubFeatures-ASSOCIATION-Job` | 业务子特性关联的定时任务 |

## 口径约定

| 编号 | 问题 | 约定 |
|---|---|---|
| B01 | cron 型登记如何对应 periodType | periodType 标“不适用”；cron 原文和可读文字写在 A1 |
| B02 | 既有周期又能被触发的任务，category 取什么 | 取主触发方式，在第 2 节写明另一种 |
| B03 | 没有显式任务名时，code 取什么 | 全限定类名（加方法名），取法写“约定” |
| B04 | 调度参数、代码开关、配置表在 configType 中归哪类 | 都归 CONFIG_ITEM；快码归 LOOKUP |
| B05 | 无租户系统，或只改阈值的差异，scope / renterPolicy 怎么填 | 逻辑在标品代码中就标 STANDARD，阈值差异记在配置；无租户时 renterPolicy 标“不适用” |
| B06 | Job 的层级归属在定义中不一致 | 不影响抽取 |
| B07 | targetEntity 写表名，entityCode 写实体编码，口径不同 | 各按定义；实体编码无法确定时写表名，标“待关联” |
| B08 | 分片、失效转移、misfire 在元模型中没有字段 | 完整写在 A2～A4；覆盖对照中 concurrencyPolicy 引用 A2、A5 |
| B09 | 特性下摘要的 scheduleCode 是否沿用 Job.code | 沿用 |
| B10 | 任务挂到哪个特性 | 按共用核心表、同一代码包或模块、特性的页面或配置引用来判定，作为推断并写明依据 |
| B11 | 调度参数的登记值与代码缺省值不一致 | 两者都写，注明哪个生效 |
| B12 | 一个任务有多条登记 | 每条登记分别写，用登记编码区分 |
