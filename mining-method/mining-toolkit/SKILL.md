---
name: mining-toolkit
description: 语义挖掘流水线的确定性工具包：元模型差异、契约差异与影响闭包、运行差异、结论用例检查、证据校验、台账对账、稳定性、抽样、无版本记录的产物对比。其他 mining-method 技能要运行 `mm` 命令、或要查快照、契约、台账、结论用例的文件格式时加载。
---

# Mining Toolkit

本技能的目录记为 `<本目录>`。各 mining-method 技能中的 **`mm`** 指：

```
python3 <本目录>/scripts/mining.py
```

Windows 上用 `py` 代替 `python3`（命令找不到时再试 `python`），下文同。

只依赖 Python 3.10 及以上版本的标准库，无需安装。所有子命令都输出 JSON 到标准输出；加 `--md <路径>` 会另写一份 Markdown 摘要，便于给人看。用于把关的子命令，在未通过时退出码为 1。

## 子命令

| 子命令 | 用途 | 把关 |
|---|---|---|
| `metamodel-diff <旧快照> <新快照>` | 比较两版元模型，给每处变更分类 | |
| `impact <差异> --contract ... --no-contract ...` | 元模型差异 × 契约 = 受影响的 skill | |
| `contract-diff --old <目录> --new <目录> [--changed <skill>]` | 新旧契约对比：拓扑变化分类、产出重叠、环、影响闭包 | 有环或产出重叠时 |
| `ledger <台账> [--db <db>]` | 台账对账：候选都有终态，终态与 db 一致 | 是 |
| `check-evidence <db> --repo <代码库>` | 证据指向的代码真实存在 | 是 |
| `crosscheck --source 名=路径 --db 名=路径 ...` | 可选的加强手段：产出与外部清单、独立方法对照，列出对不上的条目、估计覆盖率 | |
| `score <db> --gold <结论用例或埋点> [--bar <及格线>]` | 结论用例检查：人裁决过的结论是否仍然成立；也用于埋点召回率 | 给了 `--bar` 时 |
| `compare --a <db...> --b <db...> --gold <结论用例>` | 基线与改动后各 N 次运行，按多数原则逐条对比，并标出被推翻的结论用例 | 给了 `--fail-on-loss` 时 |
| `stale --report <base.json...> --contracts <目录> --changed <skill>` | 前提变化后，按影响闭包交集找出失效的报告和需要重测的 skill | 有失效时 |
| `artifact-diff <旧库> <新库> [--mapping <对照文件>] [--html <报告>] [--pending <清单>]` | 无版本记录的产物对比：节点配对、逐节点内容差异、结构与数量变化、关系、数据质量，生成 HTML 报告；没配上的节点连同预选候选写入待匹配清单 | |
| `artifact-merge --forward <文件> --reverse <文件> -o <对照文件>` | 合并模型两个方向的节点对应判断，写成对照文件 | |
| `stability <db...>` | 多次运行中时有时无的条目 | |
| `run-diff <旧 db> <新 db>` | 两次运行之间按业务键逐条结论的差异：差异审阅的起点 | |
| `sample <db> --per-class <k> --seed <s> [--gold <结论用例>]` | 按类随机抽样，跳过已有用例的结论，供人抽查 | |

每个子命令的参数见 `mm <子命令> --help`。

## 文件格式

快照、契约、证据、台账、结论用例、加强手段的条目文件、埋点、提案包、前提、迁移记录、对照文件的格式见 [FORMATS.md](FORMATS.md)。

## 自检

```
python3 -m unittest discover -b -s <本目录>/scripts/tests
```

工具输出与预期不符时，先运行自检。自检失败说明工具本身有问题，停下告诉用户，不要绕过工具手工计算。
