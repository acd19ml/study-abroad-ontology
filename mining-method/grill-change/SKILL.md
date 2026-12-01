---
name: grill-change
description: 就元模型变更中需要人判断的条目（语义变化、无人产出的新类或新关系）追问用户，结论落盘。也用于定义新挖掘 skill 的对象边界。
disable-model-invocation: true
---

# Grill Change

调用 Skill 工具，依次加载 `grilling` 和 `domain-modeling`，按它们的方式追问。本技能只划定追问范围、规定结论落在哪里。术语见 `/mining-vocabulary`。

## 范围

- 来自 `/metamodel-impact`：只问 `changes/<变更号>/impact.json` 中 `needs_human` 列出的条目，加上“契约偏差”。其他条目已由脚本定性，不再讨论。
- 来自新增挖掘 skill：问对象边界和判定标准。

事实由你去查：元模型平台上的定义原文、代码库里的实际写法、现有金标中的相关条目。决定由用户做。

## 每类条目要问出的结论

| 条目 | 要得到的结论 |
|---|---|
| 定义或口径变化（`semantic`） | 新旧口径在代码中的判别依据各是什么；规则如何改写；受影响的 skill 是否需要改判定方式 |
| 新类或新关系无人产出（`uncovered`） | 由现有 skill 扩展还是新建 skill；暂不覆盖的话，记为已知缺口 |
| 契约偏差 | 改契约还是改 skill |
| 新挖掘 skill | 对象的边界；正例和反例各 3 个以上，取自真实代码；证据应指向哪里。评测方案留给 `/design-eval` |

处理 `semantic` 变更时，先在金标中按“依据”字段找出依据旧口径的条目，逐条请用户判断：按新口径仍然成立、改判，还是作废。

每条结论都要落到“能写成金标条目或判定规则”的程度。停在“看情况”的条目继续追问，或记为待定并说明缺什么信息。

## 落盘

- 结论写入 `changes/<变更号>/decisions.md`，每条注明对应的变更编号和依据。
- 规则写入 `GLOSSARY.md`，每条附正例和反例，由 `domain-modeling` 维护；难以回退的决定写成 `docs/adr/`。
- 讨论中确认的正例和反例，写入 `changes/<变更号>/gold-proposals.json`，格式同金标，来源记为 `rule-example`。用户在本次讨论中已逐条确认的，标记 `"confirmed": true`，`/review-run` 会整批写入它们。

完成标准：`needs_human` 中的每一条在 `decisions.md` 里都有结论或明确的待定原因。
