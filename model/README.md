# 元模型标准

本文是业务语义模型的唯一书写标准：有哪些元素、字段、关系和校验规则。设计理由、构建流程和消费方式见[语义模型架构](../docs/design/architecture/semantic-model.md)。标准与 `validate.py` 同时修改。

## 1. 文件

| 文件 | 内容 |
|---|---|
| `contexts/apply/value.yaml` | 限界上下文、价值流、业务流、业务能力 |
| `contexts/apply/objects.yaml` | 业务对象、业务事实、对象关系 |
| `contexts/apply/activities.yaml` | 业务活动、事件 |
| `contexts/apply/rules.yaml` | 约束规则、计算规则、策略 |
| `contexts/apply/scenes.yaml` | 决策场景与方案，场景识别规则、方案启用规则 |
| `contexts/apply/maps.yaml` | 方案到逻辑工具的对应 |
| `contexts/apply/roles.yaml` | 角色 |
| `contexts/apply/terms.yaml` | 业务术语与元素的对应；定义写在根目录 `GLOSSARY.md` |
| `cases.yaml` | 关键例子：给定条件和期望结果 |
| `coverage.yaml` | 需求条目与元素的对应 |

| 脚本 | 作用 |
|---|---|
| `validate.py` | 校验模型，运行关键例子 |
| `expr.py` | 受限表达式的求值，校验和运行时共用 |
| `projection.py`、`semantic_index.py` | 生成投影及其中的检索索引 |
| `tables.py`、`states.py` | 生成数据表明细和状态机文档 |

生成脚本带 `--check` 时只核对生成结果与仓库中的文件是否一致。

## 2. 通用字段与编号

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | `类型前缀.上下文.名称`，小写英文和下划线；限界上下文和价值流只有前两段。启用后不改、不复用 |
| `name` | 是 | 业务名称 |
| `status` | 是 | `draft` 草稿；`active` 生效；`deprecated` 停用 |
| `refs` | 是 | 出处：PRD 编号（`BR-nn`、`US-nnnn`、`US-nnnn-ACn`）或事实源编号（`Bnn`、`Q-nnn`、`C`） |
| `description` | 否 | 其他字段不能表达的说明 |
| `untested` | 否 | 没有验收问题检验该元素的原因 |

| 元素 | 前缀 | 元素 | 前缀 |
|---|---|---|---|
| 限界上下文 | `ctx` | 规则 | `rule` |
| 价值流 | `vs` | 策略 | `pol` |
| 业务能力 | `cap` | 事件 | `evt` |
| 业务流 | `flow` | 角色 | `role` |
| 业务对象 | `obj` | 业务术语 | `term` |
| 对象关系 | `rel` | 决策场景 | `scn` |
| 业务事实 | `fact` | 方案 | `plan` |
| 业务活动 | `act` | 逻辑工具 | `tool` |
| 扩展点 | `ext` | | |

记录属性、状态和取值没有独立的 `id`，用所属元素内唯一的 `key` 标识，写法为 `obj.apply.ps_version/word_count`、`obj.apply.ps_version/status=check_passed`（[ADR 0002](../docs/adr/0002-stable-member-keys-and-evolution.md)）。

## 3. 元素字段

各表不重复通用字段。标“可选”的以外均须填写。

### 3.1 业务范围

| 元素 | 字段 |
|---|---|
| 限界上下文 | `scope` 范围说明 |
| 价值流 | `outcome` 业务结果；`flows` 包含的业务流 |
| 业务能力 | `description` 职能；`boundary` 不提供或未定义的内容 |
| 业务流 | `value_stream` 所属价值流；`main_object` 主对象；`activities` 有序的业务活动；`start`、`end` 起点和终点状态，持续进行的流程可为空 |
| 角色 | `kind`：`human` 人、`agent` AI、`system` 系统 |

### 3.2 业务对象

| 字段 | 说明 |
|---|---|
| `identity` | 业务上唯一确定一个实例的属性组合 |
| `attributes` | 可选，记录属性 |
| `states` | 可选，状态及转换 |
| `extension_points` | 可选，扩展点 |
| `retired_keys` | 可选，已停用、不得复用的成员编号 |
| `maintained_by` | 可选，不由业务活动写入时的维护来源，如“学校配置” |

**记录属性**

| 字段 | 说明 |
|---|---|
| `key`、`name` | 编号和名称 |
| `type` | 文本、数值、日期、时间、枚举、列表、文件、角色、引用 |
| `values` | 枚举必填，每个取值有 `key` 和 `name` |
| `meaning` | 可选，名称不足以说明含义时填写 |
| `when_empty` | 可选，未录入时的含义 |
| `recorded_by` | 可选，没有业务活动写入时，直接录入它的角色 |

**状态**：`key` 固定为 `status`；`values` 取值；`initial` 初始状态；`note` 说明；`transitions` 转换列表，每项含 `from`、`to`、`by`（触发的业务活动）、`refs`，有条件时加 `when` 和 `when_check`。

**扩展点**

| 字段 | 说明 |
|---|---|
| `kind` | 计算钩子、外部适配、大模型调用 |
| `serves` | 调用它的业务活动 |
| `implements` | 它实现的规则或业务事实；没有时填写 `meaning` |
| `input`、`output` | 签名，类型为属性类型、对象或“对象.成员”；多个值写成单元素列表 |
| `varies_by` | 可选，有多套实现时的区分依据，如学校 |
| `on_failure` | 失败时的业务处理 |

### 3.3 对象关系

| 字段 | 说明 |
|---|---|
| `from`、`to` | 起点和终点对象 |
| `kind` | `composition` 组合：成员随所属对象存在；`reference` 引用：指向独立存在的对象；`association` 关联：两个独立对象之间的关系 |
| `cardinality` | 基数，如 `1:n`、`n:1`、`n:m`、`1:0..1` |
| `deferred_to` | 可选，写入该关系的活动所在的后续发布 |

### 3.4 业务事实

| 字段 | 说明 |
|---|---|
| `of` | 所属对象 |
| `values` | 可能的取值；留存的事实须带编号 |
| `rule`、`expr` | 口径的文字和受限表达式 |
| `when_missing` | 数据缺失时的取值 |
| `retained` | 是否保存判定结果；否则使用时计算 |
| `basis`、`rejudge_on` | 可选，留存时记录的依据和触发重新判定的事件 |
| `params` | 可选，见第 4 节 |

### 3.5 业务活动与事件

| 字段 | 说明 |
|---|---|
| `capability` | 所属业务能力 |
| `inputs`、`outputs` | 输入和输出 |
| `pre`、`pre_check` | 前置条件的文字和受限表达式；没有前置条件时 `pre` 写明 |
| `post` | 执行结果，见下表 |
| `role`、`confirmed_by` | 执行角色；确认角色可选 |
| `execution_level` | AI 参与的程度：自动执行、执行后复核、执行前确认、仅人工。执行角色为系统时不填 |
| `params` | 可选，见第 4 节 |
| `acts_on` | 可选，作用对象不能从输出对象确定时填写 |

| `post` 字段 | 说明 |
|---|---|
| `effect` | 结果说明 |
| `attributes` | 可选，写入的全部记录属性；多对多关系写“对象.关系名称” |
| `fixed` | 可选，由系统写入的固定值 |
| `emits` | 可选，产生的事件 |
| `removes` | 可选，可能删除的对象 |

状态转换只写在对象的 `states` 中，活动不重复写。

**事件**：`payload` 携带的数据。产生事件的活动由活动的 `emits` 推出，不在事件上重复写。

### 3.6 规则

| 字段 | 说明 |
|---|---|
| `use` | `constraint` 约束；`calculation` 计算；`recognize` 识别决策场景；`enable` 启用方案 |
| `applies_to` | 约束和计算必填，作用的活动、对象或事实 |
| `condition`、`check` | 条件的文字和受限表达式；不能写成表达式的只写文字 |
| `result` | 约束：`deny` 拒绝、`flag` 提示、`escalate` 转人工、`allow` 允许；计算：计算方法；识别和启用：决策场景或方案的编号 |
| `strength` | 约束必填，`normative` 表示强制执行 |
| `scope` | 可选，`逐项` 表示只剔除违反的项，默认拦截整次活动 |
| `protects` | 可选，规则保护的对象与作用对象不同时填写 |
| `enforced_by` | 可选，条件与某活动的前置条件相同，由该前置条件执行 |
| `params` | 可选，见第 4 节 |

约束按写入后的数据求值。如果条件读取本活动正在改变的状态，应写成前置条件，并用 `enforced_by` 指向该活动。

### 3.7 策略

| 字段 | 说明 |
|---|---|
| `trigger` | 触发事件（一个或多个），或定时 |
| `schedule` | 定时策略的周期 |
| `when`、`when_check` | 可选，触发条件的文字和受限表达式 |
| `then` | 执行的业务活动或进入的决策场景 |

### 3.8 决策场景、方案与逻辑工具

决策场景的 `plans` 列出候选方案。规则能确定结果的情况不建决策场景。

| 方案字段 | 说明 |
|---|---|
| `tradeoff` | 取舍 |
| `selection` | 选定方式：`human` 人选定；`ai` AI 推荐；`default` 默认 |
| `chosen_by`、`guidance` | 由人选定时必填：决策角色、判断指引 |
| `outside` | 可选，在系统外办理的内容 |

执行类逻辑工具与业务活动一一对应，由活动推出，不手写。`maps.yaml` 只记录方案办理哪些逻辑工具（`kind: plan_tool`）。查询类逻辑工具在代码中登记，见 [agent 架构](../docs/design/architecture/agent.md)第 4 节。

### 3.9 业务术语

`definition` 指向 `GLOSSARY.md`；`aliases` 别名，须与 `GLOSSARY.md` 一致；`maps_to` 对应的元素。

## 4. 条件与引用

- 受限表达式的语法见 [ADR 0001](../docs/adr/0001-restricted-expressions.md)。
- 引用写“对象名称.成员名称”，如 `申请.待递交`；成员为状态、记录属性、标识、业务事实或关联对象。
- 模型中没有的输入写成 `参数.名称`，在 `params` 中声明来源：`by: 调用方输入` 或 `by: AI 理解`。
- 一项定义只写在所属元素上，其他位置引用编号或名称。

## 5. 校验

```
python3 model/validate.py
```

不调用大模型。存在错误时返回非零退出码，合入检查不通过。

| 类别 | 校验内容 |
|---|---|
| 结构与编号 | 必填字段齐全；编号格式正确、唯一；停用的成员编号没有复用 |
| 引用 | 引用的元素、成员和出处存在；术语别名没有歧义 |
| 业务对象 | 标识可以解析；组合成员的归属正确；状态均可到达，转换由活动触发；属性有写入来源 |
| 规则与口径 | 约束规则字段完整；表达式只引用已有概念；关键例子的计算结果与期望一致 |
| 活动与角色 | 执行角色、确认角色和执行等级完整 |
| 决策场景 | 识别规则、候选方案和启用规则完整 |
| 扩展点 | 声明完整，与总架构第 10 节一致 |
| 需求覆盖 | 范围内的需求条目都对应到元素，或说明不属于业务定义 |

没有活动写入的对象、属性或多对多关系以提示列出，不计为错误。验收问题与元素的依据对应存放在 `evals/golden/`，与题目分开；校验脚本统计其覆盖率。

## 6. 修改元模型

新增或修改元素类型、字段和关系时，同时修改本文、`validate.py` 和投影生成脚本，并在需要时修改读取投影的程序。只有现有元素不能表达业务含义时才修改元模型。
