# 系统画像与降级

画像由本 skill 之外的维护方维护、按版本发布。本 skill 只读取画像，不修改它。

## skill 读取的字段

```yaml
version: <画像版本>
code_snapshot: {<仓名>: <提交号>}          # 画像整理时对应的代码快照
repos:
  - {name: <仓名>, lang: [java, plsql], path_hint: <可选>}
mechanisms:                                 # 每种调度机制
  - id: <机制标识>
    kind: callback | distributed | in-code | database | <其他>
    registry: <登记位置与格式>
    entry: <入口形态>
    params: <参数位置>
    framework: <框架名，可选>
dispatchers:
  - {service: <分发服务>, mapping_at: <映射所在位置>}
sources:                                    # 维护方声明：每类来源是否可得、是否允许使用
  scheduler_export: 可得 | 不可得
  plsql_source: 仓内 | 数据库导出（更新时间取法） | 不可得
  config_table_data: 允许 | 不允许
  runtime_summary: 允许 | 不可得
  commit_history: 可得 | 不可得
  docs_tickets: 可得 | 不可得
search_scope: [<仓名>, ...]                 # 写入方搜索范围；维护方确认范围外没有其他写入系统
tenancy: 有 | 无
locations:                                  # 配置、快码、枚举、错误码的位置
  config: <…>
  lookup: <…>
  enums: <…>
  error_codes: <…>
shared_units:
  - {id: <共享单元标识>, type: table | dispatcher | base | framework}
jobs:
  - {id: <任务标识>, mechanism: <机制标识>, registry_key: <登记标识>, entry: <入口符号>, in_use: <…>}
```

## 画像与代码快照不一致

画像的 `code_snapshot` 与本次读取的提交不同时，在每份受影响任务文档的第 13 节写一条提示，同时在运行汇总中写一条。抽取照常进行。

## 画像以外的发现

画像没有列出的东西，例如新的配置位置、未登记的任务、新的共享结构，只写进运行汇总的“画像修订建议”，附证据。本次抽取只依据画像已经列出的内容。

## 降级：来源不可得

每类来源都可以单独缺失，缺了只影响依赖它的内容。受影响的内容写“待采集”，证据列写缺的是什么来源：

| 缺失的来源 | 受影响的内容 | 处理 |
|---|---|---|
| 调度平台导出 | 第 2 节中的周期、周期语义、并发策略、租户策略；部分任务的编码 | 写“待采集”；编码改用“服务名 + taskId”或类名，取法写“约定”。参数仍可从回调地址中取 |
| 存储过程源码 | 入口是存储过程的任务的第 3～8 节 | 这些节写“待采集”；文件头 `status` 写“部分完成（缺来源）”；第 13 节醒目提示 |
| 配置表或快码表数据 | 配置的取值范围；状态值的含义 | 只写配置键和代码中实际处理到的取值；状态值原样写，标“含义待采集” |
| 运行汇总 | F1 是否在用的旁证；I1 | 是否在用只按登记和装配判断；I1 不写 |
| 提交历史 | F2、F3 | 写“待采集” |
| 文档、工单 | 业务价值、规则目的、口语别名 | 写进第 12 节“待人补充” |
| 人工整理清单 | 运行汇总中的差异清单 | 不产出差异清单 |
