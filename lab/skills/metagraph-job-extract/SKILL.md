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
| 人工清单（可选） | `Job.md` 备注中有“人工说明”时，向用户要同一份文件。只提供业务说法和核对线索，不能证明代码的行为 |
| 筛选（可选） | 只挖某几类用途，默认全部 |

每个任务产出两份同名文件：

| 文件 | 内容 | 格式 |
|---|---|---|
| `jobs/S2A-TASK-<任务名称>-V1.0.md` | 标准文档：企业通用模板的章节，只用 Markdown | [references/doc-template.md](references/doc-template.md) |
| `evidence/` 下的同名文件 | 证据文件：每条事实的依据、缺口的原因和技术检查，内部底稿 | [references/evidence-template.md](references/evidence-template.md) |

`<产出目录>` 固定为 `<产物根目录>/<范围>/job-extract`，与清单的 `job-inventory` 并列，全部文件和约定见 [references/handoff.md](references/handoff.md) 的“产出目录”。范围名与清单一致；清单不是从这个结构取得的，用应用编码或主仓名。脚本需要 Python 3、PyYAML、git。

## 角色

主 agent 负责清单、进度、分派和收尾，按下面的“步骤”做；挖掘和复核由子 agent 做，一个子 agent 只做一个任务，不同任务并行。何时开、开几个、提示词怎么写，见 [references/subagents.md](references/subagents.md)。**收到提示词要求只挖或只复核一个单元的，按提示词做，不执行“步骤”。**

## 步骤

1. **弄清概念**：自己挖任务的才需要，由子 agent 挖时各自做。读 [references/concepts.md](references/concepts.md)，再运行 `python scripts/concept_check.py` 作答并用 `--answers` 判分。作答前不看 `concept-check.yaml`。
   完成标准：谁挖，谁全部答对。
2. **固定清单**：`python scripts/progress.py init --state <产出目录>/_state --list <Job.md> --repos <仓库编号>=<路径> ... [--only-purpose 业务] [--human <材料编号>=<人工清单> --detail-col <详细说明的列> --hide-col <责任人的列>]`。
   人工清单会复制到 `_state/human/`；写着人名的列都放进 `--hide-col`。
   只取“选择”为“纳入”的任务。`Job.md` 会复制到 `_state/Job.md`，之后只读这一份。输出中的提醒和未完成的检查项记入运行汇总。在 `runs/<运行编号>.md` 写下清单指纹、代码快照、skill 版本和运行类型。续跑、代码变化或标准改版时再读 [references/incremental.md](references/incremental.md)。
   完成标准：`python scripts/progress.py next --state ...` 列出的就是本次要做的单元。
3. **共用单元**：用 `next --ready` 取可以同时开始的单元，按“单元循环”处理，内容见 [references/shared-units.md](references/shared-units.md)。
   完成标准：`next` 中不再有共用单元。
4. **任务**：同样用 `next --ready`，业务任务在前。先做一个并交用户看过，再并行。每个任务的挖掘步骤见 [references/job-procedure.md](references/job-procedure.md)。
   完成标准：`next` 没有输出。
5. **收尾**：`python scripts/build_index.py --out <产出目录>`。产出目录中有约定以外的文件时它会停止，按提示清理。它列出没有通过校验记录的文档时，放回草稿目录改好再 `done`。它列出的“说法不一致”（同一张表、字段或状态在不同任务中叫法不同），对照代码和登记资料选定一种，把两份文件复制到该任务的草稿目录改好，再执行 `done`；确实是两个意思的，在运行汇总写明。然后补全运行汇总：完成、部分完成、失败的单元及原因，反馈项，要请业务确认的问题数（`human-questions.csv`），清单待澄清项对结论的影响，实体编码待匹配的表有多少张。
   完成标准：向用户说明各状态数量；清单有未完成的检查项或待定对象时，说明这不一定是全部任务。

## 单元循环

第 1、7 步由主 agent 做，第 2 至 5 步由挖掘的子 agent 做，第 6 步由另一个子 agent 做。

1. `python scripts/progress.py start <单元> --state ...`，会建好草稿目录 `_state/work/<单元>/`。
2. 读代码并登记。任务先只写 `evidence/` 下的证据文件：文件头和第 3 节的代码登记表，填到 `python scripts/code_points.py <证据文件> --repos <来源>=<路径> ...` 显示“登记完整”。**没有通过，不写标准文档。** 有人工说明的，这时才运行 `python scripts/human_notes.py detail <证据文件> --repos ...` 取出详细说明，逐句对照。然后写 `jobs/` 下同名的标准文档，用 `python scripts/fill_catalogue.py <标准文档>` 生成 06 章，再补全证据文件其余各节。共用单元只写 `shared/<单元>.md` 一份，不用登记。
3. `python scripts/validate_doc.py <草稿目录>/jobs/<文件名>.md --repos <来源>=<路径> ...`，会同时检查证据文件；改到没有错误；警告改掉，或在证据文件的“警告处理”中写明保留理由，直到 `unanswered` 为空。
4. 按 [references/job-procedure.md](references/job-procedure.md) 末尾的“交稿前的核对”对照代码复核，并看证据是否真的支持这句话。脚本只能查格式、位置和部分矛盾，查不了这些。
5. 用 [references/acceptance-questions.md](references/acceptance-questions.md) 中的问题考这份文档：只看文档作答，答不出又没有写明缺口的，回去补。
6. 复核：用途为“业务”和“待判断”的任务，由没有参与编写的子 agent 复核；有问题退回第 2 步，最多两轮。
7. `python scripts/progress.py done <单元> --state ... --repos ...`：重新校验，通过后写入校验记录，把草稿移到正式位置，并删除草稿目录。交给用户的只能是经过这一步的文件；不手工往 `jobs/`、`evidence/`、`shared/` 放文件。

做不下去时：`python scripts/progress.py fail <单元> --reason "<原因>" --state ...`，继续下一个。

## 硬规则

1. 读到入口、DAO 接口或流程启动都不算完。同一应用内要追到 SQL 原文和流程节点，只有调用别的应用才停。发送消息不算终点，要找到消费者。追踪路线见 [references/routes.md](references/routes.md)。
2. 源码不在手里才算追不下去：写明缺哪个仓或文件、断在哪里、传了什么，状态写“部分完成（缺来源）”。不按名称猜规则。
3. 每条结论引用证据编号。一个方法一条证据，方法里的每个调用、条件、循环、异常处理、计算和注释在代码登记表中各占一行，写明行号、含义出处和去向。
4. 标准文档只写模板规定的章节和表，不写 YAML，不写证据编号。正文用业务语言；类名和方法名只写在代码位置和 05 章，表名、状态原值、配置键和错误码写原值并加反引号或放在表格中。见 [references/doc-template.md](references/doc-template.md)。
5. 技术检查要换成业务后果来写，例如“没有收件地址时，本次不安排寄送，并提示补充”。只能证明程序走不下去时，写成实现限制，不写成业务要求。
6. 行为以代码为准；名称、目的和含义优先看注释、界面文案。两者冲突时采用代码，在证据文件说明。
7. 代码只能证明“现在这样做”，不能证明“应当这样做”。业务目的查不到就列入待核清单。
8. 时间按清单给出的证据位置去读原文，注明来源：默认值写明“生效值未知”；时区、是否启用、类型查不到就写“（空）”并列入待核清单，不补猜测值。
9. “查过没有”写“未发现”，附查过的范围；“缺资料，不知道”写“待核实”，附缺什么。两者不能混用。**代码在手里没读完的，两种都不能写**；“取决于某实现”“详见代码”一律不写。
10. 发现漏掉的任务、需要拆分或归并的任务、错误的入口、与清单不符的派活方式，用 `progress.py feedback` 记录（子 agent 写在交回的内容里，由主 agent 记录），继续当前任务。不改清单，不自行新增任务。
11. 规则不只来自 `if else`。SQL 的筛选、关联、更新前提、去重和取数上限凡影响处理哪些数据或结果的，都写成规则；循环的范围和次数、参数的默认值和区间也是。先在证据文件的代码登记表中查清业务含义，规则内容再用业务语言写成完整的句子，登记过的条件一个不少，不编号，不出现字段名和表达式。见 [references/where-to-look.md](references/where-to-look.md)。
12. 任务直接读写的实体和表、影响处理行为的配置必须登记；一项都没有时写明查过哪里。配置的当前值没有环境依据就写“未核实”。表名写真实的表，VO、DTO 等 Java 类名要继续找映射。
13. 分清来源：实体编码、业务对象、产品和任务业务类型只取自登记资料，不从类名、表名推算；代码里的 Entity、BO 类不是实体，也不是业务对象。
14. 产物中不写密钥、个人信息和业务数据；联系方式只写角色。
15. 人工清单的说法不能证明代码的行为。两者不同时按代码写，并把差异列入待核清单；代码看不到的，写明“人工清单说明，未核实”，不写进规则。登记完整之前不看详细说明，也不直接打开 `_state/human/`。见 [references/human-notes.md](references/human-notes.md)。
16. 过程脚本和中间结果只放草稿目录的 `tmp/`，主 agent 的放 `_state/tmp/`；不放在产出目录其他位置、代码仓、skill 目录和工作区根目录。
