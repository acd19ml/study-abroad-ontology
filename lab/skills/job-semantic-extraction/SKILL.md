---
name: job-semantic-extraction
description: 定时任务语义抽取：从产品代码仓中为每个定时任务产出以任务为中心、带证据的 markdown 语义文档。用于首次抽取、续跑中断的抽取、代码或画像变更后的增量抽取。
---

# 定时任务语义抽取

为系统画像列出的每个定时任务写一份 markdown 语义文档，内容覆盖任务的全部有效信息：元模型要求的内容是底线，扩展维度清单是补充，二者都不决定文档格式。多个任务共用的部分（任务数据表、分发器、基类、调度框架）各写一份共享单元文档，任务文档只引用。每条结论都带稳定编号、依据、取法、置信度和证据，供审阅、评测、复用和增量使用。

## 输入

| 输入 | 说明 |
|---|---|
| 系统画像 | 指定版本，只读。告诉你每类信息在哪里：调度机制、登记位置、入口、存储过程、配置、任务全集、可用来源、搜索范围。字段要求见 [references/profile.md](references/profile.md) |
| 代码仓 | 按本次指定的提交读取；不在 git 中的来源按画像声明的方式读取 |
| 产出目录 | 存放 `index.md`、`jobs/`、`shared/`、`runs/`、`_state/` |
| 人工整理清单 | 可选，只作入口索引和对照，不作证据 |

脚本在 `scripts/` 下，需要 Python 3、PyYAML、git。每个脚本都支持 `--help`。

## 硬规则

1. 每条结论都附证据；需要归纳的内容缺证据时写“待采集”。
2. 调度信息（周期、周期语义、并发策略、租户策略、参数）只取自调度登记；登记不可得时写“待采集”。
3. 错误码、配置键、表名、任务名等原样内容，由脚本或原文逐字抄录；没有显式错误码时写日志特征。
4. 人工整理清单只用于对照；它与代码不一致时，记入运行汇总的差异清单。
5. “全部写入方”“全部异常”“未发现”这类结论都附上已搜索的范围。
6. 登记值与代码缺省值等来源冲突时，两边都写并注明哪个生效；判断不了时置信度写“冲突”。
7. 只读元数据和配置；运行数据只用汇总，且只在画像声明允许时使用。
8. 联系方式写角色或团队；产物中只出现脱敏后的配置值。
9. 依据约定或推断得出的结论，在取法和置信度中如实标明。
10. 结论编号按 [references/doc-template.md](references/doc-template.md) 的规则由内容特征算出（`scripts/stable_id.py`），同样的内容在每次运行中得到同样的编号。
11. 描述类内容（是什么、为什么、步骤说明、规则目的、含义）优先依据注释；行为类内容（条件、阈值、读写、状态变化、顺序）以代码为准；注释与代码行为冲突时只采用代码，依据标“代码”。
12. 第一档扩展维度逐项给出结论；确实没有的写“未发现”和查找范围。
13. 单元文档先写到 `<目标路径>.tmp`，校验通过后再改名为正式文件，然后才在进度清单中标记完成。
14. 画像以外的发现只写进运行汇总的“画像修订建议”，本次抽取依据画像已列出的内容。

## 一次运行

### 1. 确定运行身份和待处理单元

- 记下运行身份：画像版本、skill 版本、模型、各来源快照（git 仓的提交号；非 git 来源的更新时间或内容哈希）。
- 初始化或更新进度清单：`python scripts/progress.py init --state <产出目录>/_state --profile <画像文件>`。
- 产出目录中已有上次的产物时，属于续跑或增量运行，按 [references/incremental.md](references/incremental.md) 计算受影响的单元，并把它们重新标为待处理。
- 在 `runs/<运行编号>.md` 的开头写下运行身份和本次运行类型（首次、续跑、增量）。

**完成标准**：`python scripts/progress.py next --state <产出目录>/_state` 列出的就是本次要处理的全部单元，并且运行身份已写入运行汇总。

### 2. 处理共享单元

按调度框架 → 分发器 → 基类或模板 → 任务数据表的顺序，逐个处理进度清单中待处理的共享单元。每类的抽取内容见 [references/shared-units.md](references/shared-units.md)。每个单元都走“单元循环”（见下）。

**完成标准**：进度清单中所有共享单元都是“完成”或“失败”。

### 3. 处理任务单元

逐个处理待处理的任务单元，按 [references/job-procedure.md](references/job-procedure.md) 的步骤写满文档的每一节。每个单元都走“单元循环”。

**完成标准**：进度清单中所有任务单元都是“完成”或“失败”。

### 4. 收尾

- 生成总索引和反查索引：`python scripts/build_index.py --out <产出目录>`。
- 补全 `runs/<运行编号>.md`：处理范围；失败单元及原因；画像修订建议（附证据）；疑似停用或重复的任务；人工整理差异清单（提供了人工整理时）；清单之外的新发现；元模型缺口。

**完成标准**：进度清单中没有“进行中”的单元，运行汇总的每一节都有内容或写明“无”。

## 单元循环

每个单元（任务或共享单元）都按以下顺序处理：

1. `python scripts/progress.py start <单元标识> --state ...`
2. 增量运行时，先取可复用的结论：`python scripts/impact.py reuse ...`（见 [references/incremental.md](references/incremental.md)），复用的结论原样保留。
3. 抽取，写入 `<目标路径>.tmp`。
4. `python scripts/validate_doc.py <目标路径>.tmp --repos <仓名>=<路径> ...`，按报告修正，直到无错误。
5. 把 `.tmp` 改名为正式文件。
6. `python scripts/progress.py done <单元标识> --doc <正式文件> --state ...`

无法完成时：`python scripts/progress.py fail <单元标识> --reason "<原因>" --state ...`，然后继续下一个单元。

## 参考文件

| 什么时候读 | 文件 |
|---|---|
| 写任何单元文档之前：模板、结论标记、编号规则、置信度 | [references/doc-template.md](references/doc-template.md) |
| 抽取任务单元的每一步，以及元模型要求的每项内容从哪里取 | [references/job-procedure.md](references/job-procedure.md) |
| 写第 2、4、7、9、10、11 节的扩展维度时 | [references/extension-dims.md](references/extension-dims.md) |
| 解析调度登记、定位入口时 | [references/mechanisms.md](references/mechanisms.md) |
| 抽取共享单元时 | [references/shared-units.md](references/shared-units.md) |
| 写元模型覆盖对照，或遇到 cron、任务类型、配置分类等口径问题时 | [references/coverage-baseline.md](references/coverage-baseline.md) |
| 续跑或增量运行时 | [references/incremental.md](references/incremental.md) |
| 画像缺项、来源不可得，需要降级时 | [references/profile.md](references/profile.md) |
