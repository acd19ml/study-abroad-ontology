# 业务语义模型（草稿）

首个场景的业务语义模型，按[统一元模型 v0.1](../docs/standard/metamodel-draft-v0.1.md)和白皮书第 5 章编写。范围、载体、验证和审阅方式见 `questions.md` 的 Q-098。

- 全部元素目前为 `draft`，分三批经用户审阅后改为 `active`。
- 元素的 `refs` 指向 PRD 编号（`BR-nn`、`US-nnnn`、`US-nnnn-ACn`）和事实源（`Bnn`、`Q-nnn`、`C`）。模型不是新的事实源：内容都从 PRD 推出，推断处在说明中标“待确认”。
- 术语的定义只在根目录 `GLOSSARY.md`，`terms.yaml` 只登记术语与元素的对应。
- YAML 是第三步的草稿载体；消费方式的骨架按能力确定（白皮书 6.2），第四步只验证读模型能力是否达标（Q-106）。

## 文件

| 文件 | 内容 |
|---|---|
| `contexts/apply/value.yaml` | 限界上下文、价值流、业务流、业务能力（含只登记边界的能力） |
| `contexts/apply/objects.yaml` | 业务对象（状态、记录属性）、业务事实、对象关系 |
| `contexts/apply/activities.yaml` | 业务活动、事件 |
| `contexts/apply/rules.yaml` | BA-L1 规则（用途为约束、计算）、策略 |
| `contexts/apply/scenes.yaml` | BA-L2 决策场景与方案，以及场景识别规则、方案启用规则（白皮书 v4.1，5.6） |
| `contexts/apply/maps.yaml` | 映射边：方案 → 逻辑工具（逻辑工具由业务活动一对一推出，不手写；Q-165） |
| `contexts/apply/roles.yaml` | 角色 |
| `contexts/apply/terms.yaml` | 术语与元素的对应 |
| `validate.py` | 白皮书 5.8 的校验、正反例题、金标依据覆盖率与能力解锁 |
| `expr.py` | 受限表达式的求值器（ADR 0001） |
| `tables.py` | 从 BA-L1 生成发布 1 的数据表明细与物理 ER 图（`docs/design/generated/data-tables.md`）；`--check` 核对一致（Q-204） |
| `states.py` | 从 BA-L1 生成状态转换表与状态图（`docs/design/generated/states.md`）；`--check` 核对一致（Q-208） |
| `cases.yaml` | 受限表达式的正反例题，由 `validate.py` 运行 |

## 写法约定

- 一个事实只写在它所属的元素上（白皮书 5.3）：术语定义在 `GLOSSARY.md`，属性和取值的含义在属性上，约束在规则上，口径在业务事实上，选择依据在方案的 `guidance` 上；活动的效果只写做什么。其他元素需要时引用（ID 或加引号的名称），不复述；读取时由语义服务组合。
- 状态转换只写在对象的 `states` 上，活动不重复写；活动的 `post.attributes` 列出写入的全部记录属性。属性上的 `recorded_by` 只用于没有已建模活动写入、由角色直接录入的属性。
- 后置属性可写“对象.关系名称”，表示写该对象出发的多对多引用关系；`post.removes` 列出活动可能删除的对象（Q-239）。不由活动写入、由配置维护的对象写 `maintained_by`（如“学校配置”），写入闭合检查不再提示它。写入它的活动在以后发布的关系写 `deferred_to`（如“发布 2”），提示中单列为推迟（Q-240）。约束规则的条件就是某活动的前置条件、且按写入后的数据求值会自相矛盾时（如条件读到本活动改变的状态），不写 `check`，写 `enforced_by: <活动 ID>`；校验要求该活动有 `pre_check`，正反例题按“前置条件不满足即触发”求值（Q-243）。校验会拦下作用于有状态转换的活动、又直接或经业务事实读到该活动转换的状态的约束（Q-244）。
- 状态、记录属性以“对象 ID/名称”引用，如 `obj.apply.application/待递交`。
- 条件、口径、前置条件中的“对象名称.成员名称”（如 `申请.状态`、`PS 版本.是否超长`）必须是该对象的状态、记录属性或业务事实，由校验脚本检查。
- 依据链在 `evals/golden/evidence-dev-v0.3.yaml`（开发集 v0.3；之前版本保留不动），与题目分开存放。
- 扩展点声明在业务对象的 `extension_points` 下（白皮书 7.2；Q-211）：`id`（`ext.` 前缀）、`kind`（计算钩子、外部适配、大模型调用）、`serves`（调用它的业务活动）、`implements`（它实现的规则或口径，可空；空时写 `meaning`）、`input` / `output`（签名：属性类型、对象名称或“对象.成员”，列表写成单元素列表）、`varies_by`（按什么有多套实现，可空）、`on_failure`（出错时业务上怎么处理）。
- 条件和口径同时写文字和受限表达式（`check`、`expr`、`pre_check`），写法见 [ADR 0001](../docs/adr/0001-restricted-expressions.md)；求值器是 `expr.py`，正反例题在 `cases.yaml`（Q-107）。

## 校验

```
python3 model/validate.py
```

不调用大模型，没有费用。检查结构、引用完整、标识可解析（Q-158）、组合封装、状态闭合、规则完整、概念引用、事实可判定、角色覆盖、属性写入、一处（叙述疑似重复报警告）、需求覆盖（`coverage.yaml` 登记的原文短语仍在所指元素中；列出模型尚未表达的需求陈述）、出处是否存在于 PRD 和 `questions.md`、扩展点（声明完整，并与架构设计第 10 节一致），并统计依据覆盖率和没有题目用到的元素。另有写入闭合提示（C80，Q-239）：建表对象没有活动创建、属性或多对多关系没有活动写入的，列为提示，不算错误。锚点覆盖不检查（本项目不建锚点）。
