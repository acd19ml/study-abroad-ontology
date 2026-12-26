# 模块详细设计：`projection` 投影

- 状态：用户已审阅（2026-12-20，Q-208）。
- 依据：[总架构](../../../architecture/overview.md) 2、9.7；[ADR 0003](../../../../adr/0003-engineering-conventions.md) 第 4 节。

## 1. 职责

- **生成**（发布流水线，不在服务内运行）：从 `model/` 确定性生成投影文件，带模型版本号，随代码部署。
- **加载**（服务启动时）：读取投影文件，提供只读查询；运行时不读 `model/` 下的 YAML。

## 2. 投影内容

| 投影 | 内容 | 使用者 |
|---|---|---|
| 规则库 | 每个业务活动的前置条件表达式、执行方式与执行等级、后置结果的成员、产生的事件；约束规则（作用对象或活动、表达式、违反时的处理）；业务事实口径（是否留存） | `rules`、`activity`、`control` |
| 状态机 | 每个有状态的对象：状态编号、转换（从、到、活动、条件） | `activity` |
| 策略 | 触发事件 → 目标活动、条件；定时策略；每个事件携带的数据的名称 | `activity`、`tasks` |
| 存储映射 | 对象 → 表、成员 → 列、关系 → 外键路径；与数据表明细同一套映射规则；对象的完整标识（成员、到一关联、“关联.成员”路径），用来给实例起名称 | `rules`、`ask_ai` |
| 语义服务索引 | BA-L1 全部 `active` 元素按元模型写成节点与边（Q-245）：节点含编号、类别、名称、别名、各说明字段、成员（含义、取值、为空时）、出处编号，术语节点的定义取自 `GLOSSARY.md`；边含起点、关系名称、关系编号、反向说法、终点，关系只取元模型定义的。成员归一、反向关系、去重在生成时完成。不收发布范围（运行时按是否注册了处理函数判断） | `semantic` |
| 界面名称与口径 | 成员编号 → 名称、含义、为空时；状态与取值编号 → 名称；规则 ID → 说明文字 | `web`（`/projection/labels`）、拦截时的说明 |
| 系统权限 | 系统角色 → 权限 → 接口，从授权表采集；只供查询，不用于权限检查 | `semantic` |

全部带同一个模型版本号（ADR 0003 第 4 节）。

## 3. 生成

```mermaid
flowchart LR
  M[model/contexts/apply/*.yaml] --> V[model/validate.py<br/>错误为 0 才继续]
  V --> G[投影生成脚本]
  G --> F[projection/*.json<br/>带模型版本号]
  F --> D[随代码一起部署]
```

- 生成脚本放在 `model/` 下（与 `tables.py`、`states.py` 同类），输出到 `server/projection/data/`，不手改；本地检查核对投影与模型一致（与 `tables.py --check` 同法）。
- 模型版本号：最近的 `model-v*` 标签加模型源所在提交的短哈希（ADR 0003 第 4 节）。
- 发布 1 只投影发布 1 用到的元素吗？不裁剪：投影全部 `status: active` 的元素，未上线活动在接口层没有路由、在 `activity` 中没有处理函数，自然调用不到；问 AI 按模型回答它们“不在本次发布”（PRD 第 8 节，界面只露出本次能用的功能）。

## 4. 加载与查询

```python
class Projection:
    version: str
    def activity(self, activity_id) -> ActivitySpec
    def transitions(self, object_type, activity_id) -> list[Transition]
    def policies_for(self, event_id) -> list[Policy]
    def storage(self, object_name) -> StorageSpec
    def label(self, key) -> Label
```

- 启动时一次性载入内存，进程内只读；换投影即重新部署。
- 启动核对：投影版本号与构建镜像时写入的 `MODEL_VERSION` 一致，不一致拒绝启动（[部署与运维](../../deployment.md)第 2 节）。本地开发和自动测试没有这项配置，不核对。

## 5. 状态与异常

| 情形 | 处理 |
|---|---|
| 投影文件缺失或损坏 | 拒绝启动 |
| 投影版本与镜像中的模型版本不一致 | 拒绝启动，日志写两边版本 |
| 查询不存在的元素 | 抛错误；属于程序错误或投影过期 |

## 6. 测试约束

- 生成脚本：同一提交重复生成结果一致。
- 本地检查：投影与模型一致；平台代码中没有元素 ID。
