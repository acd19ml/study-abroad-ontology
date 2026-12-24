# job-inventory（给维护者看）

- skill 版本：0.3（交接契约版本 2）
- 依据《定时任务语义抽取 skill 设计方案》v0.15 的发现部分。
- 与 `job-semantic-extraction` 解耦，只通过交接文件传递，见 [references/handoff.md](references/handoff.md)。

| 文件 | 作用 |
|---|---|
| `scripts/scan.py` | 固定快照、盘点文件、提取依赖、按规则搜索全部文本文件 |
| `scripts/inventory.py` | 检查、渲染、发布、导入平台清单、计算证据哈希 |
| `scripts/contract.py` | 交接契约和公共函数，与另一 skill 中的副本完全相同 |
| `references/clock-rules.yaml` | 通用时钟规则和反查规则 |
| `references/inventory-format.md` | 记录字段；取值改动时同步改 `inventory.py` |

测试：`python -m unittest discover -s lab/skills/tests`。

## 验证情况

- **已测试**：虚构的两仓小系统上，扫描、GBK 解码、依赖归类保留、命中编号稳定、三种闭合状态、平台清单双向对账、一个任务多条计划、触发方式未知单列、发布和防篡改。
- **未验证**：没有在真实代码仓上运行；没有由 Agent 按 `SKILL.md` 完整走过一次；规则的漏检和误中比例未知；大仓的扫描耗时未测。
- **已知限制**：规则逐行匹配，跨行写法可能漏；压缩包和编译产物只登记为受阻；Gradle 依赖按文本提取，变量和版本目录写法可能漏；“无人调用”等反查由 Agent 完成，没有脚本。
