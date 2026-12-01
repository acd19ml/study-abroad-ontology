---
name: setup-mining-workspace
description: 为语义挖掘流水线仓库配置 mining-method 开发技能：元模型快照位置、流水线依赖、评测布局、运行命令、自主等级。首次使用其他 mining-method 技能前运行一次。
disable-model-invocation: true
---

# Setup Mining Workspace

在流水线仓库里写下其他 mining-method 技能依赖的约定文件。这是提示驱动的技能：先检查依赖，再探查，然后呈现并确认，最后写入。术语见 `/mining-vocabulary`。

## 0. 依赖技能

几个 mining-method 技能会调用 Matt Pocock 的技能：

| 依赖 | 被谁调用 | 上游参考位置 |
|---|---|---|
| `grilling` | `grill-change`、`design-eval` | `skills/productivity/grilling` |
| `domain-modeling` | `grill-change`、`design-eval` | `skills/engineering/domain-modeling` |
| `writing-for-agents` | `mining-retro` | `skills/productivity/writing-for-agents` |

上游仓库：`https://github.com/mattpocock/skills`（MIT 许可证）。

检查每个依赖是否已安装：看可用技能列表里有没有它，或者看 `~/.claude/skills/<名称>/SKILL.md` 是否存在。都装好了就直接进入第 1 步。

缺少依赖时，先告诉用户：缺哪几个、各自被哪些技能用到、将从上面的仓库下载、会装到 `~/.claude/skills/` 下。**等用户确认后再下载**，下载由你自己完成，不需要用户提供链接。用户拒绝时，在完成汇报中写明哪些技能因此不可用。

下载步骤：

1. 新建一个空的临时目录，把上游仓库浅克隆进去：`git clone --depth 1 https://github.com/mattpocock/skills <临时目录>`。
2. 在克隆结果中找到每个依赖的目录：先看上表的参考位置；位置变了，就搜索 `SKILL.md` 中 `name:` 等于该名称的目录。确认找到的 `SKILL.md` 中 `name` 与依赖名一致。
3. 读一遍每个依赖的 `SKILL.md`。它会进入 agent 的指令，内容与上表描述的用途明显不符时，停下告诉用户。
4. 把依赖目录整个复制到 `~/.claude/skills/<名称>/`，连同其中的格式文件和 `agents/` 子目录。目标位置已存在同名目录时不覆盖，告诉用户。
5. 删除临时目录。

新安装的技能，通常要等下一个会话才会出现在可用技能列表中。安装完成后提醒用户这一点。

## 1. 探查

读仓库现状，不做假设：

- `AGENTS.md` / `CLAUDE.md`：是否已有 `## Mining method` 段落。
- `docs/agents/`：本技能以前的产物是否已存在。存在则本次是更新，逐项对比后只改有变化的部分。
- 流水线 skill 的位置：找出 `metamodel-sync`、`db init` 和各挖掘 skill 的目录，以及每个目录下是否有 `contract.json`。
- 元模型快照：`metamodel-sync` 的产物写在哪里，格式是什么。打开最新一份确认它的形状。
- 运行方式：流水线怎么执行（编排脚本、`claude -p`、Makefile 等），单个 skill 能否单独运行，产出的 db 写到哪里。
- 已有的金标、测试样本、评分脚本。
- 工具包：加载 `/mining-toolkit`，按其说明运行自检，确认 `mm` 可用。

## 2. 呈现并逐节确认

汇总已有和缺失，然后按节提问，一节一个回答。每节先给建议，用户一个字就能接受；探查已经确定的节直接跳过。

**A. 元模型快照。** 快照目录和版本命名规则。`mm metamodel-diff` 读 `schema.json`（表结构，形如 `db init` 消费的结构）和可选的 `classes.json`（类与属性定义）。快照格式不同时，问用户：写一个转换脚本放进仓库，还是改 `/mining-toolkit` 的读取逻辑。

**B. 流水线依赖。** 列出每个 skill 的上游产物和下游消费者，画成依赖图，请用户确认。`db init` 是所有写入的唯一入口，放在图的根部。

**C. 契约。** 对每个缺少 `contract.json` 的 skill，按 [contract.json 模板](templates/contract.json) 起草，请用户逐个确认。契约缺失的 skill 会被影响分析当作“影响未知”。

**D. 评测布局。** 建议默认使用 [mining.md 模板](templates/mining.md) 中“评测”一节的布局：评测计划、样本、参照来源文件、埋点、共识金标各有固定位置。样本按代码风格选，每种风格一个，先选最常见的那种。各 skill 的评测计划之后由 `/design-eval` 逐个建立，这里只建目录。

**E. 运行命令。** 记下如何对一个样本运行单个 skill 和整条流水线、产出 db 的路径、台账写在哪里。没有台账时，“未看见”“流转丢失”“误拒”无法区分，提醒用户这一点。

**F. 协作。** 流水线是否由多人开发？是的话，为每个 skill 指定负责人，并指定流水线负责人；确认提案的提交方式（建议一个提案一个分支，通过合并请求提交，按队列合并）。只有一个人开发时，所有负责人都填同一个人，以后再分。

**G. 自主等级。** 展示 [autonomy.md 模板](templates/autonomy.md) 的默认映射，问用户要调整哪些行。审阅人只有一个时，建议把机械类改动放宽到 L0、把差异报告做精简。

## 3. 确认草稿

把要写入的内容整体给用户看，允许修改：

- `AGENTS.md`（或 `CLAUDE.md`）中的 `## Mining method` 段落，按 [agents-block.md](templates/agents-block.md)
- `docs/agents/mining.md`，按 [mining.md](templates/mining.md)
- `docs/agents/autonomy.md`，按 [autonomy.md](templates/autonomy.md)
- 多人开发时：仓库根目录的 `CONTRIBUTING.md`，按 [CONTRIBUTING.md](templates/CONTRIBUTING.md)；已有 `CONTRIBUTING.md` 时，把模板内容合并成其中的一节
- 新起草的 `contract.json`

## 4. 写入

- 选文件：`CLAUDE.md` 存在就改它，否则改 `AGENTS.md`，都不存在就问用户。已有 `## Mining method` 段落时原地更新，不追加重复段落，不动周围内容。
- 创建 `changes/`、`runs/`、`evals/`、`proposals/` 目录（各放一个 `.gitkeep`）。`runs/` 下的 db 体积大，问用户是否加入 `.gitignore`。

## 5. 完成

逐项核对：三个依赖技能都已安装，或用户已明确拒绝安装；`mining.md` 中每个路径都存在；每个流水线 skill 都有契约，或已被用户明确记为“暂无契约”；`mining.py --help` 能运行。告诉用户哪些技能会读这些文件，以后直接改 `docs/agents/*.md` 即可，只有更换布局时才需要重跑本技能。
