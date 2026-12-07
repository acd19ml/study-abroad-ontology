## Mining method

本仓库用 mining-method 开发技能维护挖掘流水线；不确定用哪个技能时运行 `/ask-mining`。

- 从 `human/README.md` 读起：用户对流水线的目标和当前重点。改某个 skill 之前，读它的目的卡 `human/skills/<skill>.md`；判断改动好坏以目的卡为准。
- 事实（各 skill 读写什么、依赖图、执行顺序）：`atlas/`，按需读单张卡，不通读
- 路径、命令、负责人：`docs/agents/mining.md`
- 模型与人的分工：`docs/agents/autonomy.md`
- 术语：`/mining-vocabulary`
