# metagraph-job-extract（给维护者看）

- skill 版本：1.0
- 依据《定时任务语义抽取 skill 设计方案》v0.25 的业务语义挖掘部分。
- 发现任务的部分已移到 `metagraph-job-inventory`，两者只通过 `Job.md` 衔接，见 [references/handoff.md](references/handoff.md)。

| 文件 | 作用 |
|---|---|
| `scripts/contract.py` | `Job.md` 的生成与解析、公共函数，与另一 skill 中的副本完全相同 |
| `scripts/progress.py` | 解析 `Job.md`、管理进度、记录反馈 |
| `scripts/standard.py` | 解析标准文档的表格，检查章节、字段、枚举、规则写法和各章是否一致 |
| `scripts/validate_doc.py` | 把标准文档和证据文件放在一起校验；第一档检查项从 `extension-dims.md` 读取 |
| `scripts/impact.py` | 证据哈希、代码变化影响的单元、标准改版的重做范围、可沿用结论 |
| `scripts/build_index.py` | 生成索引、可导入的关系列表 `relations.csv` 和表清单 `entities.csv` |
| `scripts/code_size.py` | 统计追踪过的方法的代码规模 |
| `scripts/search_writers.py`、`scripts/extract_comments.py`、`scripts/stable_id.py` | 查写入方、取注释、算编号 |
| `references/doc-template.md` | 标准文档格式和完整样例，测试会校验样例；改动时同步 `scripts/standard.py` |
| `references/concepts.md` | 每个概念是什么、不是什么、从哪来、怎么认 |
| `references/concept-check.yaml`、`scripts/concept_check.py` | 开工前的理解检查 |
| `references/where-to-look.md` | 规则、配置、实体和表从哪里找 |
| `references/standard-changes.yaml` | 标准每次改版的登记，`impact.py` 据此判断重做范围 |
| `references/evidence-template.md` | 证据文件格式；改动时同步 `scripts/common.py` 和 `validate_doc.py` |

测试：`python -m unittest discover -s lab/skills/tests`。

## 1.0 的变化

起因：一份实际产出格式基本合格，但表名是 Java 类名，规则写成“取决于 DAO 实现”，流程引擎没有展开。旧脚本只查格式和缺口登记，拦不住这些。

- 按标准 V0.4 改用企业 S2A 通用模板的章节，不再有 YAML；`standard.py` 改为从固定表头的 Markdown 表格读取。文件名改为 `S2A-TASK-任务名称-版本.md`，换版本时旧文件移到 `_state/history/`。
- 新增代码架构、规则目录、消费指引、证据与待核；关系移进标准文档，证据文件由六节减为四节。
- 同一应用内必须追到 SQL 和流程节点。推给代码的说法、类名当表名直接报错。
- 缺口必须写原因，只有五类原因和“存在冲突”可用；写“缺来源”时，已提供的仓和已存在的文件不算缺。
- 标准文档中的代码位置必须落在引用的证据片段内。
- 新增必答项 IS-MIDWAY（程序中断后停在中间状态），理解检查由 12 题增加到 16 题。
- 旧文档不能通过新校验，直接重新挖掘。

## 0.9 的变化

- 按标准 V0.3 补概念说明和开工前的理解检查。
- 实体改为“登记过的业务主表”：代码只负责找到表，实体编码从登记资料匹配。`relatedEntities` 以 `tableName` 为标识，`dataOperations.entity` 改为 `tableName`。
- 新增可选输入“登记资料”和同名的证据类型。产品、业务对象、任务业务类型、实体编码没有这类证据就不能填，由脚本检查。
- 目前没有实体清单，实体编码全部待匹配，汇总在 `entities.csv`。拿到清单后批量回填的脚本还没有做。

## 0.8 的变化

- 按标准 V0.2 改写文档结构：没有文件头，第一章是 YAML 代码块，正文由七章改为十四章。
- YAML 列表的每一项在对应章节单独成节，编码、名称、顺序一致，并写全固定要点，由脚本检查。`content`、`usage` 字段取消，内容写在小节中。
- 新增 `relatedEntities`、`relatedConfigurations`，新增对应的查找策略。实体、数据操作、关系和开关互相核对。
- 证据文件记录 `standard_version`。`impact.py standard` 按改动类型列出要转换、整理、补查和重做的部分；`reuse` 不再因 skill 版本不同而全部重做，`--skill-version` 参数取消。

## 0.7 的变化

- 标准 2026-12-24 增补后同步：新增 `category`、`carrier`、`switchConfig`、`dataOperations`、`potentialIssues`，规则增加“关联实体属性”，颗粒度增加 OTHER。主类共 18 个字段。
- SQL 筛选条件明确算规则。证据文件第 4 节新增查询条件对照表，校验每个条件都有去向。
- 有 READS 或 WRITES 却没有 `dataOperations`、`category` 与清单的触发方式不一致，都不能通过。
- 0.6 的文档缺少查询条件对照表，不能通过新校验，需要重新挖掘。

## 0.6 的变化

- 任务文档改为企业《定时任务业务语义标准》（V0.1 评审稿）的 ScheduledTask 格式：主类 13 个字段，正文七章，规则用 `【RULE_…】` 写法。原来的 9 节模板取消。
- 证据、关系、缺口和技术检查移到同名的证据文件，用“位置”指向标准文档。“置信度”改为“核实状态”，“待采集”改为“待核实”。
- 关系改用标准编码，增加 SUPPORTS，并汇总为 `relations.csv`。
- 旧文档不能通过新校验，需要重新挖掘。

## 0.5 的变化

- 改为解析 `Job.md`，不再读取 `handoff/*.yaml`；`progress.py init` 的参数由 `--handoff` 改为 `--list`。
- 任务编号改为 `JOB-0001`。清单不再携带时间，抽取时按证据位置读原文。

## 0.4 的变化

- 规则移到第 4 节对应步骤下，写清满足和不满足各怎样；第 5 节改为参数和配置。
- 新增参数表、关系表，以及数据范围四项、重跑四项必答。
- “未发现”和“待采集”分开。
- 新增 `references/acceptance-questions.md`，用问答检查文档是否够用。

## 与 0.2 的不兼容变化

- 不再读系统画像，改读交接文件；`progress.py init` 的参数随之改变。
- 任务文档由 13 节技术章节改为 9 节业务问题，技术内容集中到依据区。
- 证据改为独立编号，结论引用编号；旧文档不能通过新校验，需要重新挖掘。

## 验证情况

- **已测试**：虚构小系统上，标准字段、章节、规则、证据位置、关系、缺口和必答项的校验，样例通过校验、推给代码的话和类名表名被拦住、缺口原因、代码位置与证据片段对应、代码规模、只凭 `Job.md` 初始化、文档校验、完成标记、反馈、索引、按片段判断影响和沿用结论、换用新清单、人工改动后的 `Job.md` 照常解析、结构损坏时报出行号。
- **未验证**：没有在真实代码上运行；没有由 Agent 按 `SKILL.md` 完整挖过一个任务；标准格式和证据文件没有用真实样例校准；同一产出目录不支持多个进程同时写。
- **没有实现**：存储过程的结构解析器。

计划缺时区或启用状态、缺任务类型、正文出现代码标识、有释放锁没有加锁、“处理中”之类的状态没有出口、证据片段像 SQL 却不在对照表中、像读配置却没有登记，只报警告，不拦截。对照表漏抄了某个条件，脚本查不出来。没有写进证据的表和配置，脚本也查不出来。旧文档的格式转换由 Agent 做，没有自动转换脚本。结论是否真的被证据支持，脚本判断不了，靠复核。
