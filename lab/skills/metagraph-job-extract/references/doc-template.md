# 标准文档 jobs/<清单编号>.md

格式来自企业《定时任务业务语义标准》（V0.3 评审稿）。第一章是结构化信息，用 YAML 写结论；其余各章逐条展开。字段名、枚举和标题照写，不增加标准之外的内容。证据写在同名的证据文件中，见 [evidence-template.md](evidence-template.md)。

`scripts/standard.py` 按本文件校验，各字段的含义和来源见 [concepts.md](concepts.md)。改动时两边同步，并登记到 [standard-changes.yaml](standard-changes.yaml)。

## YAML 与章节的对应

| YAML | 章 | 小节标题 | 每节必写的要点 |
|---|---|---|---|
| 主类字段 | 二 | 固定四节，后两节按字段有无 | — |
| `scheduling` | 三 | `## 3.1 【scheduleKey】短名` | 启动时间、处理范围、生效情况 |
| `parameters` | 四 | `## 4.1 【code】name` | 作用、取值、不传时 |
| `relatedEntities` | 五 | `## 5.1 【tableName】entityName` | 在任务中的作用、用到的数据、与其他数据的关系 |
| `relatedConfigurations` | 六 | `## 6.1 【configKey】configName` | 控制什么、怎样匹配、各取值的结果、未配置或配错 |
| `processingLogic` | 七、八、九 | 第九章 `## 9.1 步骤名称` | — |
| `dataOperations` | 十 | `## 10.1 【code】name` | 实体与操作、操作条件、频次、失败影响 |
| 无 | 十一 | `## 11.1 起始状态 → 目标状态` | 触发方、触发条件、生效时点、后续影响 |
| `potentialIssues` | 十二 | `## 12.1 【problemKey】problemName` | 现象、发生条件、错误码、数据状态、怎么处理 |
| 无 | 十三、十四 | 第十三章固定四节 | — |

- YAML 列表有几项，对应的章就有几节，编码、名称和顺序都一致。
- 列表都要写出来，没有就写 `[]` 并省略对应的章，其余章的编号不变；在证据文件说明是查过没有，还是缺来源。
- 第八章只在有分支、循环或失败路径时写，用 Mermaid。没有状态变化就省略第十一章。
- YAML 每个字段一两句话；条件、过程和例外写在正文。两边不能矛盾，正文也不照抄。
- 每一节单独拿出来也要读得懂，不写“同上”。

## 完整样例

````markdown
# 一、结构化信息

```yaml
code: TASK_LIB_SEND_INVOICE          # 必填。优先用已登记的编码；新建用 TASK_应用_业务动作，不含时间、组织、类名
name: 待寄发票自动安排寄送            # 必填。业务对象＋处理动作
nameEn: Schedule Invoice Delivery    # 已登记的英文名
description: 每天为到了寄送日的待寄发票安排寄送，没有地址的跳过并等待补充   # 必填。目的、触发方式、范围、关键条件、结果和必要的例外
aliases: [发票寄送]                   # 已确认的简称、旧名、调度配置中的显示名
tags: [发票, 寄送]
productCode: LIB_PRODUCT              # 只取自登记资料，没有就省略
applicationCode: LIB                  # 必填。承担业务处理的应用，不是调度平台
businessObject: BO_INVOICE            # 业务对象编码，不是实体编码或表名；只取自登记资料，没有就省略
taskType: BILLING                     # 只取自企业的分类字典，没有就省略；不写 CRON 或框架名
category: PERIOD                      # PERIOD 按周期执行；REF 没有自己的周期，由其他流程触发。触发方式未知就省略并写缺口
carrier: 发票表，待寄送的由本任务处理，已作废的由运维页面处理   # 任务数据在哪，凭什么区分各处理方
switchConfig: lib.invoice.send.enabled，默认打开；关闭后发票不再寄出   # 开关键、默认值、关闭的业务后果、牵连的其他业务
scheduling:                           # 每条计划一项
  - scheduleKey: send-invoice-north   # 必填。优先用调度配置中的任务名
    scheduleType: CRON                # 必填。CRON、FIXED_RATE、FIXED_DELAY、ONE_TIME、CALENDAR、OTHER
    scheduleExpression: '0 0 2 * * ?' # 原样，加引号；间隔带单位；占位符保留并写明未解析
    scheduleDescription: 北区每天凌晨 2 点启动，为代码默认值   # 必填。注明默认、已配置或待确认
    timeZone: Asia/Shanghai           # 有依据才写
    configurationSource: 应用配置 jobs.yaml   # 必填。代码默认、应用配置、调度平台或外部编排，加位置
    enabled: true                     # 有依据才写；只表示配置启用
    parameterBindings: {orgCode: NORTH}   # 键是 parameters 中的 code；只写本计划的取值
parameters:                           # 任务真正用到的输入
  - code: orgCode                     # 必填。实际参数名或完整路径
    name: 组织                        # 必填
    description: 限定处理哪个组织的发票   # 必填
    dataType: String                  # 必填。入口实际解析的类型和格式
    required: false                   # 规则明确时写
    defaultValue: ALL                 # 固定默认值，保留类型；算出来的写在正文
    valueRange: 组织编码，或 ALL 代表全部
relatedEntities:                      # 直接读写的业务数据表，一张主表一项
  - tableName: lib.invoice            # 必填。SQL 中的实际表名，小写，有 schema 就带上；只知道对象名时写 object:对象名
    entityName: 发票                  # 必填。依次取登记名称、表注释、代码注释，都没有时归纳
    entityCode: Invoice               # 只取自实体清单；没有清单或没匹配上就省略，不用类名代替
    extensionTables: [lib.invoice_ext]    # 随主表读写的扩展表，不单独成项
    roles: [TARGET, CRITERIA, RESULT] # 必填。TARGET、CRITERIA、RESULT、REFERENCE
    access: READ_WRITE                # 必填。READ、WRITE、READ_WRITE，与 dataOperations 一致
    keyAttributes: [status, address]  # 数据库字段名
    description: 本任务挑选并更新的对象   # 必填
relatedConfigurations:                # 会改变是否处理、处理哪些或怎样处理的配置
  - configKey: lib.invoice.send.enabled   # 必填。真实的键，不写常量名；快码写分类编码
    configName: 发票寄送开关           # 必填
    configType: CONFIG_ITEM           # 必填。LOOKUP、VALUE_LIST、CONFIG_ITEM、OTHER
    applicableScope: 全局             # 有依据才写；按多个维度匹配时写全
    valueRange: true 寄送，false 不寄送，未配置按 true   # 必填。含未配置时的默认
    description: 控制任务是否安排寄送，启动时读取一次   # 必填
    misconfigurationImpact: 误关后发票一直不寄出，没有失败记录   # 必填
    pageCode: PAGE_LIB_CONFIG         # 有依据才写
processingLogic:
  logicKey: LOGIC_LIB_SEND_INVOICE    # 必填
  logicName: 逐张检查地址并安排寄送    # 必填
  description: 选出待寄送的发票，逐张检查地址，有地址的更新为已安排   # 必填
  tags: [地址检查, 逐张提交]
dataOperations:                       # 对一个实体的一种读、写或删为一项
  - code: OP_READ_INVOICE             # 必填。OP_动作_对象
    name: 读取待寄发票                # 必填
    tableName: lib.invoice            # 必填。引用 relatedEntities
    action: READ                      # 必填。READ、INSERT、UPDATE、DELETE
    description: 选出待寄送的发票      # 必填
    tags: [发票]
  - code: OP_UPDATE_INVOICE
    name: 更新发票寄送状态
    tableName: lib.invoice
    action: UPDATE
    description: 把有地址的发票改为已安排
potentialIssues:                      # 一种能识别的问题为一项
  - problemKey: ISSUE_NO_ADDRESS      # 必填。ISSUE_问题
    problemName: 发票一直没有寄出      # 必填
    errorCode: LIB-1001               # 有依据才写，原值
    description: 没有地址的发票每次都被跳过   # 必填
    tags: [地址缺失]
```

# 二、业务概述

## 2.1 业务目的
让客户按时收到发票。到了寄送日的发票由系统自动安排寄送。

## 2.2 触发与前提
按计划每天执行，时间见第三章。寄送开关打开时才处理。

## 2.3 数据载体与归属
待寄送的发票由本任务处理，已作废的由运维页面处理。

## 2.4 装配开关
打开时正常寄送。关闭后发票停在待寄送，重新打开后的下一次运行会补上。没有发现其他业务使用这个开关。

# 三、调度计划

## 3.1 【send-invoice-north】北区每日寄送

**启动时间**　每天凌晨 2 点，Asia/Shanghai 时区，为代码默认值，实际生效值未核实。

**处理范围**　只处理北区的发票。

**生效情况**　应用配置中为启用。

**限制条件**　没有发现业务日历或并发限制。

# 四、任务参数

## 4.1 【orgCode】组织

**作用**　限定只处理哪个组织的发票。

**取值**　组织编码，或 ALL 代表全部。

**不传时**　按 ALL 处理全部组织。传空串与不传相同。

**优先级**　计划中写的值优先于程序默认值。

# 五、关联实体与表

## 5.1 【lib.invoice】发票

**在任务中的作用**　任务挑选并更新的对象，一条记录是一张发票。

**用到的数据**　状态用来挑选，地址用来判断能否寄送，处理后更新状态。

**与其他数据的关系**　没有关联其他业务数据。

**其他处理方**　运维页面可以作废待寄送的发票。

# 六、关联配置

## 6.1 【lib.invoice.send.enabled】发票寄送开关

**控制什么**　任务启动时读取，决定本次是否处理。

**怎样匹配**　全局一个值，不区分组织。

**各取值的结果**　true 正常处理，false 直接结束。

**未配置或配错**　未配置按 true 处理。误关后发票一直不寄出，没有报错或失败记录。

**当前值与维护位置**　生产环境当前值未核实。

# 七、数据处理范围
每次处理所选组织中全部待寄送的发票，判断条件见 RULE_LIB_INVOICE_ADDRESS。写明以哪个时刻为准、边界是否包含、
空值怎样处理、处理前是否再查一次，以及排序、分批和去重。没有符合条件的发票时正常结束。

# 八、业务处理流程图

```mermaid
flowchart LR
  A[待寄送的发票] --> B{有地址}
  B -- 是 --> C[安排寄送]
  B -- 否 --> D[跳过]
```

# 九、详细业务处理逻辑

## 9.1 挑选并安排寄送
按实际顺序写输入、动作、判断和去向，区分每条、每批和整个任务。

#### 【RULE_LIB_INVOICE_ADDRESS】没有收件地址不寄送

| 属性 | 内容 |
|---|---|
| 规则描述 | 没有收件地址的发票本次不寄送 |
| 规则分类 | VALIDATION |

##### 规则内容

**适用条件**　每张待寄送的发票。

**规则内容**　发票须有收件地址。

**补充口径**　地址为空串视为没有。单位、精度、比较时点和例外也写在这里。

**规则结果**　有地址的安排寄送；没有的跳过本张，不影响其他发票。

**错误信息与算例**　有依据时才写。

##### 关联实体属性

| 实体编码 | 实体名称 | 属性编码 | 属性名称 | 属性类型 | 参与说明 |
|---|---|---|---|---|---|
| Invoice | 发票 |  | 收件地址（address） | String | 不能为空 |

# 十、数据操作

## 10.1 【OP_READ_INVOICE】读取待寄发票

**实体与操作**　读取发票的状态和地址。

**操作条件**　发票为待寄送。

**频次**　每次运行一次。

**失败影响**　任务结束，发票不变。

## 10.2 【OP_UPDATE_INVOICE】更新发票寄送状态

**实体与操作**　修改发票的状态。

**操作条件**　RULE_LIB_INVOICE_ADDRESS。

**频次**　每张一次。

**失败影响**　本张回滚，仍为待寄送。

# 十一、状态变化

## 11.1 待寄送 → 已安排

**触发方**　本定时任务。

**触发条件**　满足 RULE_LIB_INVOICE_ADDRESS。

**生效时点**　每张发票单独提交后生效。

**后续影响**　不再被本任务选中。

# 十二、特殊场景及异常处理

## 12.1 【ISSUE_NO_ADDRESS】发票一直没有寄出

**现象**　发票长期停在待寄送。

**发生条件**　发票没有地址，只影响这一张。

**错误码**　LIB-1001。

**数据状态**　发票不变。

**怎么处理**　补上地址后，下次运行会处理。由哪个角色负责未核实。

# 十三、重跑与恢复

## 13.1 失败影响范围
只影响出错的一张，已提交的保留。

## 13.2 能否重新执行
可以，每次都重新挑选待寄送的发票。

## 13.3 是否自动重试
程序内没有。调度平台是否重试未核实。

## 13.4 重复执行的影响
已安排的不会再被选中，不会重复寄送。

# 十四、执行结果及业务影响
有地址的发票变为已安排。区分完成、部分完成、失败和正常跳过；写明后续谁使用、触发什么、哪些下游结果没有核实。
````

## 填写要求

- 没有标“必填”的字段，不适用或没有依据就整行省略，不写“未知”“无”。
- 必填内容查不到时也省略，在证据文件中把该位置写成“待核实”并列入缺口，状态写“部分完成（缺来源）”。类型未知不写 OTHER。
- 产品、业务对象、任务业务类型和实体编码只能取自登记资料，填了就必须有“登记资料”类证据；没有就省略，不算缺必填内容。
- 正文的固定要点不能省，查不到写“未核实”和缺什么。按需的要点没有内容就不写：限制条件、优先级、其他处理方、当前值与维护位置。
- 计划缺时区或启用状态时，证据文件写明缺口，如位置 `scheduling.send-invoice-north.timeZone`。
- 不同环境或版本的计划分开写。无法判断是不是同一条时，保留两条并标“存在冲突”。
- 各计划的取值、程序默认值、人工补跑的输入分开写。
- 控制任务是否装配或执行的总开关写 `switchConfig`，同时登记在 `relatedConfigurations`。
- 不报错但停住的情况（IS-STALL）和没人知道的失败（IS-SILENT）也要列入 `potentialIssues`。
- 任务、计划、参数、实体、配置、规则、数据操作和异常的编码跨版本沿用。重做时先看旧文档。

规则的写法：

- 属性可用“规则描述、规则分类、规则颗粒度、适用范围、标签”，前两项必填。分类：VALIDATION、CONSTRAINT、CALCULATION、ASSIGNMENT。颗粒度：ATTRIBUTE、ENTITY、ACTIVITY、OTHER。适用范围：STANDARD、TENANT，有依据才写。
- “适用条件”“规则内容”“规则结果”必填，结果要分别写命中和未命中。
- SQL 的筛选条件也是规则，写在选数步骤下，见 [where-to-look.md](where-to-look.md)。
- 判断、公式和例外只写在规则中，其他章节引用规则编码。用到配置的，写出 `configKey`。
- “关联实体属性”不涉及就省略整节；实体编码和属性编码只取自登记资料，没有就留空，数据库字段名写在属性名称后的括号里。

正文用业务语言。类名、状态原值和方法名写到证据文件第 5 节。可以出现原值的只有：YAML 中的字段、各项的编码、第五章的表名、第六章的配置键、第十二章的错误码和“关联实体属性”中的编码。
