# 交接契约（版本 2）

`job-inventory` 和 `job-semantic-extraction` 各自运行，互不调用，也不要求同时在线。两者只通过文件交接：

```text
job-inventory  ──  handoff/<指纹>.yaml  ──▶  job-semantic-extraction
job-inventory  ◀──  feedback.yaml（可选材料）──  job-semantic-extraction
```

本文件和 `scripts/contract.py` 在两个 skill 中各有一份，内容必须相同。改动契约时升版本号，并同时改两边。

## 交接文件

- `handoff/<指纹>.yaml` 发布后不再改动；`handoff/latest.yaml` 指向最近一次发布的内容。
- 指纹由文件内容算出，读取方会核对；手工改过的文件会被拒绝。
- 只有“范围内已闭合”和“尚未闭合”两种状态会发布。

| 字段 | 内容 |
|---|---|
| `contract_version`、`fingerprint`、`published_at` | 契约版本、内容指纹、发布时间 |
| `status`、`checks`、`gaps` | 发现状态、各项检查结果、缺口 |
| `sources`、`materials`、`clocks` | 代码快照、离线材料、各仓的时钟 |
| `tasks` | 入口已核实的任务，含分派参数 `dispatch` 和计划列表 `plans`。`timing` 为“触发方式未知”的照常挖掘，但不计入定时任务 |
| `evidence` | 任务身份的证据 |
| `shared_units` | 发现时认出的框架、分发器和基类 |
| `unverified` | 有安排但入口未核实、待核实的项；不能当任务挖掘 |
| `retired` | 停用的任务编号及去向 |

## 读取方的约定

- 开始时把交接文件复制一份固定下来。清单侧后来的发布不影响正在进行的挖掘，直到读取方主动换用新文件。
- 代码须与交接文件中的快照一致。
- 不改交接文件，不自行补任务。发现问题写入反馈。

## 反馈文件

挖掘产出目录中的 `feedback.yaml`，每项有 `id`、`kind`、`task`、`at`、`text`、`inventory_fingerprint`。

| `kind` | 含义 |
|---|---|
| 漏检 | 入口或分发目标没有出现在任务、未核实项和缺口中 |
| 缺口得到解答 | 找到了清单已列缺口的答案 |
| 粒度调整 | 读懂后发现应拆分或归并，包括参数其实只影响处理范围 |
| 入口或归类有误 | 入口、参数、用途等与代码不符 |

清单侧何时处理反馈由它自己的调度决定。
