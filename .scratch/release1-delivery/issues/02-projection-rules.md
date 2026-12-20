# 02 投影与规则

Status: ready-for-agent
Type: task
Blocked by: 01
出处：Q-230。记录：2026-12-20。

`projection` 模块在启动时加载模型投影（按模型版本）；`rules` 模块的事实与预判接口，求值复用 `model/expr.py`，取数按投影声明的成员路径（实现设计第 6 节第 1 批）。

## 完成条件
- `model/cases.yaml` 的全部正反例在运行时求值器上通过（与 `model/validate.py` 同一套实现，不另写）。
- 平台代码不含元素 ID、成员编号和业务术语（由 04 的检查覆盖，先手工核对）。
