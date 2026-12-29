# 清单记录格式

`_state/inventory.yaml` 由 Agent 填写，`scripts/inventory.py` 检查后生成正式清单 `Job.md`（格式见 [handoff.md](handoff.md)）和明细 `inventory.md`。盘点结果有误时改记录再重新生成，不直接改这两个文件。

```yaml
sources:
  - {id: repo-a, app: 〈应用〉, name: 〈仓名〉, location: 〈位置〉, snapshot: 〈照抄 scan.yaml〉, scope: 全部}
materials:                       # 没有就省略
  - {id: MAT-001, kind: 平台任务清单, location: 〈位置〉, exported_at: "2026-01-01", version: 未知, use: 找任务和对账}
clocks:                          # 每个仓至少一条，没认出时钟也要写
  - {repo: repo-a, name: 〈时钟〉, status: 在用, evidence: [E-001]}
tasks:
  - id: JOB-0001
    name: 〈业务名；没有时写技术名〉
    app: 〈应用〉
    module: 〈业务对象或模块，不清楚就省略〉
    repo: repo-a
    code: 〈调度配置中的任务名；没有就省略〉
    other_codes: [〈同一任务的其他配置任务名〉]   # 没有就省略
    unit: 〈部署单元；同名任务在不同部署单元时才写〉
    entry: 〈类#方法〉
    register: 〈注册名、Bean 名或作业类全名，用于和平台清单对应〉
    entry_path: 〈入口文件〉
    other_entries: [〈做同一件事的其他入口，如手工重跑〉]   # 没有就省略
    dispatch: {jobId: "001"}     # 决定做什么的参数；值一律加引号，没有写 {}
    param_role: 已核实           # 带参数时必填：已核实 | 待判断
    target: 〈处理器、过程、外部系统；不知道时写断点〉
    route: 分发                  # 可写列表，表示依次经过
    purpose: 业务
    timing: 时间触发关系已核实
    situation: 〈具体情况〉        # 时间或触发方式没弄清、参数作用待判断时必填
    question: 〈需要谁确认什么〉    # 有就写，会进入待澄清项
    plans:                       # 一条计划一项；完全没有线索写 []
      - {key: PLAN-1, type: cron, expression: "0 0 2 * * ?", description: 〈含义、适用范围〉, timezone: 〈有依据才写〉,
         source: 仓内声明, environment: 〈平台导出必填〉, enabled: true, bindings: {org: "A"}, evidence: [E-002]}
    shared_units: [dispatcher-x]
    evidence: [E-001, E-002]
pending:                         # 知道有这个任务，但没有代码可读
  - {id: JOB-0002, name: 〈名称〉, app: 〈应用；不清楚写待核实〉, key: 〈登记地址或注册名〉,
     situation: 〈具体情况〉, question: 〈需要确认什么〉, at: [{source: MAT-001, locator: 第 30 行}]}
evidence:
  - {id: E-001, source: repo-a, path: 〈文件〉, symbol: 〈类#方法〉, lines: "40-52", kind: 代码, hash: 〈inventory.py hash〉, proves: 〈证明什么〉, quote: 〈关键原文〉}
findings:
  - {id: F-001, at: 〈位置〉, how: 〈怎么发现的〉, disposition: 关联任务, refs: [JOB-0001], reason: 〈理由〉, hits: [H-…]}
  - {id: F-002, at: 〈目录〉, how: 反查, disposition: 排除, refs: [], reason: 〈理由〉, covers: [{rule: R03, source: repo-a, path: "src/test/*"}]}
reconcile:
  - {id: CMP-001, material: MAT-001, item: 〈原记录〉, refs: [JOB-0001], verdict: 已对应, reason: 〈依据〉}   # 由导入生成，另有 row、source_row，不手工改； 导入时用 --keep-col 保留的列在 fields 中
code_only:                       # 有平台清单时，清单中没有的任务
  - {task: JOB-0003, whereabouts: 暂不能判断, reason: ""}
shared_units:
  - {id: dispatcher-x, type: dispatcher}
gaps:
  - {id: G-001, what: 〈缺什么〉, affects_set: true, affects: 〈影响哪些〉, need: 〈需要什么〉}
retired:
  - {id: JOB-0009, reason: 已拆分, to: [JOB-0010, JOB-0011]}
checks:
  机制检查: {result: 通过, note: 〈查了什么〉}
  关系展开: {result: 受阻, note: 〈卡在哪里〉}
  独立漏项检查: {result: 未执行, note: ""}
```

按人工清单查找时，`mode`、`searched`、`sources`、材料 `MAT-001` 和 `lookup` 由 `lookup.py` 写，`clocks`、`findings`、`reconcile`、`code_only`、`checks` 不用写。每行一条记录，只填后三项：

```yaml
lookup:
  - {id: ROW-…, row: 25, name: 〈任务名称〉, result: 找到, refs: [JOB-0001], reason: 〈需要说明时写〉}
```

## 取值

| 字段 | 取值 |
|---|---|
| `materials.kind` | 平台任务清单、任务配置表、存储过程源码、挖掘反馈、其他。前三种必须写导出日期；平台任务清单和挖掘反馈必须逐项对账。“人工清单”只由 `lookup.py` 登记 |
| `clocks.status` | 在用、只有依赖未装配、有用法但无源码、没有认出时钟 |
| `purpose` | 业务（处理业务对象或业务状态）、技术支撑（如缓存同步）、框架维护（如消息清理）、迁移、待判断 |
| `timing` | 时间触发关系已核实；可调度实现已核实，时间未知；触发方式未知；被其他流程引用触发（没有自己的周期，在 `situation` 写明由谁触发） |
| `plans.type` | cron、固定频率（从上次开始算）、固定延迟（从上次结束算）、指定时间、业务日历、其他（已知但不属于前几种）、未知（知道有计划，不知道时间） |
| `plans.source` | 仓内声明、代码默认值、平台导出、数据库登记（快照的 `jobs.csv`）。后两种必须写环境 |
| `plans.enabled` | true、false；没有证据就不写，表示未知。true 只表示配置为启用，不表示运行成功 |
| `route` | 直接处理、分发、消息、存储过程、其他系统、未核实 |
| `disposition` | 关联任务、公共依据、合并、排除、有安排但入口未核实、待核实 |
| `verdict` | 已对应；文档提及，代码待匹配；仅有聚合描述；身份或粒度待统一；版本不可直接比较；名称或描述差异 |
| `lookup.result` | 找到；找到调用处，缺过程源码；只找到分发入口；多处重名；查不到；没有可查的入口；写法不认识。含义见 [lookup-procedure.md](lookup-procedure.md) |
| `whereabouts` | 清单漏记、已停用、技术任务未登记、以别的入口登记、触发方式不是定时、暂不能判断 |
| `evidence.kind` | 代码、注释、登记、配置、表结构、提交历史、过程源码、平台导出 |
| `checks.result` | 通过、不通过、受阻、未执行 |
| `shared_units.type` | framework、dispatcher、base、table |

## 说明

- `situation` 要让没看过代码的人也能接着查，写三件事：看到了什么、查过哪里、缺什么。例如“收到平台消息后执行；仓内没有时间声明，已查 deploy 和全部配置；缺平台侧的触发配置”。不写“待确认”这类空话。
- 处置为“有安排但入口未核实”或“待核实”的发现，都要在 `pending` 中登记对象，写入 `refs`。
- 平台任务清单中有、代码里找不到的，对账结论写“文档提及，代码待匹配”，再用 `inventory.py add-pending --searched "〈查过哪些仓、怎么查的〉"` 批量登记。
- 上一版 `Job.md` 中有、这次没有的任务，代码找不到了就登记到 `pending`；已拆分、归并或确认停用的写入 `retired`。没有交代时不能发布。
- 任务编号一旦使用就不改、不复用。入口移动后仍是同一任务的，保留编号；拆分或归并的旧编号写入 `retired`。
- `kind` 为登记或配置的证据，用 `symbol` 写配置项键，或写行号；下游靠它直接定位。
- 停用的编号会在 `Job.md` 中保留原行，写“排除”和原因。
- 每个任务至少有一条证据指向 `entry_path`。
- 同一段程序按不同组织、天数或批量运行：一个任务，多条计划。计划中一次运行遍历全部组织：一条计划，不展开。
- 不同环境的计划分开写。两个来源说法不同又分不清谁生效时，两条都留，在说明中写明冲突。
- 知道时间的计划至少有一条时，`timing` 才能写“时间触发关系已核实”。
- 离线导出作证据时，`source` 写材料编号，检查时用 `--repos MAT-001=<导出文件所在目录>`。
- “有安排但入口未核实”和“待核实”默认影响闭合。能证明它不会带来别的任务时，加 `affects_set: false` 并在理由中说明。
- `covers` 的 `path` 支持 `*`，可跨目录。受阻文件的规则编号是 `BLOCKED`。

## 状态怎么算

| 状态 | 条件 |
|---|---|
| 核验失败 | 来源、身份、证据或记录自相矛盾 |
| 尚未闭合 | 有影响任务集合的缺口，或任何一项检查没有通过 |
| 每行都有结果 | 按人工清单查找时的完成状态。只说明清单逐行查过，不说明代码仓中没有别的任务 |
| 范围内已闭合 | 其余情况。只对已提供的仓和已执行的检查成立 |
