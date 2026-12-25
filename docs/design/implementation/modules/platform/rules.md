# 模块详细设计：`rules` 规则与事实

- 状态：用户已审阅（2026-12-20，Q-208）。
- 类别：B 类（读模型运行），代码中不出现元素 ID 和业务名称。
- 依据：架构设计 5.1（实现边界）、9.7；实现设计第 1.4 节（业务事实）；`model/expr.py`。

## 1. 职责

- 按投影中的受限表达式求前置条件、约束规则、业务事实口径；规则只有一套实现，直接复用 `model/expr.py`（ADR 0004）。
- 为求值按投影把“对象.成员”“对象.关联对象.成员”的引用翻译成数据库读取，只读。
- 给出解释：哪条子条件不满足、缺哪个引用，供入口拦截和问 AI 预判使用。

两道防线（入口执行时拦截、agent 预判）调用同一组函数。

## 2. 对外接口

```python
def check_pre(activity_id: str, target: ObjRef | None, inputs: dict, conn) -> Verdict
def check_constraints(activity_id: str, touched: list[ObjRef], conn) -> list[Violation]
def fact(fact_id: str, target: ObjRef, conn) -> FactValue
def predict(activity_id: str, target: ObjRef | None, inputs: dict, conn) -> Verdict  # 问 AI 预判，同 check_pre，只读事务
def judge(activity_id: str, situation) -> dict  # judge.py：判定、不满足的条件、命中的规则、需要补充；situation 取自真实对象（real）或假设的情况（supposed），两者返回相同
def holds(expr, target: ObjRef, inputs: dict, conn) -> bool | None  # 状态转换、策略条件共用（工单 03）
def reach(start: ObjRef, target_object: str, conn) -> list  # 沿关联找策略目标活动作用的实例，取最近一层有实例的（工单 03；工单 08：相邻层没有实例时继续往远处找）
def check_item(activity_id: str, owner: ObjRef, item, inputs: dict, conn) -> list[str]  # 逐项约束：写该项时违反的规则（Q-232）
def register_system_param(name: str, provider) -> None  # 业务模块登记系统参数的提供方（如“今天”，工单 06）
def system_param(name: str, target: ObjRef, conn)  # 取系统参数的当前值（工单 08）
def compute(fact_id: str, target: ObjRef, conn, given: dict | None = None) -> (FactValue, basis)  # 按口径现算，留存的事实也现算；给写事实表的活动和预览用（工单 08）
```

实现时各函数第一个参数为投影（工单 02、03）。`check_constraints` 实为 `(activity_id, subjects, inputs, conn) -> list[(rule_id, result)]`：第一个主体是活动作用的实例，结果含 deny / flag / escalate，由入口决定是否拦截。

| 结构 | 字段 |
|---|---|
| `Verdict` | `result`（`yes` / `no` / `missing`）、`failed`（不满足的子条件，原样取自表达式）、`missing`（缺的引用）、`model_version` |
| `Violation` | `rule_id`、命中的对象、子条件 |
| `FactValue` | `fact_id`、取值编号、依据（用到的引用与取值）、`model_version` |

## 3. 取数：从引用到数据库

```mermaid
flowchart LR
  E[受限表达式] --> REF[取出引用<br/>expr.refs]
  REF --> PLAN[按投影解析：<br/>对象 → 表<br/>成员 → 列<br/>关联对象 → 外键路径<br/>业务事实 → 递归求值]
  PLAN --> LOAD[按需读取<br/>同一请求内缓存]
  LOAD --> SIT[组成 Situation3]
  SIT --> EV[expr.holds3 / value_of3]
```

- 投影提供对象名称到表、成员名称到列、关系到外键的映射（`projection` 模块，来源是数据表明细的同一套映射规则）。
- 引用“申请.PS 稿件”这类集合引用，沿外键读出全部成员行，供 `exists` / `every` 使用。
- 引用业务事实（如“申请.待递交”）时，递归求该事实的口径；留存的事实（是否超长）读事实表，不重算。
- 只读，不加锁；入口调用时用入口的事务连接，看到本事务内已写入的数据（约束在写入后求值）。
- 取值为空即“未录入”；三值求值中缺少必要引用返回 `missing`。投影中有“到一”的路径、但关联实例不存在（如可选的一对一没有记录），同样按“未录入”处理，不算信息不足；列表成员的子表没有行也是“未录入”（工单 02）。只有留存的事实没有记录、或引用在投影中无从解析时，才是 `missing`。
- 参数：表达式中的 `参数.<名称>` 由调用方或系统提供。系统参数“今天”按学校所在地（国家或地区）的当天日期给出，国家或地区到时区的对应写在配置中（Q-209）；测试中固定为具体日期。实现（工单 06）：平台只提供登记，提供方 `provider(投影, 目标实例, conn)` 由业务模块登记（“今天”由项目知识库按每校配置的时区给出）；调用方给出同名输入时优先；给不出值为信息不足。

## 4. 关键流程：前置条件求值

```mermaid
sequenceDiagram
  participant A as activity / ask_ai
  participant R as rules
  participant P as projection
  participant DB as PostgreSQL
  A->>R: check_pre(活动, 目标, 输入)
  R->>P: 取活动的前置条件表达式
  R->>R: 取出引用
  R->>P: 引用 → 表、列、外键路径
  R->>DB: 按需读取（缓存）
  R->>R: holds3 求值；不满足时定位第一条不满足的子条件
  R-->>A: Verdict
```

`judge` 判断一个活动现在能否执行，供问 AI 使用：除前置条件外，还检查作用于活动和对象的约束，并列出提交时才能检查的和要由人判断的规则。归类方法见[工具与查询](../ask_ai/agent-tools.md)第 5.4 节。

## 5. 状态与异常

| 情形 | 处理 |
|---|---|
| 表达式引用了投影中没有的对象或成员 | 投影生成时已由 `model/validate.py` 拦截；运行时出现视为投影损坏，抛错误并写运行记录 |
| 只有文字、没有受限表达式的条件 | 不求值，返回 `yes` 并在 `Verdict` 中标“未形式化”。校验器提示的 8 项中，发布 1 用到 2 项：AI 抽取项目要求的前置条件“该校还没有解析规则”（是否有解析规则不是业务数据，由官网同步按解析规则注册表判断后才登记该任务）；稿件计数算法（由扩展点 `ext.apply.count` 实现，校验器单列）。其余 6 项属发布 2 或后续。目标批次窗口已补成受限表达式（Q-209） |
| 集合过大 | 发布 1 单顾问规模不处理；读取按外键索引 |

## 6. 测试约束

- `model/cases.yaml` 的正反例由 `model/validate.py` 继续运行；运行时与它同用 `model/expr.py`，不再重复跑（Q-230）。本模块的手写测试用不含业务内容的假投影和测试库，检验取数：成员与取值编号、沿关联取集合、到一路径（含外键在对方表的一对一）、列表成员、递归事实、留存事实、缺数据时的取值、第一条不满足的子条件（`tests/platform/test_rules.py`）。用真实投影和真实数据跑关键例子，归工单 04 的基于模型的测试。
- 业务规则本身不另写手写测试（实现设计 5.4）。
