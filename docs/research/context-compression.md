# 上下文压缩模块：Claude Code、Codex、DeepSeek Harness、pi 的架构与详细设计

- 日期：2026-12-25
- 范围：对话变长后，各家怎样减少发给大模型的内容。逐个写模块组成、数据结构、执行流程、关键算法和失败处理，再逐项比较。不写本项目选哪种。
- 依据：Codex、DeepSeek Harness、pi、LangChain 的内容来自源码；Claude Code 不开源，来自官方文档，文档没写的标“未公开”。作者的判断标“推断”。版本和文件位置见第 9 节。
- 提示词：DeepSeek Harness 和 LangChain 照录原文；pi、Codex 和 Claude API 用中文逐条写出全部要求，原文按第 9 节的位置查看。

每家用同一套图，各回答一个问题：

| 图 | 回答什么 |
|---|---|
| 组件图 | 由哪些部分组成，谁依赖谁 |
| 前后对比图 | 压缩前后，保存的和发送的各是什么 |
| 流程图 | 在什么条件下走哪一步 |
| 时序图 | 一次压缩中，各部分按什么顺序互相调用，传了什么 |
| 状态图 | 一次压缩有哪些状态，什么事件使它变化（只在有状态的地方画） |

## 1. 先看结论

四家都由同样的六个部分组成，差别在每个部分的做法。

| 部分 | Claude Code | Codex | DeepSeek Harness | pi |
|---|---|---|---|---|
| ① 计量：现在有多大 | 未公开 | 服务商返回的用量，加之后新增内容的估算 | 独立的计量服务，逐条消息计价 | 最近一次回答的用量，加之后新增内容的估算 |
| ② 触发：何时压缩 | 约为窗口减 3.3 万 | 窗口的 90% | `min(窗口×80%, 窗口−输出预留−65,536)` | 窗口减 16,384 |
| ③ 选取：压哪一段，留哪一段 | 整段对话写成摘要；留多少原文未公开 | 用户消息留原文，其余全部压掉 | 最早一段压掉，最近 16% 留原文 | 最早一段压掉，最近约 2 万 token 留原文 |
| ④ 摘要：谁写，怎样写 | 重发原对话；用哪个模型未写明 | OpenAI 模型由服务端写，返回密文；其他模型自己写，重发原对话 | 上次回答的模型，重发原对话 | 当前模型，对话转成文本另发 |
| ⑤ 写入：怎样替换 | 摘要替换历史，再从磁盘重载规则、计划 | 写入一份完整的新历史 | 追加事件，用一条摘要消息替换一段编号 | 追加一条记录，指明从哪一条开始保留 |
| ⑥ 失败：写不出摘要怎么办 | 反复压缩无效时停止并报错 | 重试；本地方式超长时逐条删最早的 | 保持原样，记警告，继续这一轮 | 保持原样，报告失败 |

窗口 20 万 token、输出预留 3.2 万时，按源码中的公式计算：

| | 触发点 | 压缩后保留的原文上限 |
|---|---|---|
| Codex | 180,000（另有 190,000 的硬上限） | 用户消息：服务端方式 64,000，本地方式 20,000 |
| DeepSeek Harness | min(160,000, 102,464) = 102,464 | (200,000−32,000)×16% = 26,880 |
| pi | 183,616 | 约 20,000 |

DeepSeek Harness 早很多，是因为多留了 65,536 的余量，给这一步的工具结果和摘要请求本身使用。窗口越大，这个余量的影响越小。

## 2. pi

最小的完整实现，适合先读。

### 2.1 组成

```mermaid
flowchart TD
  AS[AgentSession<br/>检查时机、重试、发事件] --> CP[compaction.ts<br/>计量、选切点、写摘要]
  AS --> SM[SessionManager<br/>会话文件，只追加]
  CP --> UT[utils.ts<br/>对话转文本、收集文件清单]
  CP --> LLM[大模型]
  EXT[扩展：session_before_compact] -. 取消或提供自己的摘要 .-> AS
  SM --> PJ[buildSessionProjection<br/>算出实际发送的消息]
  PJ --> AS
```

`compaction.ts` 只负责计算，不读写会话文件；读写由 `SessionManager` 完成，时机由 `AgentSession` 决定。

### 2.2 数据结构

会话是一个只追加的文件，每行一条记录，用父编号连成树。压缩追加一条：

| `CompactionEntry` 字段 | 含义 |
|---|---|
| `summary` | 摘要全文 |
| `firstKeptEntryId` | 从哪一条开始保留原文 |
| `tokensBefore` | 压缩前的 token 数 |
| `usage` | 写摘要花的用量 |
| `details.readFiles / modifiedFiles` | 读过、改过的文件 |
| `systemMessage` | 压缩时的系统提示和工具 |

旧记录不删除。发送内容每次重新计算：**最新一条压缩记录 + 从 `firstKeptEntryId` 起的原记录 + 压缩之后的记录**。更早的压缩记录不参与。

```mermaid
block-beta
  columns 8
  h1["会话文件"] a1["系统提示"] a2["U1"] a3["A1、R1"] a4["U2"] a5["A3、R3"] a6["压缩记录"] a7["U3"]
  h2["实际发送"] b1["系统提示"] b2["摘要"]:3 b5["A3、R3 原文"]:2 b7["U3"]
  style h1 fill:none,stroke:none
  style h2 fill:none,stroke:none
  style a6 fill:#fde68a
  style b2 fill:#fde68a
```

上下对齐：U1 到 U2 这一段由摘要代替，压缩记录的 `firstKeptEntryId` 指向 A3。会话文件只追加，原文都在。

### 2.3 流程

```mermaid
flowchart TD
  T1[回答结束后] --> C{超过 窗口−16384 ?}
  T2[同一轮中，下次请求前] --> C
  T3[服务商报超长，或输出因空间不足被截断] --> O{本轮已恢复过一次?}
  O -->|是| E[报错，不再试]
  O -->|否| D[去掉失败的回答]
  C -->|是| P[prepareCompaction：选切点]
  D --> P
  P --> H[扩展可取消或替换]
  H --> S[写摘要]
  S -->|成功| A[追加 CompactionEntry]
  S -->|失败| F[不写入，报告失败]
  A --> R[超长引起的：重新请求一次]
```

### 2.4 关键算法

**计量。** 取最近一次有效回答的 `usage`（输入 + 输出 + 缓存读写）作为基数，之后的消息按“字符数 ÷ 4”估算，图片按 4,800 字符算。压缩之前的 `usage` 作废，否则刚压缩完，旧用量会再次触发压缩。

**选切点。** 从最新一条往前累加，累加到 20,000 时停，在该处或之后最近的合法位置切：

- 用户消息、助手消息可以作为保留段的开头；工具结果不可以，否则它对应的调用被压掉了。
- 切点落在一轮中间时，这一轮的前半段单独写一份短摘要（原始请求、已有进展、后文需要的信息），接在主摘要后面。所以一轮特别长也能压缩。

伪代码：

```text
累计 = 0
从最后一条往前逐条：
    累计 += 估算(这一条)
    如果 累计 >= 20000：
        切点 = 这一条或它之后，第一条不是工具结果的消息；没有则取最后一个合法位置
        停止
切点前紧邻的、不进上下文的记录（如改模型）一并划入保留段
如果 切点不是用户消息：
    轮首 = 往前找到的第一条用户消息
    历史段 = [上次边界, 轮首)      → 主摘要
    半轮段 = [轮首, 切点)          → 半轮摘要
否则：
    历史段 = [上次边界, 切点)      → 主摘要
```

“上次边界”是上一次压缩保留段的开头。所以上次保留的原文，这次会进入摘要。

**文件清单。** 由程序生成，见 2.5 节末尾。

### 2.5 写摘要的请求

**请求组成。** 只有两条消息，与原对话无关：

| 位置 | 内容 |
|---|---|
| 系统提示 | 你是写上下文摘要的助手；任务是读一段用户与 AI 助手的对话，按指定格式输出结构化摘要。不要继续对话，不要回答对话中的问题，只输出摘要 |
| 用户消息 | `<conversation>` 对话文本 `</conversation>`；有旧摘要时再加 `<previous-summary>` 旧摘要 `</previous-summary>`；最后是下面的提示词；用户用 `/compact` 写了关注点时，末尾加一行“额外关注” |

**对话文本的格式：**

```text
[User]: 修复登录报 500，不要改表结构

[Assistant]: 我先看登录代码。

[Assistant tool calls]: read(path="src/auth.ts")

[Tool result]: 前 2000 字符……

[... 8421 more characters truncated]
```

思考内容不写入。工具结果只留开头，不留结尾。

**首次摘要的提示词。** 说明上面是要摘要的对话，写成供另一个模型接着工作的检查点，并**严格**使用下面的格式：

| 小标题 | 要求填写的内容 |
|---|---|
| `## Goal` | 用户想完成什么；会话有几个任务时可以列多项 |
| `## Constraints & Preferences` | 用户提到的约束、偏好、要求；没有写“(none)” |
| `## Progress` / `### Done` | 已完成的工作，`- [x]` 列表 |
| `### In Progress` | 正在做的，`- [ ]` 列表 |
| `### Blocked` | 阻碍进展的问题 |
| `## Key Decisions` | 每条为“决定：简短理由” |
| `## Next Steps` | 接下来做什么，按顺序编号 |
| `## Critical Context` | 继续工作需要的数据、例子、引用；没有写“(none)” |

结尾要求：每节简短；文件路径、函数名、错误信息必须原样保留。

**更新摘要的提示词。** 说明上面是**新增的**对话，要并入 `<previous-summary>` 中的摘要。规则六条：

1. 旧摘要的已有信息全部保留。
2. 加入新的进展、决定和上下文。
3. 已完成的从“进行中”移到“完成”。
4. 按已完成的内容更新“下一步”。
5. 路径、函数名、错误信息原样保留。
6. 不再相关的内容可以删除。

格式与首次相同，每个小标题下注明是“保留旧的，加入新的”还是“按现状更新”。第 1 条与第 6 条有冲突，靠模型判断，旧决定是否还有效没有程序检查。

**半轮摘要的提示词。** 说明这是进行中对话的较早部分，后文另外保存，不需要还原。三个小标题：原始请求、目前进展、理解后文所需的信息。只写上文明确出现的，不推测后文。

**请求参数：**

| 参数 | 值 |
|---|---|
| 模型 | 当前会话的模型 |
| 工具 | 不带 |
| 输出上限 | 不单独设置，用模型自己的上限 |
| 思考强度 | 与会话相同；会话关闭思考时不带 |
| 缓存 | `cacheRetention: "none"`，这段文本只用一次 |
| 重试 | 通用策略，默认最多 3 次，间隔从 2 秒开始加倍 |

**返回后的处理：** 出错、被截断或含工具调用时抛出异常；否则取文本，拼成：

```text
主摘要

---

**Turn Context (split turn):**          ← 只有切在一轮中间时才有

半轮摘要

<read-files>
src/config.ts
</read-files>

<modified-files>
src/auth.ts
</modified-files>
```

文件清单由程序从 `read`、`write`、`edit` 调用的 `path` 参数收集，加上一次压缩记录中的清单；既读又改的只列在修改中。不经过大模型，压缩多少次都不会丢。

**下一次请求中的样子：** 系统提示 → 一条用户消息（说明“此前的对话已压缩成下面的摘要”，摘要放在 `<summary>` 标签中）→ 保留的原文 → 之后的消息。

**一次压缩的时序**（回答结束后达到触发点，正常完成）：

```mermaid
sequenceDiagram
  autonumber
  participant AS as AgentSession
  participant SM as SessionManager
  participant CP as compaction.ts
  participant LLM as 大模型
  AS->>AS: 回答结束，取 usage，超过触发点
  AS->>SM: 取当前分支的记录
  SM-->>AS: 记录列表
  AS->>CP: prepareCompaction（记录，设置）
  CP-->>AS: 切点、历史段、半轮段、旧摘要、文件操作
  AS->>CP: compact（以上内容，模型）
  CP->>LLM: 对话文本 + 旧摘要 + 提示词
  LLM-->>CP: 主摘要
  opt 切在一轮中间
    CP->>LLM: 半轮文本 + 半轮提示词
    LLM-->>CP: 半轮摘要
  end
  CP->>CP: 检查截断和工具调用，拼上文件清单
  alt 成功
    CP-->>AS: 摘要、保留起点、用量
    AS->>SM: 追加 CompactionEntry
    AS->>SM: 重新计算发送内容
  else 失败
    CP-->>AS: 异常
    AS->>AS: 发出失败事件，会话文件不变
  end
```

两次大模型请求先后进行，不是同时。用户在整个过程中等待。

### 2.6 失败处理

| 情况 | 处理 |
|---|---|
| 网络中断等临时错误 | 按通用重试策略重发 |
| 摘要被截断 | 失败，不写入 |
| 模型没写摘要而去调用工具 | 失败，不写入 |
| 压缩后重新请求仍然超长 | 报错，提示减少内容或换窗口更大的模型 |
| 摘要为空或比原文还长 | 不检查 |

**怎样识别超长。** 服务商没有统一的错误码，pi 用三种方式判断：错误文字匹配一组正则（覆盖二十多种服务商的写法，并排除限流错误）；请求成功但输入用量大于窗口；因长度停止、输出为 0 且输入达到窗口的 99%。

## 3. DeepSeek Harness

四家中对“压缩期间历史被改动”和“写到一半崩溃”处理得最严。

### 3.1 组成

```mermaid
flowchart TD
  PRE[agent/pre-step<br/>每步请求前] --> ENG
  ERR[agent/request-error<br/>服务商报超长] --> ENG
  CMD["/compact 命令"] --> ENG
  ENG[BasicCompactionEngine] --> CFG[config.ts<br/>按模型算触发点和保留量]
  ENG --> TM[tokenMeter<br/>计量服务]
  ENG --> PR[toolResultPruner<br/>剪短工具结果，可选插件]
  ENG --> RG[region.ts<br/>选范围，执行替换]
  RG --> SU[summarizer.ts<br/>写摘要]
  SU --> LLM[大模型]
  RG --> LOG[会话事件日志]
```

接口 `CompactionEngine` 与实现分成两个包，可以换掉整个实现；只想换摘要写法的，覆盖 `summarize()` 一个方法。

### 3.2 数据结构

会话是事件日志，每个事件有编号。另有一份“当前表面”（surface），是现在要发送的事件编号列表。压缩不改旧事件，只追加新事件并替换列表中的一段：

| 顺序 | 事件 | 内容 |
|---|---|---|
| 1 | `compaction/start` | 压缩编号、所属轮次。**同时是锁**：有 start 没有 end 时，不允许再次压缩 |
| 2 | `compaction/summary` | 摘要、被代替的编号范围和列表、使用的模型、用量、模型原始输出 |
| 3 | `user/message` | 摘要包上说明文字，操作为“替换编号 a 到 b” |
| 4 | `compaction/end` | 正常结束，或附错误信息 |

剪短工具结果时，追加 `compaction/prune` 和一条新的 `tool/result`，替换原来那一条。

```mermaid
block-beta
  columns 8
  h1["事件日志"] a1["1 系统提示"] a2["2～41 旧消息"] a3["42～60 最近消息"] a4["61 start"] a5["62 summary"] a6["63 摘要消息"] a7["64 end"]
  h2["压缩前的表面"] b1["1"] b2["2～41"] b3["42～60"] space:4
  h3["压缩后的表面"] c1["1"] c2["63"] c3["42～60"] space:4
  style h1 fill:none,stroke:none
  style h2 fill:none,stroke:none
  style h3 fill:none,stroke:none
  style a6 fill:#fde68a
  style c2 fill:#fde68a
```

发送时按表面中的编号，到日志里取内容。摘要的编号是 63，但位置在 42 之前。

**一次压缩的状态：**

```mermaid
stateDiagram-v2
  state "没有进行中的压缩" as Idle
  state "进行中，已加锁" as Running
  state "中途退出，有 start 无 end" as Broken
  [*] --> Idle
  Idle --> Running: 写入 start
  Running --> Idle: 写入 summary、替换消息、end
  Running --> Idle: 失败，写入带错误的 end
  Running --> Broken: 进程退出
  Broken --> Idle: 会话重新载入
```

进行中时再次请求压缩，返回“忙”。锁就是日志中的 start 事件，不依赖内存，进程退出后仍能看出上次没有完成。

### 3.3 流程

```mermaid
flowchart TD
  A[每步请求前计量] --> B{达到触发点?}
  B -->|否| Z[发送请求]
  B -->|是| C[剪短过长的工具结果，重新计量]
  C --> D{仍达到触发点?}
  D -->|否| Z
  D -->|是| E[选范围：最早一条到保留段之前]
  E --> F[写 start，调用大模型]
  F --> G{历史没变，且摘要更短?}
  G -->|否| H[写带错误的 end，记警告]
  H --> Z
  G -->|是| I[写 summary、替换消息、end]
  I --> J{低于触发点?}
  J -->|否，还没到 2 次| E
  J -->|否，已 2 次| W2[保留两次的摘要，记警告] --> Z
  J -->|是| Z
```

服务商报超长时走另一条路：不看触发点，剪短工具结果，保留段降为 0（只留最后一条及与它成对的调用），压缩后重新请求一次。

### 3.4 关键算法

**触发点和保留量。** 设窗口 W、本次请求的输出上限 O、余量 B=65,536：

- 触发点 = ⌊min(W×0.8, W−O−B)⌋
- 保留量 = ⌊(W−O)×0.16⌋

可以按“服务商 + 模型”单独配置。算出的保留量不小于触发点时直接报配置错误，避免压了等于没压。

**剪短工具结果。** 超过 8,192 字符的，保留前 4,096 和后 1,024，中间换成标记。留结尾是因为命令的错误和汇总多在最后（推断）。这一步不调用大模型，够用就不再写摘要。

**选范围。** 从最新往前累加到保留量，再往前移到不拆开“工具调用与结果”的位置。开头的系统消息永远不进入范围。

**怎样判断没有拆开工具调用。** 从头扫描，助手消息含几个工具调用就加几，遇到一个工具结果减一；计数为 0 的位置才可以切。

**计量。** 每条消息的估算 = 字符数 ÷ 4 + 每个内容块 4 + 每条消息 4；工具定义按 JSON 长度算。最近一次请求的实际用量不小于估算值时，用实际用量作基数，再加减之后的变化；否则用估算值。即两者取大，宁可早压缩。

**写入前的两项检查。** 摘要（含说明文字）的 token 数必须小于被代替的内容；历史必须与开始时一致。自动压缩要求整个历史不变，手动压缩只要求被选的那段不变，因为期间可以有新消息进来。

### 3.5 写摘要的请求

**请求组成。** 与正常请求的开头完全相同，只在末尾多一条：

```text
[系统提示]            与会话相同
[工具定义]            与会话相同
[要压缩的消息…]       逐条原样，包括以前的摘要消息、工具调用和结果
[用户消息]            下面的指令
```

要压缩的范围从第一条开始，所以这个请求是上一次请求的前缀，能命中缓存；保留段不放进来。

**指令原文**（MIT 许可）：

```text
You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM that will resume the task.

Include:
- Current progress and key decisions made
- Important context, constraints, or user preferences
- What remains to be done (clear next steps)
- Any critical data, examples, or references needed to continue

Be concise, structured, and focused on helping the next LLM seamlessly continue the work.

- Output only the checkpoint text: do not call any tool.
- If the conversation contains an earlier <compacted-summary> block, preserve facts that are still true and merge newer information into this summary instead of copying it forward.
```

- 没有规定固定小标题，只列必须包含的四类内容，与 pi 不同。
- “不要调用任何工具”必须写，因为工具定义为了命中缓存仍然带着。
- 最后一条就是第二次压缩的做法：旧摘要是范围内的一条普通消息，要求合并仍然成立的事实，而不是照抄。没有单独的更新提示词。

**请求参数：**

| 参数 | 值 |
|---|---|
| 模型 | 单独配置的摘要模型；没有配置时，用**最近一次成功回答的模型**，不用用户刚选的，因为前者已经证明装得下这段历史 |
| 输出上限 `maxTokens` | 默认等于余量，65,536 |
| 用途标记 | `purpose: 'compaction'`，便于单独统计费用 |

换成另一个摘要模型时，缓存不能共用，按未命中计费。

**返回后的处理：**

1. 出错、取消、达到输出上限、没有文字、含图片，都按失败处理。
2. 只取文字，拼成一条用户消息：

```text
This is an automatically generated checkpoint condensing an earlier span of the conversation to free up context. Treat the captured context as established background and build on it without restating it. Continue the task directly from the messages that follow, without acknowledging this checkpoint.

<compacted-summary>
摘要正文
</compacted-summary>
```

   说明文字起三个作用：告诉模型这是背景；不要复述；直接接着后面的消息继续，不要对摘要作回应。
3. 估算这条消息的 token，不小于被代替内容的，按失败处理。
4. 再次检查历史没有变化，然后连续写入 summary、替换消息和 end，中间不等待其他操作。

**写入的事件**（字段为源码中的名称，值为示例，编号列表有省略）：

```json
{"type": "compaction/start",   "data": {"compactionId": "c1", "turn": 7}}
{"type": "compaction/summary", "data": {"compactionId": "c1", "summary": ["…"],
  "shadowedRange": {"start": 2, "end": 41}, "shadowedSeqs": [2, 3, 41], "shadowedTokenCount": 81200,
  "provider": "deepseek", "model": "…", "maxTokens": 65536, "usage": {}}}
{"type": "user/message", "surfaceOp": {"op": "replace", "startSeq": 2, "endSeq": 41},
  "sourceEventSeqs": [120, 121, 2, 3, 41]}
{"type": "compaction/end",     "data": {"compactionId": "c1", "turn": 7}}
```

**下一次请求中的样子：** 系统提示 → 上面的摘要消息 → 保留的原文 → 之后的消息。

**一次压缩的时序**（每步请求前达到触发点）：

```mermaid
sequenceDiagram
  autonumber
  participant AG as Agent
  participant EN as CompactionEngine
  participant TM as tokenMeter
  participant PR as toolResultPruner
  participant RG as region.ts
  participant LOG as 会话日志
  participant LLM as 大模型
  AG->>EN: 将要发送请求
  EN->>TM: 计量
  TM-->>EN: 达到触发点
  EN->>PR: 剪短工具结果
  PR->>LOG: 追加 prune 和剪短后的结果
  EN->>TM: 重新计量
  alt 已低于触发点
    EN-->>AG: 继续发送，不写摘要
  else 仍达到触发点
    EN->>RG: 压缩选定的范围
    RG->>LOG: 追加 start（加锁）
    RG->>LLM: 原对话前缀 + 摘要指令
    LLM-->>RG: 摘要
    RG->>RG: 检查完整、更短、历史没变
    alt 检查通过
      RG->>LOG: 追加 summary、替换消息、end
      RG-->>EN: 压缩结果
      EN->>TM: 再次计量，仍超过则再压一次
      EN-->>AG: 继续发送
    else 失败
      RG->>LOG: 追加带错误的 end（解锁）
      RG-->>EN: 异常
      EN-->>AG: 记警告，用原内容继续发送
    end
  end
```

第 10 步和第 11 步之间可能有几十秒，期间历史可能变化，所以第 12 步要再检查一次。

### 3.6 配置项

| 配置 | 默认 | 作用 |
|---|---|---|
| `auto` | true | 是否自动压缩 |
| `thresholdRatio` | 0.8 | 触发比例 |
| `headroomTokens` | 65,536 | 余量 |
| `retainRatio` 或 `retainTokens` | 0.16 | 保留量，二选一 |
| `summarizationProvider / Model` | 空 | 单独的摘要模型 |
| `maxTokens` | 同余量 | 摘要的输出上限 |
| `compactionRetries` | 1 | 压缩后仍超过触发点时，再压几次 |
| `maxOverflowRetries` | 1 | 服务商报超长后，压缩并重发几次；成功回答后重新计数 |
| `modelPolicies[]` | 空 | 按“服务商 + 模型”覆盖以上各项 |

### 3.7 失败处理

| 情况 | 处理 |
|---|---|
| 触发点引起的压缩失败 | 记警告，照常发送。因为离真正的上限还有余量 |
| 换模型引起的压缩失败 | 拒绝切换，保留原模型，用户的输入退回队列 |
| 超长后压缩失败，但工具结果已剪短 | 重新请求一次 |
| 超长后压缩失败，什么都没变 | 返回原来的超长错误。历史没变，重发也会失败 |
| 摘要为空或被截断 | 失败 |
| 压缩途中进程退出 | 日志中有 start 没有 end，会被识别为未完成；会话重新载入后解除 |

## 4. Codex

同一个入口后面有三种实现，按服务商和配置选择。

### 4.1 组成

```mermaid
flowchart TD
  TURN[turn.rs<br/>三个检查时机] --> RUN[run_auto_compact]
  WIN[context_window.rs<br/>计量与上限] --> TURN
  RUN -->|开启 token_budget| NEW[compact_token_budget.rs<br/>新窗口，不写摘要]
  RUN -->|OpenAI、Azure、Bedrock、Google Cloud| V2[compact_remote_v2.rs<br/>服务端压缩]
  RUN -->|其他服务商| LOC[compact.rs<br/>本地压缩]
  BG[async_compaction.rs<br/>后台提前压缩] -. 只配合服务端压缩 .-> V2
  NEW --> INS[replace_compacted_history<br/>安装新历史]
  V2 --> INS
  LOC --> INS
  INS --> ROLL[会话文件 CompactedItem]
  NOTE[history-notes 扩展<br/>查旧窗口、读写笔记] -.-> NEW
```

### 4.2 数据结构

会话文件中的 `CompactedItem`：

| 字段 | 含义 |
|---|---|
| `message` | 本地方式的摘要；服务端方式为空 |
| `replacement_history` | **压缩后完整的新历史**，恢复会话时直接使用 |
| `window_number`、`window_id`、`previous_window_id` | 每压缩一次，窗口编号加一，并指向上一个窗口 |
| `compaction_response_id` | 写摘要的那次请求 |
| `latest_token_usage_record` | 恢复时不必往前扫描用量 |

与 pi 的区别：pi 只记“从哪里开始保留”，恢复时重新计算；Codex 直接存结果。Codex 恢复快、不受以后算法变化影响，但保留的内容多存了一份。

```mermaid
block-beta
  columns 6
  h1["窗口 1"] a0["环境信息"] a1["U1"] a2["A1、R1、A2"] a3["U2"] a4["A3、R3、A4"]
  h2["窗口 2"] b1["U1 原文"] b2["重新生成的环境信息"] b3["U2 原文"] b4["摘要或密文"]:2
  style h1 fill:none,stroke:none
  style h2 fill:none,stroke:none
  style b2 fill:#e5e7eb
  style b4 fill:#fde68a
```

用户消息保留原文；A1、R1、A2 和 A3、R3、A4 只体现在摘要中。窗口 2 的内容完整存入 `replacement_history`。

### 4.3 三个检查时机

| 时机 | 条件 | 说明 |
|---|---|---|
| 一轮开始前 | 已达到上限，或加上用户新输入会达到 | 换到窗口更小的模型时也在这里压，优先用**原来的模型**写，失败再用新模型 |
| 一轮中间 | 模型还要继续调用工具，且已达到上限 | 压缩后继续同一轮 |
| 一轮结束后 | 达到 `model_post_turn_compact_threshold_percent`；默认 0，即关闭 | 失败只记警告，回答已经给出 |

上限 = min(配置值, 窗口×90%)，另有窗口×95% 的硬上限。

### 4.4 实现一：本地压缩

1. 在完整历史末尾加上“写交接摘要”的提示词发送：当前进展和决定、约束和偏好、剩下的工作、关键数据。
2. 如果这次请求本身超长，删掉最早一条再发，直到成功。
3. 取最后一条助手消息作为摘要，前面加一段说明：这是另一个模型留下的，在它的基础上继续。
4. 组成新历史：
   - 从新到旧挑选用户消息原文，总计不超过 20,000 token；
   - 旧摘要不算用户消息，不保留，但它参加了第 1 步，内容会并入新摘要；
   - 助手消息、工具调用和工具结果全部去掉；
   - 重新生成环境信息和规则，插在最后一条用户消息之前；
   - 新摘要放在最后。

**请求组成：**

| 位置 | 内容 |
|---|---|
| 系统指令 | 与会话相同 |
| 输入 | 完整历史，工具调用和结果都在 |
| 末尾的用户消息 | 压缩提示词，可用配置 `compact_prompt` 整体替换 |
| 工具定义 | **不带** |
| 思考强度、服务档位 | 沿用会话，按压缩用途取值 |

不带工具定义，模型就不会去调用工具；但请求开头与平常不同，工具定义排在前面的服务商会因此少命中缓存（推断）。

**提示词。** 与 3.5 节 DeepSeek Harness 指令的前半部分是同一套内容：说明正在做检查点压缩，为接手任务的另一个模型写交接摘要；必须包含四类内容（进展与关键决定；重要背景、约束和用户偏好；剩余工作和明确的下一步；继续所需的关键数据、例子和引用）；简洁、有结构、以便于接手为目的。Codex 没有“不要调用工具”和“合并旧摘要”这两条。

**摘要前的说明文字。** 要点有四：另一个模型已经开始处理这个问题，并留下了思路摘要；你也能使用它用过的工具的状态；在已有工作上继续，避免重复；下面就是摘要。程序也用这段开头识别“这是旧摘要，不是用户说的话”。

**新历史的组成算法：**

```text
剩余 = 20000
从最新到最旧，逐条取用户消息（跳过旧摘要和系统插入的内容）：
    如果 剩余 == 0：停止
    如果 估算(消息) <= 剩余：整条保留，剩余 -= 估算(消息)
    否则：截断到剩余大小后保留，剩余 = 0
按原来的先后顺序排好
新历史 = 用户消息 + 重新生成的环境信息（插在最后一条用户消息前）+ 摘要消息
```

token 按“UTF-8 字节数 ÷ 4”估算。

### 4.5 实现二：服务端压缩

1. 发送与平常相同的请求（系统指令、工具定义、完整历史都相同，可以命中缓存），末尾加一个 `CompactionTrigger` 项。没有提示词，摘要怎样写由服务端决定。
2. 服务端返回一个 `Compaction` 项，只有 `encrypted_content`，客户端看不到内容。返回的不是恰好一个时，按错误处理。
3. 新历史 = 保留的用户消息（不超过 64,000 token）+ 这个密文项。

**后台提前压缩**（开发中，默认关闭）：

1. 用量达到窗口的 65% 时，记下当时的历史，在后台发压缩请求，对话照常继续。
2. 每次请求后查看是否完成。完成时检查历史版本、模型、账号都没有变，变了就丢弃。
3. 把开头那一段换成压缩结果，期间新增的消息接在后面。
4. 到达上限时后台还没完成，就等它；安装后仍超过上限，再在前台压缩一次。
5. 同一份历史和模型只试一次，避免失败后反复发送。

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户
  participant T as 对话主流程
  participant BG as 后台压缩
  participant S as 服务端
  T->>T: 用量达到窗口的 65%
  T->>BG: 交出历史快照（第 1～40 条，版本 v）
  BG->>S: 快照 + CompactionTrigger
  par 对话照常继续
    U->>T: 新问题
    T->>S: 完整历史 + 新问题
    S-->>T: 回答（历史增加第 41～46 条）
  and 后台等待结果
    S-->>BG: Compaction 密文
  end
  T->>BG: 完成了吗
  BG-->>T: 压缩结果
  T->>T: 检查历史版本、模型、账号
  alt 都没有变
    T->>T: 第 1～40 条换成压缩结果，第 41～46 条接在后面
    opt 仍超过上限
      T->>S: 前台再压缩一次
      S-->>T: Compaction 密文
    end
  else 已经变化
    T->>T: 丢弃结果，用量照常计入
  end
```

后面只增加新消息时，历史版本不变；改动或替换已有内容时版本才变。这是能边聊边压缩的前提。

**后台压缩的状态：**

```mermaid
stateDiagram-v2
  state "没有任务" as None
  state "请求中" as Pending
  state "结果可用" as Ready
  [*] --> None
  None --> Pending: 达到 65%，且这份历史没有试过
  Pending --> Ready: 收到结果
  Pending --> None: 失败，丢弃
  Pending --> Pending: 达到上限，主流程停下等待
  Ready --> None: 检查通过，安装
  Ready --> None: 检查不通过，丢弃
```

### 4.6 实现三：新窗口加查找

开发中，默认关闭。不写摘要：

- 剩余 token 低于阈值时，插入一条提醒，让模型先把要紧的内容写进笔记。
- 到达上限，或模型自己调用 `new_context` 时，直接开新窗口，只放系统内容和客户端指定保留的项。
- 新窗口开头带上当前和上一个窗口的编号，以及最近笔记的内容（不超过约 2 万字节）。
- 模型用 `history` 工具列出、读取、搜索旧窗口，用 `notes` 工具读写笔记。搜索是按原文子串匹配，不是语义搜索。

### 4.7 失败处理

| 情况 | 处理 |
|---|---|
| 网络错误 | 按流式请求的通用策略重试 |
| 本地压缩请求超长 | 逐条删最早的；只剩一条仍超长则报错 |
| 旧模型压缩失败 | 换当前模型再试一次 |
| 轮前、轮中压缩失败 | 这一轮以错误结束；轮前失败会先保存用户输入 |
| 轮后压缩失败 | 只记警告 |
| 摘要为空 | 本地方式：轮后按错误处理，轮前、轮中没有专门检查 |

## 5. Claude Code

不开源，以下是文档写明的行为。

### 5.1 组成

```mermaid
flowchart TD
  A1[接近压缩窗口] --> PRE
  A2[空闲约 1 小时] --> PRE
  A3["/compact 加关注点"] --> PRE
  A4["/rewind 选一段"] --> SUM
  PRE[PreCompact 钩子<br/>可阻止，可补充要求] --> SUM[写摘要<br/>重发原对话，末尾加指令]
  BG[后台提前写摘要] -.-> SUM
  SUM --> REP[摘要替换历史]
  REP --> LOAD[从磁盘重新载入]
  LOAD --> POST[PostCompact 钩子<br/>收到摘要全文]
```

### 5.2 触发

| 方式 | 条件 |
|---|---|
| 自动 | 接近压缩窗口。1M 模型默认窗口为 40 万，约 36.7 万时执行；设为 1M 时约 96.7 万执行。两处都差 3.3 万，推断是固定余量 |
| 空闲 | 空闲约 1 小时且上下文达到 20 万 token，赶在缓存过期前写，费用较低 |
| 手动 | `/compact`，可写关注点 |
| 局部 | `/rewind` 选一条消息，压缩它之前或之后的部分 |

部分套餐会提前在后台写摘要，到窗口上限时少等一会；每次后台摘要都计入用量。

### 5.3 写摘要的请求

Claude Code 自己的提示词没有公开，已公开的是：

- 请求重发会话的系统提示、工具和要压缩的历史，末尾加一条摘要指令；缓存未过期时，前面部分从缓存读取。
- 三处可以补充要求：`/compact` 后面写的关注点、CLAUDE.md 中的“Compact Instructions”一节、`PreCompact` 钩子的标准输出（不超过 10,000 字符）。
- 摘要保留用户的请求和关键代码片段。

同一公司的 Claude API 公开了默认提示词，可作参考（不能当作 Claude Code 的做法）：

| 来源 | 提示词的要求 |
|---|---|
| 服务端压缩，其中一种默认提示词 | 为上面未完成的任务写一份摘要；目的是在看不到原始历史的新上下文中继续推进；写下当前状态、下一步、学到的经验等一切有帮助的内容；放在 `<summary>` 标签中 |
| SDK 压缩（已弃用） | 五节：①任务概述：核心请求、成功标准、用户说明过的限制；②当前状态：已完成的、动过的文件、产出；③重要发现：技术限制、决定及理由、遇到的错误和解决办法、**试过但行不通的做法及原因**；④下一步：具体动作、阻碍、优先顺序；⑤要保留的背景：用户偏好、领域细节、**对用户作过的承诺**。简洁但完整，宁可多写能避免重复劳动的信息 |

加粗的两项是其他几家没有明确要求的。

API 文档还写了两个实现时会遇到的问题：请求带工具定义时，模型偶尔会去调用工具而不写摘要，返回空的压缩结果；输出上限太小时，摘要会被截断而不报错。

### 5.4 压缩后重新放回什么

与另外三家最大的不同：**能从磁盘取得的，不靠摘要转述**。

| 内容 | 处理 |
|---|---|
| 系统提示 | 不变 |
| 项目根目录的 CLAUDE.md、不限路径的规则、自动记忆 | 从磁盘重新载入 |
| 计划文件、git 状态 | 重新读取 |
| 用过的技能 | 每个保留前 5,000 token，合计 25,000，先放最近用的 |
| 最近改过的文件 | 只给路径，最多 5 个，需要时再读 |
| 子目录的 CLAUDE.md、限定路径的规则 | 不放回，再次读到相关文件时载入 |
| 对话中早期的详细要求 | 只靠摘要，文档明确说可能丢失 |

所以文档建议把长期有效的要求写进 CLAUDE.md，不要只在对话里说。

### 5.5 失败处理

压缩后立刻又满，连续几次后停止自动压缩并报错，建议分段读大文件、改用子代理或清空对话。摘要写失败时怎样处理，未公开。

## 6. LangChain 的两个中间件

`create_agent` 可以直接使用，两者互相独立。

| | `SummarizationMiddleware` | `ContextEditingMiddleware`（`ClearToolUsesEdit`） |
|---|---|---|
| 何时运行 | 每次请求模型前（`before_model`） | 包在模型请求外面（`wrap_model_call`） |
| 做什么 | 早期消息换成一条摘要消息 | 旧工具结果换成占位文字 |
| 改动什么 | **改 agent 状态**：删除全部消息，写入摘要和保留的消息。使用检查点时，之后读到的当前状态就是压缩后的 | 只改这次请求的副本，状态不变 |
| 默认触发 | 无，必须设置；可按 token、消息数、窗口比例，条件可以组合 | 100,000 token |
| 默认保留 | 最近 20 条消息 | 最近 3 个工具结果 |
| 失败 | 请求超长时，保留开头 1/4 和结尾 3/4、去掉中间，再试一次；其他错误最多尝试 3 次；仍失败则抛出异常，中断这次运行 | 不调用模型 |

两点要注意：

- 写摘要前，默认只取要压缩内容的**最后 4,000 token**（`trim_tokens_to_summarize`）。更早的内容不会进入摘要，也没有提示。
- 不保存原文，也不记录压缩了哪一段，需要使用者自己保存。

**写摘要的请求。** 只有一条用户消息，内容是下面的模板，`{messages}` 换成 XML 格式的对话文本。没有系统提示，不带工具。最多尝试 3 次。可以用 `summary_prompt` 换模板，用 `summarizer` 换模型或换成自己的函数。

默认模板原文（MIT 许可）：

```text
<role>
Context Extraction Assistant
</role>

<primary_objective>
Your sole objective in this task is to extract the highest quality/most relevant context from the conversation history below.
</primary_objective>

<objective_information>
You're nearing the total number of input tokens you can accept, so you must extract the highest quality/most relevant pieces of information from your conversation history.
This context will then overwrite the conversation history presented below. Because of this, ensure the context you extract is only the most important information to continue working toward your overall goal.
</objective_information>

<instructions>
The conversation history below will be replaced with the context you extract in this step.
You want to ensure that you don't repeat any actions you've already completed, so the context you extract from the conversation history should be focused on the most important information to your overall goal.

You should structure your summary using the following sections. Each section acts as a checklist - you must populate it with relevant information or explicitly state "None" if there is nothing to report for that section:

## SESSION INTENT

What is the user's primary goal or request? What overall task are you trying to accomplish? This should be concise but complete enough to understand the purpose of the entire session.

## SUMMARY

Extract and record all of the most important context from the conversation history. Include important choices, conclusions, or strategies determined during this conversation. Include the reasoning behind key decisions. Document any rejected options and why they were not pursued.

## ARTIFACTS

What artifacts, files, or resources were created, modified, or accessed during this conversation? For file modifications, list specific file paths and briefly describe the changes made to each. This section prevents silent loss of artifact information.

## NEXT STEPS

What specific tasks remain to be completed to achieve the session intent? What should you do next?

</instructions>

The user will message you with the full message history from which you'll extract context to create a replacement. Carefully read through it all and think deeply about what information is most important to your overall goal and should be saved:

With all of this in mind, please carefully read over the entire conversation history, and extract the most important and relevant context to replace it so that you can free up space in the conversation history.
Respond ONLY with the extracted context. Do not include any additional information, or text before or after the extracted context.

<messages>
Messages to summarize:
{messages}
</messages>
```

第二次压缩没有专门处理：旧摘要是一条普通的用户消息，和新消息一起再摘要一次，模板也没有提到旧摘要。

**写入状态的内容：** 删除全部消息 → 一条用户消息（“以下是到目前为止的对话摘要”加摘要）→ 保留的消息。没有说明“不要回应摘要”。

## 7. 同一段对话，四家压缩后各发什么

设一段编程对话达到触发点：

| 编号 | 内容 | 大小 |
|---|---|---|
| U1 | 用户：修复登录报 500，不要改表结构 | 小 |
| A1、R1 | 助手读取 `auth.ts`；文件内容 | 大 |
| A2 | 助手：原因是空会话没有判断 | 小 |
| U2 | 用户：先补测试再改 | 小 |
| A3、R3 | 助手运行测试；输出 | 很大 |
| A4 | 助手：测试已失败，符合预期，接着修改 | 小 |

假设保留预算只够放下 A3 之后的内容：

| 家 | 压缩后发送的内容 | “不要改表结构”在哪里 | R3 |
|---|---|---|---|
| pi | 摘要（U1～A2 的历史摘要，加上 U2 这半轮的短摘要，加文件清单 `auth.ts`）→ A3 → R3 → A4 | 历史摘要的“约束与偏好” | 原文 |
| DeepSeek Harness | 系统提示 → 摘要（U1～U2）→ A3 → R3（剪短后）→ A4。如果剪短 R3 已经低于触发点，则不写摘要，U1～A2 原样保留 | 摘要；或 U1 原文 | 前 4,096 加后 1,024 字符 |
| Codex 本地 | U1 → 环境信息 → U2 → 摘要 | **U1 原文** | 去掉，只剩摘要中的描述 |
| Codex 服务端 | U1 → 环境信息 → U2 → 密文 | **U1 原文** | 看不到是否保留 |
| Codex 新窗口 | 系统内容 → 最近的笔记 | 模型记进笔记才有；否则要去搜旧窗口 | 要去旧窗口读取 |
| Claude Code | 系统提示 → CLAUDE.md → 摘要 → 最近改过的文件路径 | 摘要；写进 CLAUDE.md 的一定在 | 未公开 |

### 各项差异带来的后果

| 设计点 | 做法 | 得到什么 | 付出什么 |
|---|---|---|---|
| 保留什么原文 | 按时间留最近一段（pi、DeepSeek Harness） | 正在做的事细节完整 | 早期的用户要求只剩转述 |
| | 按说话人留用户消息（Codex） | 用户要求不走样 | 刚看过的工具结果没了，可能要重读 |
| 写摘要的请求 | 重发原对话（Claude Code、Codex、DeepSeek Harness） | 命中缓存，便宜；Codex 本地不带工具定义，可能少命中 | 模型可能接着干活或调用工具；请求本身可能超长 |
| | 转成文本（pi、LangChain） | 不会接着干活；可以先剪短工具结果；可以换模型 | 全部按未命中计费 |
| 第二次压缩的输入 | 旧摘要加后来的对话（pi、DeepSeek Harness、Codex 本地） | 输入不随会话变长 | 第一次漏掉的，以后没有机会补上 |
| 保存方式 | 记位置，发送时计算（pi、DeepSeek Harness） | 不重复存；能追溯代替了哪些原文 | 每次要重新计算 |
| | 存完整的新历史（Codex） | 恢复快，与当时一致 | 重复存储 |
| 用户等待 | 当场写（pi、DeepSeek Harness、Codex 默认） | 简单 | 到上限时要等一次模型请求 |
| | 后台提前写（Claude Code 部分套餐、Codex 开发中） | 几乎不等 | 要处理期间新增的消息；历史变了就白写 |
| 触发后失败 | 照常发送（DeepSeek Harness） | 不影响用户 | 必须提前触发，留足余量 |
| | 结束这一轮（Codex 轮前、轮中） | 不会发出超长请求 | 用户看到失败 |

三点容易忽略的共同做法：

1. **不拆开工具调用和结果。** 保留最近一段的 pi、DeepSeek Harness 和 LangChain，切点算法都为此专门处理；Codex 整体去掉工具记录，没有这个问题。
2. **压缩之前的用量不能再用。** 旧用量会让刚压缩完的会话立刻再次触发。
3. **没有一家检查摘要是否漏了内容。** 最多检查是否截断、是否为空、是否更短。

## 8. 做详细设计时逐项要定的内容

下面把四家的做法整理成一份设计清单。“四家做法”可以直接选用，“容易出错”来自源码中专门处理的情况。

### 8.1 模块接口

| 操作 | 输入 | 输出 | 说明 |
|---|---|---|---|
| 计量 | 会话、本次要发的内容 | token 数 | 只读 |
| 是否需要压缩 | token 数、模型窗口、输出预留 | 是或否 | 纯计算，便于测试 |
| 选范围 | 消息列表、保留量 | 起止编号；没有可压的返回空 | 纯计算 |
| 写摘要 | 要压缩的消息、旧摘要 | 摘要和用量；失败时抛出带分类的错误 | 唯一请求大模型的一步 |
| 写入 | 范围、摘要、开始时的历史版本 | 压缩记录 | 检查历史没变，在一次事务中完成 |
| 组成请求 | 会话 | 实际发送的消息 | 只读，读最新一条压缩记录 |

把写摘要与其他步骤分开，其余五步不用大模型就能测试。pi 和 DeepSeek Harness 都是这样分的。

写进模块设计时，建议画四张图：组件图、一次压缩的时序图（含失败分支）、压缩记录的状态图、压缩前后对比图。判断条件多于三个时，再加流程图。

### 8.2 要保存的数据

| 字段 | 用途 | 谁有 |
|---|---|---|
| 压缩编号、会话、时间 | 标识 | pi、Codex、DeepSeek Harness |
| 代替的起止编号 | 查看被压缩的原文；重新压缩 | pi（只记保留起点）、DeepSeek Harness |
| 摘要全文 | 组成请求 | pi、DeepSeek Harness、Codex 本地 |
| 状态：进行中、完成、失败及原因 | 防止同时压缩两次；发现中途退出 | DeepSeek Harness |
| 触发原因：达到触发点、服务商报超长、手动、换模型 | 排查和统计 | Codex 记在统计事件中 |
| 模型、用量、耗时 | 费用统计 | DeepSeek Harness 记模型和用量；pi 只记用量；Codex 记在统计事件中 |
| 压缩前后的 token 数 | 判断效果 | pi 记前，Codex 的统计事件前后都记 |

### 8.3 逐项决定

| 要定的 | 四家做法 | 容易出错 |
|---|---|---|
| token 怎样估算 | 字符 ÷ 4（pi、DeepSeek Harness、LangChain）；字节 ÷ 4（Codex） | **中文会低估。** 1,000 个汉字按字符 ÷ 4 只算 250，按字节 ÷ 4 算 750。DeepSeek Harness 在自己的开发备注里也写明对中文偏低。应以服务商返回的用量为基数，只估算新增的部分，并按所用模型校准系数 |
| 触发点 | 见第 1 节 | 没有扣除输出预留；没有给摘要请求自己留空间 |
| 检查时机 | 每次请求前（pi、DeepSeek Harness）；轮前、轮中、轮后（Codex） | 只在用户提问时检查，一问之内多次调用工具就会超长 |
| 保留什么 | 最近一段；全部用户消息；两者都留 | 拆开工具调用和结果；一轮特别长时没有合法切点 |
| 摘要请求的形式 | 重发原对话；转成文本 | 重发时没写“不要调用工具”；转成文本时没写“不要回答其中的问题” |
| 摘要写什么 | 四类内容；或固定小标题，空的写“无” | 只写进展，漏掉用户条件和放弃过的方案 |
| 第二次压缩 | 更新旧摘要；旧摘要作为一条消息合并 | 没说明哪些可以删，被推翻的旧决定一直留着 |
| 摘要怎样放回 | 用户消息，用标签包住，附说明 | 模型把摘要当成新请求来回答；摘要被当成用户说过的话再次保留 |
| 摘要检查 | 出错、截断、空、含工具调用、不比原文短 | 输出达到上限时服务商不报错，要自己看结束原因 |
| 并发 | 历史版本号；开始记录当锁 | 写摘要期间用户又发了一条，写入时覆盖掉 |
| 失败后 | 不改历史，照常发送；结束这一轮 | 失败后每次请求都再试一次。Codex 同一份历史只试一次后台压缩 |
| 超长后恢复 | 压缩后重发一次 | 历史没有变短就重发，结果一定相同；不限次数会循环 |
| 换模型 | 用原来的模型压缩后再切换 | 新模型窗口更小，装不下要压缩的历史 |

### 8.4 测试要点

1. 刚好等于、刚好超过触发点各一次；压缩后立刻再检查，不会再次触发。
2. 切点落在工具结果上、一轮中间、整段只有一轮。
3. 摘要返回空、被截断、含工具调用、比原文长，历史都不变。
4. 写摘要期间新增一条消息，写入后这条消息还在。
5. 写摘要期间进程退出，重启后可以继续提问，也可以再次压缩。
6. 连续压缩三次，发送内容中只有一条摘要。
7. 服务商报超长，只恢复一次。

## 9. 版本与源码位置

建议按 pi → DeepSeek Harness → Codex 的顺序读。

**pi**：[earendil-works/pi](https://github.com/earendil-works/pi)，`cd9c7cd4`，2026-12-25。目录 `packages/coding-agent/src/core/`。

| 看什么 | 位置 |
|---|---|
| 计量、触发 | `compaction/compaction.ts` 196、227、267 行 |
| 选切点 | 同上 791 行 `findProjectedCutPoint` |
| 摘要提示词、更新提示词 | 同上 509、542 行 |
| 组合摘要 | 同上 954 行 `compact` |
| 对话转文本 | `compaction/utils.ts` 121 行 |
| 检查时机与重试 | `agent-session.ts` 3210～3500 行 |
| 计算发送内容 | `session-manager.ts` 477 行 `buildContextEntries` |

**DeepSeek Harness**：deepseek-ai/deepseek-harness，`9e7a0955`，2026-12-17。目录 `packages/compaction/`。

| 看什么 | 位置 |
|---|---|
| 三个入口与失败处理 | `compaction-basic/src/index.ts` 的 `_registerAutomaticCompaction` |
| 两阶段流程 | 同上 `compactPressure` |
| 触发点公式 | `compaction-basic/src/config.ts` 153 行 |
| 选范围、写入、检查 | `compaction-basic/src/region.ts` 118、174、393、477 行 |
| 复用缓存的请求 | `compaction-basic/src/summarizer.ts` 103 行 |
| 剪短工具结果 | `compaction-tool-result-pruner/src/index.ts` |

**Codex**：[openai/codex](https://github.com/openai/codex)，`f8cc658d`，2026-12-25。目录 `codex-rs/`。

| 看什么 | 位置 |
|---|---|
| 检查时机、三种实现的选择 | `core/src/session/turn.rs` 1817、1979、970～1030、1115～1170 行 |
| 上限 | `protocol/src/openai_models.rs` 627 行；`core/src/session/context_window.rs` |
| 本地压缩 | `core/src/compact.rs` 267、778 行 |
| 服务端压缩 | `core/src/compact_remote_v2.rs` 583 行；`compact_remote_v2_installation.rs` |
| 后台压缩 | `core/src/session/async_compaction.rs` |
| 新窗口、提醒、笔记 | `core/src/compact_token_budget.rs`；`core/src/session/token_budget.rs`；`ext/history-notes/src/` |

**LangChain** 1.7.1：`langchain/agents/middleware/summarization.py`、`context_editing.py`。

**Claude Code** 官方文档，2026-12-25 读取：[压缩后保留什么](https://code.claude.com/docs/en/context-window.md)、[压缩窗口](https://code.claude.com/docs/en/model-config.md)、[压缩与缓存](https://code.claude.com/docs/en/prompt-caching.md)、[空闲与后台压缩](https://code.claude.com/docs/en/settings-reference.md)、[钩子](https://code.claude.com/docs/en/hooks.md)、[技能](https://code.claude.com/docs/en/skills.md)、[反复压缩](https://code.claude.com/docs/en/troubleshooting.md)。

没查清的：Claude Code 的摘要提示词、保留多少原文、怎样计量；Codex 服务端压缩保留了什么；各家默认数值的依据，都没有公开说明。
