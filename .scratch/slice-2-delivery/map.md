# 切片 2：PS 从 AI 起草到学生定稿

> 历史记录，不再更新：计划改为按发布交付后（Q-169），未完成的事项由[发布 1 交付](../release1-delivery/map.md)和以后的发布承接。

切片卡见 PRD 第 8 节（Q-149）。按工作顺序：先走发现轨（金标 → 模型核对 → 模型就绪门），再走交付轨（两步上线），上线后运营回流。每项一个文件，解决后在文件末尾写 `## Answer`，Status 改为 resolved。

| # | 事项 | 类型 | 状态 | 依赖 |
|---|---|---|---|---|
| [01](issues/01-golden-check-and-draft.md) | 金标：内容检查题与起草题 | grilling | resolved（Q-151） | — |
| [02](issues/02-model-coverage-slice2.md) | 模型按切片 2 范围核对，补缺口 | task | in-progress | 01 |
| [03](issues/03-drafting-model-choice.md) | 起草用的大模型比较 | task | needs-triage | 01 |
| [04](issues/04-delivery-step1-data-flow.md) | 交付第一步：数据与流程（后端、接口、页面） | task | needs-triage | 02；ux-design 24～26 |
| [05](issues/05-delivery-step2-ai.md) | 交付第二步：接入 AI 起草、修改、内容检查 | task | needs-triage | 03、04 |
| [06](issues/06-release-and-feedback.md) | 上线与运营回流 | task | needs-triage | 05 |
