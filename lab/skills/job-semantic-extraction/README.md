# job-semantic-extraction（给维护者看）

这份 README 写给维护者，不是 agent 执行时读的内容；agent 读 `SKILL.md` 和 `references/`。

- skill 版本：0.1
- 依据：《定时任务语义抽取 skill 设计方案》v0.5

## 目录

```
SKILL.md                     流程、硬规则、单元循环、参考文件索引
references/
  doc-template.md            文档模板、结论标记、编号规则（validate_doc.py 按它校验）
  job-procedure.md           任务单元的 12 步抽取，元模型内容与章节的对应
  extension-dims.md          扩展维度清单 36 项及两档（validate_doc.py 从这里读第一档）
  coverage-baseline.md       元模型字段清单（validate_doc.py 从这里读）与口径约定 B01～B12
  mechanisms.md              各类调度机制：登记解析与入口定位
  shared-units.md            共享单元的抽取内容
  incremental.md             断点续传与增量抽取
  profile.md                 画像字段要求与降级规则
scripts/                     Python 3 + PyYAML + git
  common.py                  公共函数：文档解析、结论解析、哈希、git
  stable_id.py               稳定编号
  validate_doc.py            文档校验
  progress.py                进度清单：init / next / start / done / fail / reset / retire / touch / status
  impact.py                  增量：hash / affected / reuse
  build_index.py             生成 index.md 和反查索引
  search_writers.py          查找写某张表的代码（文本检索）
  extract_comments.py        提取符号的注释（Java、PL/SQL）
```

## 单一事实源

| 内容 | 唯一的出处 | 同步要求 |
|---|---|---|
| 元模型字段清单 | `references/coverage-baseline.md` 中用反引号标出的字段路径 | 元模型改版只改这里，校验脚本自动跟随 |
| 第一档扩展维度 | `references/extension-dims.md` 的标题中“第一档”的标记 | 改档位只改这里 |
| 章节标题、取值集合、必答项编号 | `references/doc-template.md` | 改动时同步修改 `scripts/common.py` 和 `scripts/validate_doc.py` |

## 按暂定做法实现的待决策

设计方案中尚未决定的事项，本版按当前倾向实现：

| 待决策 | 本版做法 | 改动时改哪里 |
|---|---|---|
| D-03 画像以外的发现 | 只写入运行汇总的修订建议，本次不用 | SKILL.md 硬规则 14；profile.md |
| D-04 共享单元识别 | 以画像为准 | shared-units.md |
| D-06 置信度分级 | 确定 / 推断 / 约定 / 待采集 / 冲突 | doc-template.md；common.py |
| D-07 人工整理文字 | 只作对照 | SKILL.md 硬规则 4 |
| D-08 串行或并行 | SKILL.md 按串行写；并行需另加进度清单的写入保护 | SKILL.md；progress.py |
| D-12 停用或重复任务 | 照样抽取，标注 in_use | job-procedure.md 第 9 步 |
| D-13 存储过程 | 提取结构 + 注释，逻辑由模型归纳；没有专门的解析器 | mechanisms.md |
| D-16 特性归属 | 写入第 10 节作为推断 | job-procedure.md 第 11 步 |
| D-21 结论标记语法 | 默认用表格，句子形式只用于概要，标记为〔…〕 | doc-template.md；common.py |
| D-23 处理版本变化 | 全量重抽，不复用 | incremental.md；impact.py |
| D-24 反查粒度 | 记录到符号和行范围，按行范围计算哈希 | incremental.md；impact.py |

## 验证情况

- **已验证**：在一个虚构的小仓库（一个 Java 类、一个 PL/SQL 包，三次提交）上跑通了以下内容：
  - 稳定编号；
  - 注释提取（Java 类、方法；PL/SQL 过程）；
  - 写入方检索；
  - 哈希计算；
  - 任务文档和共享单元文档的校验，包括缺第一档维度、缺必答项、状态迁移无触发方、非法置信度这几类错误能被报出；
  - 进度清单的初始化、完成、失败、重置、续跑列表；
  - 索引生成；
  - 增量判断：无关改动不触发，证据改动会触发，画像变化、skill 版本变化会触发；
  - 结论复用；
  - `last_checked` 更新。
- **未验证**：
  - 没有在真实产品代码上运行过；
  - 没有由 agent 实际按 SKILL.md 走完一个任务；
  - 并行执行。
- **没有实现**：
  - 各调度机制的登记解析脚本，要等画像确定机制后按 `mechanisms.md` 补；
  - 存储过程的结构解析器；
  - 人工整理求差脚本。

## 建议的下一步

1. 按画像格式整理第一版画像（可以从人工整理清单起步）。
2. 选 2～3 个不同机制的任务，让 agent 按本 skill 实际抽取，以此确定 D-21 的标记语法，并修正模板和步骤。
3. 补上目标系统各调度机制的登记解析脚本。
