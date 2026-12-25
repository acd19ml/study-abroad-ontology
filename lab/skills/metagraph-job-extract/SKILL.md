---
name: metagraph-job-extract
description: 解析定时任务清单 Job.md，逐个任务读代码，按企业 S2A 通用模板和定时任务语义标准产出业务语义文档和对应的证据文件。用于首次挖掘、续跑、清单或代码更新后的增量挖掘。不负责找任务；没有 Job.md 时先用 metagraph-job-inventory。
---

# 定时任务语义挖掘

对清单中的每个任务回答：**对什么事项、按什么条件、做什么处理、产生什么结果、失败后怎么办。** 输出按企业《S2A 语义产物通用模板》和《定时任务业务语义标准》，每条结论都能追到具体的代码片段。**读者手里没有代码，文档要让他不看代码也能得到答案。**

有哪些任务由 `metagraph-job-inventory` 决定。两个 skill 只通过 `Job.md` 衔接，格式见 [references/handoff.md](references/handoff.md)。

## 输入

| 输入 | 要求 |
|---|---|
| 任务清单 | `Job.md` |
| 代码仓 | 与 `Job.md` 中的基线一致；含公共组件仓和流程定义所在的仓。缺了，追到那里只能写成缺来源 |
| 存储过程源码（可选） | `Job.md`“发现情况”中登记过的数据库快照或离线导出，用同一份 |
| 登记资料（可选） | 实体、业务对象、应用和产品清单，有哪份用哪份，固定一份副本并在 `run.sources` 登记。都没有也能运行：相应编码写“（空）”，实体编码待匹配 |
| 筛选（可选） | 只挖某几类用途，默认全部 |

每个任务产出两份同名文件：

| 文件 | 内容 | 格式 |
|---|---|---|
| `jobs/S2A-TASK-<任务名称>-V1.0.md` | 标准文档：企业通用模板的章节，只用 Markdown | [references/doc-template.md](references/doc-template.md) |
| `evidence/` 下的同名文件 | 证据文件：每条事实的依据、缺口的原因和技术检查，内部底稿 | [references/evidence-template.md](references/evidence-template.md) |

产出目录另有 `index.md`、`relations.csv`、`entities.csv`（全部表及实体匹配情况）、`shared/`、`runs/`、`feedback.yaml` 和 `_state/`，与清单的产出目录分开。脚本需要 Python 3、PyYAML、git。

## 步骤

1. **弄清概念**：读 [references/concepts.md](references/concepts.md)，再运行 `python scripts/concept_check.py` 作答并用 `--answers` 判分。作答前不看 `concept-check.yaml`。
   完成标准：全部答对。
2. **固定清单**：`python scripts/progress.py init --state <产出目录>/_state --list <Job.md> --repos <仓库编号>=<路径> ... [--only-purpose 业务]`。
   只取“选择”为“纳入”的任务。`Job.md` 会复制到 `_state/Job.md`，之后只读这一份。输出中的提醒和未完成的检查项记入运行汇总。在 `runs/<运行编号>.md` 写下清单指纹、代码快照、skill 版本、模型和运行类型。续跑、代码变化或标准改版时再读 [references/incremental.md](references/incremental.md)。
   完成标准：`python scripts/progress.py next --state ...` 列出的就是本次要做的单元。
3. **共用单元**：按 `next` 的顺序逐个处理，内容见 [references/shared-units.md](references/shared-units.md)。
   完成标准：`next` 中不再有共用单元。
4. **任务**：按 `next` 的顺序逐个处理，业务任务在前。一次只做一个任务，步骤见 [references/job-procedure.md](references/job-procedure.md)。
   完成标准：`next` 没有输出。
5. **收尾**：`python scripts/build_index.py --out <产出目录>`，补全运行汇总：完成、部分完成、失败的单元及原因，反馈项，清单待澄清项对结论的影响，实体编码待匹配的表有多少张。
   完成标准：向用户说明各状态数量；清单有未完成的检查项或待定对象时，说明这不一定是全部任务。

## 单元循环

1. `python scripts/progress.py start <单元> --state ...`
2. 读代码，任务写 `jobs/` 和 `evidence/` 下同名的两份 `.md.tmp`；共用单元只写 `shared/` 下一份。
3. `python scripts/validate_doc.py jobs/<文件名>.md.tmp --repos <来源>=<路径> ...`，会同时检查证据文件；改到没有错误；警告逐条看过。
4. 按 [references/job-procedure.md](references/job-procedure.md) 末尾的“交稿前的核对”对照代码复核，并看证据是否真的支持这句话。脚本只能查格式、位置和部分矛盾，查不了这些。
5. 用 [references/acceptance-questions.md](references/acceptance-questions.md) 中的问题考这份文档：只看文档作答，答不出又没有写明缺口的，回去补。
6. 两份文件都去掉 `.tmp`，再执行 `python scripts/progress.py done <单元> --doc jobs/<文件名>.md --state ... --repos ...`。

做不下去时：`python scripts/progress.py fail <单元> --reason "<原因>" --state ...`，继续下一个。

## 硬规则

1. 读到入口、DAO 接口或流程启动都不算完。同一应用内要追到 SQL 原文和流程节点，只有调用别的应用才停。追踪路线见 [references/routes.md](references/routes.md)。
2. 源码不在手里才算追不下去：写明缺哪个仓或文件、断在哪里、传了什么，状态写“部分完成（缺来源）”。不按名称猜规则。
3. 每条结论引用证据编号。每条证据是一个具体片段，说明它支持什么；同一方法里的条件和动作分成两条证据。
4. 标准文档只写模板规定的章节和表，不写 YAML，不写证据编号。正文用业务语言；类名和方法名只写在代码位置和 05 章，表名、状态原值、配置键和错误码写原值并加反引号或放在表格中。见 [references/doc-template.md](references/doc-template.md)。
5. 技术检查要换成业务后果来写，例如“没有收件地址时，本次不安排寄送，并提示补充”。只能证明程序走不下去时，写成实现限制，不写成业务要求。
6. 行为以代码为准；名称、目的和含义优先看注释、界面文案。两者冲突时采用代码，在证据文件说明。
7. 代码只能证明“现在这样做”，不能证明“应当这样做”。业务目的查不到就列入待核清单。
8. 时间按清单给出的证据位置去读原文，注明来源：默认值写明“生效值未知”；时区、是否启用、类型查不到就写“（空）”并列入待核清单，不补猜测值。
9. “查过没有”写“未发现”，附查过的范围；“缺资料，不知道”写“待核实”，附缺什么。两者不能混用。**代码在手里没读完的，两种都不能写**；“取决于某实现”“详见代码”一律不写。
10. 发现漏掉的任务、需要拆分或归并的任务、错误的入口，用 `progress.py feedback` 记录，继续当前任务。不改清单，不自行新增任务。
11. 规则不只来自 `if else`。SQL 的筛选、关联、更新前提、去重和取数上限凡影响处理哪些数据或结果的，都写成规则。每个条件、公式和赋值在证据文件的规则依据对照表中登记，查清业务含义；规则内容再用业务语言写成完整的句子，不编号，不出现字段名和表达式。见 [references/where-to-look.md](references/where-to-look.md)。
12. 任务直接读写的实体和表、影响处理行为的配置必须登记；一项都没有时写明查过哪里。配置的当前值没有环境依据就写“未核实”。表名写真实的表，VO、DTO 等 Java 类名要继续找映射。
13. 分清来源：实体编码、业务对象、产品和任务业务类型只取自登记资料，不从类名、表名推算；代码里的 Entity、BO 类不是实体，也不是业务对象。
14. 产物中不写密钥、个人信息和业务数据；联系方式只写角色。
