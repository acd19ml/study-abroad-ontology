---
name: metagraph-job-extract
description: 解析定时任务清单 Job.md，逐个任务读代码，产出带证据的业务语义文档。用于首次挖掘、续跑、清单或代码更新后的增量挖掘。不负责找任务；没有 Job.md 时先用 metagraph-job-inventory。
---

# 定时任务语义挖掘

对清单中的每个任务回答：**对什么事项、按什么条件、做什么处理、产生什么结果、失败后怎么办。** 正文用业务语言，每条结论都能追到具体的代码片段。

有哪些任务由 `metagraph-job-inventory` 决定。两个 skill 只通过 `Job.md` 衔接，格式见 [references/handoff.md](references/handoff.md)。

## 输入

| 输入 | 要求 |
|---|---|
| 任务清单 | `Job.md` |
| 代码仓 | 与 `Job.md` 中的基线一致；含公共组件仓 |
| 存储过程源码（可选） | `Job.md`“发现情况”中登记过的数据库快照或离线导出，用同一份 |
| 筛选（可选） | 只挖某几类用途，默认全部 |

产出目录包含 `index.md`、`jobs/`、`shared/`、`runs/`、`feedback.yaml` 和 `_state/`，与清单的产出目录分开。脚本需要 Python 3、PyYAML、git。

## 步骤

1. **固定清单**：`python scripts/progress.py init --state <产出目录>/_state --list <Job.md> --repos <仓库编号>=<路径> ... [--only-purpose 业务]`。
   只取“选择”为“纳入”的任务。`Job.md` 会复制到 `_state/Job.md`，之后只读这一份。输出中的提醒和未完成的检查项记入运行汇总。在 `runs/<运行编号>.md` 写下清单指纹、代码快照、skill 版本、模型和运行类型。续跑或增量时再读 [references/incremental.md](references/incremental.md)。
   完成标准：`python scripts/progress.py next --state ...` 列出的就是本次要做的单元。
2. **共用单元**：按 `next` 的顺序逐个处理，内容见 [references/shared-units.md](references/shared-units.md)。
   完成标准：`next` 中不再有共用单元。
3. **任务**：按 `next` 的顺序逐个处理，业务任务在前。一次只做一个任务，步骤见 [references/job-procedure.md](references/job-procedure.md)。
   完成标准：`next` 没有输出。
4. **收尾**：`python scripts/build_index.py --out <产出目录>`，补全运行汇总：完成、部分完成、失败的单元及原因，反馈项，清单待澄清项对结论的影响。
   完成标准：向用户说明各状态数量；清单有未完成的检查项或待定对象时，说明这不一定是全部任务。

## 单元循环

1. `python scripts/progress.py start <单元> --state ...`
2. 读代码，按 [references/doc-template.md](references/doc-template.md) 写到 `<正式路径>.tmp`。
3. `python scripts/validate_doc.py <正式路径>.tmp --repos <来源>=<路径> ...`，改到没有错误；警告逐条看过。
4. 对照代码复核一遍：条件有没有漏，例外有没有写，证据是否真的支持这句话。脚本只能查格式和位置，查不了这些。
5. 用 [references/acceptance-questions.md](references/acceptance-questions.md) 中的问题考这份文档：只看文档作答，答不出又没有写明缺口的，回去补。
6. 去掉 `.tmp`，再执行 `python scripts/progress.py done <单元> --doc <正式路径> --state ... --repos ...`。

做不下去时：`python scripts/progress.py fail <单元> --reason "<原因>" --state ...`，继续下一个。

## 硬规则

1. 读到入口不算完，要追到真正处理业务的地方。追踪路线见 [references/routes.md](references/routes.md)。
2. 追不下去时写明断点（哪个过程、哪个外部系统、传了什么），文档标“部分完成（缺来源）”。不按名称猜规则。
3. 每条结论引用证据编号。每条证据是一个具体片段，说明它支持什么；同一方法里的条件和动作分成两条证据。
4. 第 1～8 节用业务语言。类名、表名、配置键、错误码、状态原值只写在依据区。
5. 技术检查要换成业务后果来写，例如“没有收件地址时，本次不安排寄送，并提示补充”。只能证明程序走不下去时，写成实现限制，不写成业务要求。
6. 行为以代码为准；名称、目的和含义优先看注释、界面文案。两者冲突时采用代码，在依据区说明。
7. 代码只能证明“现在这样做”，不能证明“应当这样做”。业务目的查不到就列入第 8 节。
8. 时间按清单给出的证据位置去读原文，注明来源：默认值写“生效值未知”，触发方式未知就写未知，没写是否启用就写启用状态未知。
9. “查过没有”写“未发现”，附查过的范围；“缺资料，不知道”写“待采集”，附缺什么。两者不能混用。
10. 发现漏掉的任务、需要拆分或归并的任务、错误的入口，用 `progress.py feedback` 记录，继续当前任务。不改清单，不自行新增任务。
11. 产物中不写密钥、个人信息和业务数据；联系方式只写角色。
