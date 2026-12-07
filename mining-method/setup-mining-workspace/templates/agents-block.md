## Mining method

本仓库用 mining-method 开发技能维护挖掘流水线；不确定用哪个技能时运行 `/ask-mining`。

- 从 `human/README.md` 读起：为什么挖、当前重点、未闭合的缺口。只展开当前任务涉及的语义类别：先读元模型中它的定义描述，再读它的目的 `human/purposes/<类别>.md`，再读 `atlas/matrix.md` 中它的那一行。判断改动好坏以目的和结论用例为准。
- 事实（来源、采集矩阵、各 skill 读写什么、依赖图）：`atlas/`，按需读单张卡，不通读
- 路径、命令、负责人、运行预算：`docs/agents/mining.md`
- 模型与人的分工：`docs/agents/autonomy.md`
- 术语：`/mining-vocabulary`
