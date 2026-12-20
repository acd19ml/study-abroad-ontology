# 模块详细设计：`activity` 业务活动入口

- 状态：用户已审阅（2026-12-20，Q-208）；第 2 批写作时修订状态转换、写入范围、事件子集三处，随第 2 批审阅通过（Q-210）。
- 类别：B 类（读模型运行），代码中不出现元素 ID 和业务名称。
- 依据：架构设计 6.1、9.1；实现设计第 2.1 节（错误）、第 5.2 节（命名）；[状态机](../states.md)。

## 1. 职责

所有业务写入的唯一入口。按固定顺序执行一个业务活动：检查权限 → 检查前置条件 → 调用处理函数 → 校验写入范围 → 状态转换 → 检查约束 → 写事件、登记策略任务 → 写运行记录 → 提交。一个业务活动在一个数据库事务内完成（架构设计 6.1“一致性”）。

不负责：活动本身的业务逻辑（在业务模块的处理函数中）、规则求值（`rules`）、任务执行（`tasks`）。

## 2. 对外接口

```python
def invoke(req: ActivityRequest) -> Receipt  # 被拦截时抛 Rejection
def handles(activity_id: str)                # 装饰器：业务模块注册处理函数
def check_registry(projection) -> None       # 启动时核对：发布 1 的每个业务活动都有处理函数
```

调用方：`web`（顾问的页面操作）、`control`（执行前确认的草稿经顾问确认后）、`tasks`（策略登记的后续活动、后台 AI 活动、定时任务）。

## 3. 数据结构

| 结构 | 字段 |
|---|---|
| `ActivityRequest` | `activity_id`；`target`（对象类型与主键，新建类活动为空）；`inputs`（成员编号 → 值）；`actor`（用户 ID 与角色，系统执行时为 `system`）；`via`（`page` / `control` / `policy` / `schedule`）；`run_id`（可选，由控制层或任务传入，串起同一次 AI 运行） |
| `HandlerContext` | 请求、数据库连接（同一事务）、`rules` 的取数器、当前模型版本 |
| `Writes` | 处理函数的返回：按表列出要插入或更新的行（列名为成员编号），以及实际发生的事件（活动“产生的事件”的子集，缺省为全部）；不直接执行 SQL |
| `Receipt` | `activity_id`、状态转换（从、到）、写入的成员编号、产生的事件 ID、登记的任务 ID、模型版本、运行 ID |
| `Rejection` | `kind`（`permission` / `precondition` / `constraint` / `missing_info`）、`activity_id`、`rule_id`（约束时）、未满足的条件（前置条件时，取自 `rules` 的解释）、说明文字（从投影取） |

## 4. 内部分层

```mermaid
flowchart LR
  invoke --> pipeline[步骤编排]
  pipeline --> perm[权限]
  pipeline --> guard[前置条件与约束<br/>调 rules]
  pipeline --> reg[处理函数注册表]
  pipeline --> scope[写入范围校验]
  pipeline --> trans[状态转换<br/>读投影中的状态机]
  pipeline --> writer[写入器<br/>SQLAlchemy Core]
  pipeline --> emit[事件与策略<br/>调 tasks 登记]
  pipeline --> rec[运行记录<br/>调 observe]
```

## 5. 关键流程

```mermaid
sequenceDiagram
  participant C as 调用方
  participant A as activity
  participant R as rules
  participant H as 处理函数（业务模块）
  participant DB as PostgreSQL
  C->>A: invoke(请求)
  A->>DB: 开始事务；锁定目标所在一致性边界的根对象行（SELECT … FOR UPDATE）
  A->>A: 权限：角色是否有 <角色>:<活动> 权限点
  A->>R: 前置条件求值（三值：满足 / 不满足 / 缺信息）
  alt 不满足或缺信息
    A-->>C: Rejection（precondition / missing_info），回滚
  end
  A->>H: handler(上下文)
  H-->>A: Writes
  A->>A: 写入范围校验：列 ⊆ 活动后置结果的成员
  A->>A: 状态转换：按（当前状态, 活动）找转换，取第一个成立的；都不成立则状态不变
  A->>DB: 执行写入与状态更新
  A->>R: 约束规则求值（作用于本活动和写入对象的规则，按写入后的数据）
  alt 违反
    A-->>C: Rejection（constraint, rule_id），回滚
  end
  A->>DB: 写事件；按投影中的策略为每个事件登记后续任务
  A->>DB: 写运行记录（活动、请求、结果、模型版本）
  A->>DB: 提交
  A-->>C: Receipt
```

要点：

- **锁**：锁定一致性边界的根对象行（如申请、PS 稿件），同一申请上的活动串行执行；`row_version` 另用于页面提交时的冲突检测（请求带版本号，不一致返回 409）。
- **前置条件三值**：`rules` 用 `model/expr.py` 的三值求值；缺信息时返回 `missing_info` 和缺的引用，与问 AI 预判时的“需要补充信息”一致。
- **写入范围**：处理函数返回的列不在活动后置结果的成员中，抛程序错误（不是业务拦截），测试必现。这是“只写后置结果中列出的成员”的机器检查。另外允许：活动输出对象的外键列（如新建 PS 稿件时的 `application_id`）；转换条件引用的留存事实的事实表（如检查 PS 写 `fact_ps_over_limit`）；子表承载的列表成员（Q-210）。
- **状态转换**：投影中的状态机按（当前状态, 活动 ID）列出候选转换，逐个求 `when`，取第一个成立的；都不成立时状态不变（如检查 PS 时“是否超长”为不判定，停在待检查，BA-L1 状态说明），回执中注明“状态未变”。新建类活动取“从（新建）”的转换。前置条件已保证当前状态合法，所以不另设“没有合法转换”的拦截（Q-210）。
- **约束在写入后求值**：约束规则描述的是对象应保持的状态（如“超过已查明长度限制的不得判为合格”），按写入后的数据求值，违反则整个事务回滚。
- **策略**：事件写入的同一事务内，按投影中“触发事件 → 目标活动”登记任务；任务在事务提交后才可被领取（架构设计 6.1）。定时策略由 `tasks` 的调度器登记，不经本模块。

## 6. 状态与异常

| 情形 | 处理 |
|---|---|
| 权限不足 | `Rejection(permission)` → 接口 403 |
| 前置条件不满足 / 缺信息 | `Rejection(precondition / missing_info)` → 409，带未满足的条件 |
| 违反约束规则 | `Rejection(constraint)` → 422，带规则 ID |
| 处理函数写了范围外的列 | 程序错误，500，运行记录标错误；测试应发现 |
| 处理函数抛出扩展点错误（如计数失败） | 回滚，原样上抛；由调用方（任务）决定重试 |
| 数据库死锁或序列化失败 | 回滚后重试 1 次，仍失败上抛 |

被拦截的调用同样写运行记录（结果为拦截、原因），便于观测台查看。

## 7. 测试约束

- 手写测试（用不含业务内容的假投影）：步骤顺序、写入范围校验、状态转换匹配与“状态不变”、事件子集、约束回滚、事件与策略任务在同一事务、拦截也写运行记录、死锁重试。
- 业务活动的正反例、状态转换由基于模型的测试经接口执行（白皮书 9.7），不在本模块手写。
- 启动核对：`check_registry` 在测试中运行，发布 1 的业务活动缺处理函数即失败。
