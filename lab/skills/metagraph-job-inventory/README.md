# metagraph-job-inventory（给维护者看）

- skill 版本：0.7
- 依据《定时任务语义抽取 skill 设计方案》v0.29 的发现部分。
- 与 `metagraph-job-extract` 解耦，只通过 `Job.md` 传递，见 [references/handoff.md](references/handoff.md)。

| 文件 | 作用 |
|---|---|
| `scripts/scan.py` | 固定快照、盘点文件、提取依赖、按规则搜索全部文本文件 |
| `scripts/inventory.py` | 检查、渲染、发布、导入平台清单、计算证据哈希 |
| `scripts/contract.py` | `Job.md` 的生成与解析、产出目录约定、公共函数，与另一 skill 中的副本完全相同 |
| `references/clock-rules.yaml` | 通用时钟规则和反查规则 |
| `references/inventory-format.md` | 记录字段；取值改动时同步改 `inventory.py` |

## 0.7 的变化

- `Job.md` 的备注新增“人工说明”，写明人工清单中哪一行说明这个任务。只写位置，不抄内容。
- 导入时表头中的换行按空格处理；`row` 仍是记录序号，不含表头。

## 0.6 的变化

- 产出目录固定为 `<产物根目录>/<范围>/job-inventory`，一组仓一个范围；同一范围少了来源、产出目录在代码仓内时拒绝运行。
- 发布前检查有没有约定以外的文件；临时文件放 `_state/tmp/`，发布后清空。
- 旧产出目录不会自动搬移：把原目录移到新位置，项目规则移到 `_state/project-rules.yaml`，再重新扫描。

测试：`python -m unittest discover -s lab/skills/tests`。

## 验证情况

- **已测试**：虚构的两仓小系统上，扫描、GBK 解码、依赖归类保留、命中编号稳定、三种闭合状态、平台清单双向对账、一个任务多条计划、触发方式未知、待定对象、产出目录约定、`Job.md` 的格式与自检、数据库快照作为来源。
- **未验证**：没有在真实代码仓上运行；没有由 Agent 按 `SKILL.md` 完整走过一次；规则的漏检和误中比例未知；大仓的扫描耗时未测。
- **规范依据**：`Job.md` 的格式遵循统一清单标准 v1.0（含 Job 规则卡）和清单类 Skill 规范 v1.1。只遵循其中对输出的规定；命令行参数和总览文件不在本 skill 范围内；目录结构按用户 2026-12-28 的要求自行约定。
- **已知限制**：规则逐行匹配，跨行写法可能漏；压缩包和编译产物只登记为受阻；Gradle 依赖按文本提取，变量和版本目录写法可能漏；“无人调用”等反查由 Agent 完成，没有脚本。
