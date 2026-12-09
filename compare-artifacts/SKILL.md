---
name: compare-artifacts
description: 对比两个没有版本记录的已挖掘 db，生成 HTML 差异报告：数量、字段值变化、关系、模型对应和逐节点明细。
disable-model-invocation: true
---

# Compare Artifacts

用户给出两个 db：**旧库**和**新库**，是对同一个挖掘对象（例如同一个产品的两个版本）挖出的语义库，表结构同属一个家族：节点表有 `class_code`、`code` 列，关系表用 `source_metagraph_id`、`target_metagraph_id` 指向节点。表名、其他列、metadata 的内容不限，与业务领域无关。两个库挖掘时用的元模型和 skill 版本都不可考。产出是一份能一眼看懂的 HTML 差异报告。

这是**无版本记录的产物对比**：只描述差异，不判对错，不区分差异来自代码变化还是挖掘变化，也不推测版本。

## 术语

| 词 | 含义 |
|---|---|
| 旧库、新库 | 对比的两边 |
| 业务键 | 节点 `<class_code>:<code>`；关系 `(源业务键, 目标业务键)`。`code` 跨运行稳定 |
| 同一节点 | 业务键相同、code 规范化后相同，或模型判断为同一节点；表里的“同一节点”是这三者合计 |
| 模型判断为同一节点 | 模型判断为同一个东西，只是 code/类名/描述变了；单独列，但仍逐字段比较 |
| 模型判断为不同节点但对应 | 同一 `class_code` 内不是同一个节点但互相对应，例如同一个东西换了一种角度来挖、或拆成了不同的粒度；不比较字段，可一对多 |
| 实质有变化 | 同一节点里内容变化 + 仅证据变化的数量；不含完全无变化的节点 |
| 跨类 | 两边 `class_code` 不同的节点。类型不同、不可比：只按“仅在旧/仅在新”展示，不做模型对照，也不写进对照文件 |
| 候选 | 没对上的节点在另一边可能对应的节点，由脚本预选，每个最多 5 个 |
| 疑似 | 模型判断的可信度：正反两个方向都选中的标“疑似（两次一致）”，只有一个方向选中的标“疑似（不稳定）”；人确认后改为 `confirmed` |
| 对照文件 | `mapping.json`，记录节点对应；下次对比直接复用 |
| 口径变化 | 某个类两边 code 几乎不重合，通常是换了一种东西来挖。只作说明 |
| 路径 | 节点内容中某个值的位置，数组下标记 `[]`；动态键区记为 `<*>` |
| 填充率 | 一类节点中某条路径有值的节点占比 |
| 改名 | 旧库独有路径在已配节点上与新库独有路径取值高度一致；值不变不算内容变化 |

## 工具

本技能目录记为 `<本目录>`。下文的 **`ca`** 指：

```
python3 <本目录>/scripts/compare.py
```

Windows 上用 `py` 代替 `python3`（找不到时再试 `python`）。只依赖 Python 3.10+ 标准库。参数和阈值默认值见 `ca <子命令> --help`；改过阈值，在结论里写明。命令报错先看 `--help`；脚本本身有问题就停下告诉用户，数字一律来自脚本输出。

## 1. 收集输入

确认两个库的路径、哪个旧哪个新；用户有以前确认过的对照文件，一并要来。输出目录默认 `artifact-diffs/<旧库名>-vs-<新库名>/`，最后交付其中四个文件：

| 文件 | 用途 |
|---|---|
| `report.html` | 唯一报告 |
| `diff.json` | 全量明细 |
| `mapping.json` | 节点对应（对照文件） |
| `summary.md` | 结论 |

完成标准：两个库的路径和新旧已确认，输出目录已定。

## 2. 第一次运行

```
ca artifact-diff <旧库> <新库> [--mapping <已有对照文件>] \
  --json <目录>/diff.json --md <目录>/diff.md --pending <目录>/pending.json
```

只读 `diff.md`；`diff.json` 体量很大，需要细节时按键查。

- `diff.md` 写着“无法比较”：节点表没认出来。问用户表名，用 `--node-table`、`--rel-table` 重跑。
- 某条路径几乎在每个节点上都变了（整库统一换掉的值，例如所有节点共有的归属标识或状态）：在结论里点出，告诉用户可以加 `--ignore <路径>` 重跑；忽略与否由用户决定。

完成标准：已识别节点表和关系表，产出了 `diff.md` 和 `pending.json`，知道哪些类是口径变化。

## 3. 没对上的节点：模型判断

`pending.json` 的 `forward`（新库节点，候选在旧库）和 `reverse`（旧库节点，候选在新库）都为空就跳过。只有同一个 `class_code` 内才有候选，跨类的节点不进清单。

**正反两个方向各判断一遍，彼此独立**：

- 正向由子 agent 处理 `forward`，反向由另外的子 agent 处理 `reverse`，互相看不到对方的结果。每个子 agent 处理 50 条，超出的切片分批，例如 `forward[0:50]`、`forward[50:100]`。
- 交给每个子 agent 的任务说明是 [matching-brief.md](matching-brief.md) 的全文，原样给，再告诉它四件事：方向、`pending.json` 的路径、切片、输出文件。输出文件正向写 `<目录>/matches/forward-<批号>.json`，反向写 `<目录>/matches/reverse-<批号>.json`。
- 不能开子 agent 时，自己照 `matching-brief.md` 先做完正向、写入文件，再做反向；在结论里注明两次不是独立做的。

合并成对照文件：

```
ca artifact-merge --forward <目录>/matches/forward-01.json --forward <目录>/matches/forward-02.json … \
  --reverse <目录>/matches/reverse-01.json … [--existing <已有对照文件>] -o <目录>/mapping.json
```

每个文件前都要写参数名。合并规则由脚本执行：两个方向都选中的标“疑似（两次一致）”，只有一个方向选中的标“疑似（不稳定）”；只有两个方向都判为 `same`、且两边都只有这一个对应时才记 `same`，参与逐字段比较，其余记 `related`；跨类条目丢弃；`--existing` 里的条目原样保留。

`mapping.json` 每条的字段：

| 字段 | 含义 |
|---|---|
| `a` / `b` | 旧库 / 新库业务键 |
| `kind` | `same`：同一节点，逐字段比较；`related`：不同节点但对应，只并排展示 |
| `source` | 对应关系从哪来：`model`、`人工`，或其他来源的名字 |
| `confidence` | `confirmed`、`疑似（两次一致）`、`疑似（不稳定）` |
| `reason` | 一句话依据 |

键不在库里、和已有配对冲突的 `same`、跨类的条目不会被使用，列在 `diff.json` 的 `pairing.mapping_issues`。

完成标准：`forward`、`reverse` 的每一条都判断过，或写明了跳过的原因；`mapping.json` 已生成。

## 4. 写结论

带上对照文件重跑，再读这次的 `diff.md`：

```
ca artifact-diff <旧库> <新库> --mapping <目录>/mapping.json \
  --json <目录>/diff.json --md <目录>/diff.md
```

在 `summary.md` 写 3–6 条结论，每条写成一句纯文本：

1. 总体规模：旧/新节点数、同一节点、实质有变化、仅旧/仅新。
2. 变化最大的类：数量、字段消失/新增、典型旧值→新值。
3. 模型判断：模型同一节点、模型不同但对应、单侧、口径变化。
4. 口径说明：跨类未对照、格式差异、截断，以及第 2 步发现的整库统一变化、改过的阈值。

完成标准：3–6 条纯文本，每个数字都能在这次的 `diff.md` 或 `mapping.json` 里找到。

## 5. 生成最终报告

```
ca artifact-report --diff <目录>/diff.json --old-db <旧库> --new-db <新库> \
  --summary <目录>/summary.md --out <目录>/report.html
```

顺序不能跳：对照文件 → 重跑 diff → 读这次的 `diff.md` → 写结论 → `artifact-report`。跳一步，报告和结论的数字就会对不上。中间文件 `_diff_view_data.json` 可以保留，以后重新生成报告用。

沙箱里的 headless 浏览器常常起不来，检查页面脚本用 `node --check` 加一个最小的 DOM stub。报告应满足的标准和验收清单见 [REPORT-STANDARD.md](REPORT-STANDARD.md)，报告看起来不对时对照它排查。

完成标准：`report.html` 是单个文件，体积 ≤30MB，页面脚本检查无报错，页面里有结论、总览、字段值变化统计、字段值变化明细四个板块的标题。

## 6. 交付

告诉用户 `report.html` 的路径和内容，以及 `mapping.json`、`diff.json` 的用途：对照文件里的模型推断，经人确认后把 `confidence` 改成 `confirmed`，下次对比直接用；`diff.json` 是全部明细。再用三五句话复述最重要的结论。

完成标准：路径、口径、模型推断的确认方式、最重要的结论都已说明。
