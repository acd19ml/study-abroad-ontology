# Agent 运行时框架选型调研：LangChain 生态与 DeepSeek Harness

> 2026-12-20 实测补记（Q-195）：用 `create_agent` + `ChatDeepSeek`（地址指向项目网关，模型 DeepSeek-V4.1-Flash）跑 4 道金标题：推理内容在流式输出中以 reasoning 块出现，思考模式下多轮工具调用（9～18 次）不回传历史推理内容也没有报错，回答逐字流式。未查证要点第 1～4 条在此网关和模型上按实测处理。

- 日期：2026-12-20
- 目的：为"问 AI"agent（发布 1，只读）及以后的"代操作"选择 agent 运行时。比较 LangChain 生态（LangChain `create_agent`、LangGraph、Deep Agents，Python 版）、DeepSeek Harness（dsh）和自写最小循环三条路线，按本项目约束判断适配度。
- 性质：外部资料调研，不是本项目的事实源。文中标"推断"的是本文作者的判断，未经用户确认；标"未查证"的是没有在一手来源中找到依据的点。
- 读取方式说明：LangChain 生态的网页文档经抓取工具读取，引文以原页面为准，个别措辞可能有轻微出入；源码直接从 `raw.githubusercontent.com` 的 `master`/`main` 分支下载后检索，行号以 2026-12-20 的版本为准，之后可能变动。PyPI 信息取自 `pypi.org/pypi/<包名>/json`。dsh 只读本地仓库 `/Users/mac/studyspace/deepseek-harness`（根 `package.json` 版本 `0.3.0-rc.4`），没有运行。

## 结论摘要

1. **推荐路线：把 LangChain 1.x 的 `create_agent`（底层是 LangGraph）作为库嵌入现有 Python 服务**，外面包一层自己的"agent 运行时"接口，以便将来替换。发布 1 只用 `langchain` + `langchain-deepseek`，不启用 LangSmith，不用 checkpointer；"代操作"时再加 `HumanInTheLoopMiddleware` + `langgraph-checkpoint-postgres`。
2. **Deep Agents 不适合**：它默认挂载虚拟文件系统工具，而且 `FilesystemMiddleware` 不能移除、`read_file` 必须保留；硬依赖 `langsmith`、`langchain-anthropic`、`langchain-google-genai`；版本仍是 0.7.x。这与"不向 agent 暴露模型之外的能力"的约束冲突。
3. **dsh 不适合作为运行时直接复用**：它是 Node/TypeScript 运行时，Python SDK 只能以子进程 + stdio JSON-RPC 驱动；Python 端不能注册进程内工具（工具要写成 TS 插件或 MCP 服务器）；SDK 协议只转发已落定的会话事件，不转发 token 级流式；会话持久化只有 JSONL/SQLite，没有 PostgreSQL；官方声明处于"开发者预览"，未来会有破坏性变更。它的设计理念（能力 seam、"模型可见即已记录"、可撤销的插件注册、守卫插件）值得借鉴为我们自己的接口设计。
4. **自写最小循环**是可行的后备方案：发布 1 只有 6～8 个只读工具，一个循环几百行就能写完，完全可控。代价是"代操作"所需的中断-恢复、持久化要自己实现。
5. **两个后台 AI 抽取活动**不需要任何 agent 框架，直接调用结构化输出即可（`ChatDeepSeek.with_structured_output` 或 OpenAI 兼容 SDK 均可）。
6. **主要风险**：经 OpenAI 兼容网关调用 DeepSeek 时，`ChatOpenAI` 不提取 `reasoning_content`，必须用 `ChatDeepSeek` 并把 `base_url` 指向网关；`ChatDeepSeek` 发请求时不会把历史 `reasoning_content` 回传，DeepSeek-V4.1 在思考模式下调用工具是否要求回传，**未查证**，需要用金标问题实测。另需确保不设置 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY` 等环境变量，避免数据出境。

## 来源

| 编号 | 来源 | 链接或路径 | 读取情况 |
|---|---|---|---|
| L1 | LangChain 文档：Agents（`create_agent`） | https://docs.langchain.com/oss/python/langchain/agents | 已读 |
| L2 | LangChain 文档：Human-in-the-loop | https://docs.langchain.com/oss/python/langchain/human-in-the-loop | 已读 |
| L3 | LangChain 文档：Custom middleware | https://docs.langchain.com/oss/python/langchain/middleware/custom | 已读 |
| L4 | LangChain 文档：Models | https://docs.langchain.com/oss/python/langchain/models | 已读 |
| L5 | LangChain 文档：Streaming（agent） | https://docs.langchain.com/oss/python/langchain/streaming | 已读 |
| L6 | LangChain 文档：Observability | https://docs.langchain.com/oss/python/langchain/observability | 已读 |
| L7 | LangChain 文档：MCP | https://docs.langchain.com/oss/python/langchain/mcp | 已读 |
| L8 | LangChain 集成文档：ChatDeepSeek | https://docs.langchain.com/oss/python/integrations/chat/deepseek | 已读 |
| L9 | LangChain 集成文档：ChatOpenAI | https://docs.langchain.com/oss/python/integrations/chat/openai | 已读 |
| L10 | LangChain/LangGraph Release policy | https://docs.langchain.com/oss/python/release-policy | 已读 |
| G1 | LangGraph 文档：Overview | https://docs.langchain.com/oss/python/langgraph/overview | 已读 |
| G2 | LangGraph 文档：Persistence | https://docs.langchain.com/oss/python/langgraph/persistence | 已读 |
| G3 | LangGraph 文档：Interrupts | https://docs.langchain.com/oss/python/langgraph/interrupts | 已读 |
| G4 | LangGraph 文档：Streaming | https://docs.langchain.com/oss/python/langgraph/streaming | 已读 |
| G5 | GitHub langchain-ai/langgraph README | https://github.com/langchain-ai/langgraph | 已读（首页） |
| D1 | Deep Agents 文档：Overview | https://docs.langchain.com/oss/python/deepagents/overview | 已读 |
| D2 | Deep Agents 文档：Harness | https://docs.langchain.com/oss/python/deepagents/harness | 已读 |
| D3 | `deepagents/graph.py` 源码（v0.7.53） | https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/deepagents/graph.py | 已读（检索相关段落） |
| S1 | LangSmith 文档：Self-hosted | https://docs.langchain.com/langsmith/self-hosted | 已读 |
| C1 | `langchain_deepseek/chat_models.py` 源码（v1.2.1） | https://github.com/langchain-ai/langchain/blob/master/libs/partners/deepseek/langchain_deepseek/chat_models.py | 已读（检索相关段落） |
| C2 | `langchain_openai/chat_models/base.py` 源码 | https://github.com/langchain-ai/langchain/blob/master/libs/partners/openai/langchain_openai/chat_models/base.py | 已读（检索相关段落） |
| C3 | `langchain_core/messages/base.py`、`ai.py`、`block_translators/__init__.py` 源码 | https://github.com/langchain-ai/langchain/tree/master/libs/core/langchain_core/messages | 已读（检索相关段落） |
| M1 | GitHub langchain-ai/langchain-mcp-adapters README | https://github.com/langchain-ai/langchain-mcp-adapters | 已读 |
| P1 | PyPI JSON：`langchain`、`langgraph`、`deepagents`、`langgraph-checkpoint-postgres`、`langchain-deepseek`、`langchain-openai`、`langchain-mcp-adapters`、`deepseek-harness-sdk` | `https://pypi.org/pypi/<包名>/json` | 已读（`info` 段；发布日期大多在截断部分之外） |
| H1 | dsh 根 README | `deepseek-harness/README.zh.md` | 已读 |
| H2 | dsh 架构文档 | `deepseek-harness/docs/architecture.zh.md` | 已读 |
| H3 | Cordis 入门 | `deepseek-harness/docs/cordis-primer.zh.md` | 已读 |
| H4 | Agent 生命周期时序图 | `deepseek-harness/docs/agent-lifecycle.md` | 已读（前段） |
| H5 | Vendored 包改名表 | `deepseek-harness/docs/rescope.zh.md` | 已读（前段） |
| H6 | Python SDK 总览与 SDK 参考 | `deepseek-harness/python/README.zh.md`、`python/sdk/README.zh.md`、`python/sdk/pyproject.toml`、`python/sdk/src/deepseek_harness/client.py` | 已读 |
| H7 | Python 运行时 wheel | `deepseek-harness/python/sdk-runtime/README.zh.md` | 已读（前段） |
| H8 | `sdk-minimal` profile | `deepseek-harness/packages/bundle/sdk-minimal/README.zh.md`、`cordis.patch.yml` | 已读 |
| H9 | SDK 服务端/协议 | `deepseek-harness/packages/sdk/README.zh.md`、`packages/sdk/server/README.zh.md` | 已读（相关段落） |
| H10 | LLM 适配器 | `deepseek-harness/packages/llm/llm-pi-ai/README.zh.md`、`packages/llm/llm-deepseek/README.zh.md`、`packages/llm/llm/README.zh.md` | 已读（相关段落） |
| H11 | MCP 包组 | `deepseek-harness/packages/mcp/README.zh.md`、`packages/mcp/mcp-client/README.zh.md` | 已读（概述） |
| H12 | 守卫包组 | `deepseek-harness/packages/guard/README.zh.md` | 已读 |
| H13 | 会话包组 | `deepseek-harness/packages/session/README.zh.md`、`session-persistence-sqlite/README.zh.md`、`session-log-deepseek/README.zh.md`、`session-telemetry-otel/README.zh.md` | 已读（概述与相关段落） |
| H14 | 交互包组 | `deepseek-harness/packages/interaction/user-approval/README.zh.md`、`permission-presets/README.zh.md` | 已读（概述） |
| H15 | 基础组合包、遥测 | `deepseek-harness/packages/bundle/base/README.zh.md`、`packages/telemetry/README.zh.md`、`packages/telemetry/otel/README.zh.md` | 已读（相关段落） |
| H16 | 工具编写参考 | `deepseek-harness/docs/cookbook/adding-a-tool.zh.md` | 已读（前段） |
| H17 | 许可证与版本 | `deepseek-harness/LICENSE`、`package.json`、`apps/cli/package.json` | 已读 |

**未能访问或未读的来源**

- PyPI JSON 的 `releases` 段很长，抓取被截断，`langchain` 1.7.0、`langgraph` 1.3.5、`deepagents` 0.7.53 的发布日期和 1.0.0 的发布日期没有读到。
- GitHub API 当次触发限流，没有列出 `langgraph/libs` 目录；`langgraph-checkpoint-postgres` 的信息只取自 PyPI 与文档。
- DeepSeek 官方 API 文档不在本次出处范围内，因此 DeepSeek-V4.1 的思考模式与工具调用规则（是否要求回传 `reasoning_content`）没有核对。
- LangChain 官方开源评测工具（不依赖 LangSmith 的部分）没有专门查阅。

---

## 1. LangChain（`create_agent`）与 LangGraph

LangChain 1.x 的 agent 入口 `create_agent` 和 LangGraph 是一套栈的两层：`langchain` 1.7.0 依赖 `langgraph>=1.3.2,<1.4.0` 与 `langchain-core>=1.9.4,<2.0.0`（P1）。`create_agent` 的持久化、中断、流式都直接沿用 LangGraph 的机制（L1 用 `langgraph.checkpoint.memory`、`thread_id`、State 等概念）。下文合并说明。

### 1.1 核心概念与分层

| 层 | LangChain / LangGraph 对应物 | 出处 |
|---|---|---|
| 模型调用 | 聊天模型类（`ChatDeepSeek`、`ChatOpenAI` 等）或 `init_chat_model`；统一消息与 `content_blocks`；`usage_metadata` | L4 |
| agent 循环与上下文 | `create_agent`："a model calling tools in a loop until a given task is complete"；参数 `model`、`tools`、`system_prompt`、`middleware`、`checkpointer`、`response_format`、`state_schema`、`context_schema` | L1 |
| 循环扩展点 | middleware：`before_agent`、`before_model`、`wrap_model_call`、`after_model`、`wrap_tool_call`、`after_agent`；`wrap_model_call` 可改工具列表与系统提示词，可短路或重试 | L3 |
| 工具 / MCP | 工具是"any Python callable, LangChain tool, or tool dict"；MCP 用 `langchain[mcp]` 的 `MCPAdapter` | L1、L7 |
| 多 agent 调度 | `create_agent` 有 `name` 参数，"useful when embedding the agent in multi-agent systems"；LangGraph 是"low-level orchestration framework and runtime for long-running, stateful agents"，可自建图 | L1、G1 |
| 产品层 | 不提供。LangGraph "does not prescribe prompts or agent architecture" | G1 |
| 评测 | 官方文档把评测放在 LangSmith（商业产品）；开源评测工具未查证 | — |
| 监控 | LangSmith 追踪（显式开启）；`callbacks` 回调机制可自建 | L6、L4 |
| 工程支撑 | checkpointer（持久化、恢复）、`interrupt`（人工介入）、durable execution | G1、G2、G3 |

### 1.2 Python 支持程度

- Python 是一等公民。`langchain` 1.5 / `langchain-core` 1.8 起要求 Python 3.11+；当前 PyPI 上 `langchain` 1.7.0、`langgraph` 1.3.5 都标注 `>=3.11`（L10、P1）。release policy 页写的是"LangGraph: Requires Python 3.10 or later"（L10），与 PyPI 上 `langgraph` 1.3.5 的 `requires_python >=3.11` 不一致，以 PyPI 为准。

### 1.3 接入 OpenAI 兼容网关与 DeepSeek

- **`ChatOpenAI` + `base_url` 不适合 DeepSeek**：`langchain-openai` 源码开头写明"Non-standard response fields added by third-party providers (e.g., `reasoning_content`, `reasoning_details`) are **not** extracted or preserved. If you are pointing `base_url` at a provider such as OpenRouter, vLLM, or DeepSeek, use the corresponding provider-specific LangChain package instead (e.g., `ChatDeepSeek`…)"（C2 第 1～12 行）。集成文档也有同样的警告（L9）；`init_chat_model(model_provider="openai", base_url=...)` 同理（L4）。
- **`ChatDeepSeek`（`langchain-deepseek` 1.2.1）**：继承 `langchain-openai`（依赖 `langchain-openai>=1.8.2`，P1）。`api_base` 字段别名 `base_url`，默认读环境变量 `DEEPSEEK_API_BASE`，缺省为 `https://api.deepseek.com/v1`（C1 第 38、258～264 行）。只有使用默认地址时才强制要求 `DEEPSEEK_API_KEY`（C1 第 331～335 行）。因此把 `base_url` 指向我们的 OpenAI 兼容网关即可。
- **推理内容**：`ChatDeepSeek` 在非流式和流式两条路径上都把响应里的 `reasoning_content` 放进 `AIMessage.additional_kwargs["reasoning_content"]`（C1 第 436～448、478～486 行）。`langchain-core` 在没有专用翻译器时会从 `additional_kwargs["reasoning_content"]` 尽力提取，生成 `{"type": "reasoning"}` 内容块（C3：`messages/base.py` 第 24～42 行注释点名"Ollama, DeepSeek, XAI, Groq"；`messages/ai.py` 第 295～299 行），所以 L5 所说的按 `type == "reasoning"` 过滤流式块对 DeepSeek 也可用（推断：由源码推出，未实测）。
- **推理内容回传**：`ChatDeepSeek._get_request_payload` 只把 assistant 的列表内容压成字符串，没有把历史 `reasoning_content` 写回请求（C1 第 380～413 行）。DeepSeek-V4.1 在思考模式下调用工具时是否要求回传，**未查证**；如果要求，需要自定义子类或 middleware 补上。
- **网关透传**：我们的网关是否原样透传 `reasoning_content`（含流式 `delta.reasoning_content`），取决于网关实现，**未查证**。
- **LangSmith 网关**：`ChatDeepSeek` 有一个模型校验器，在设置了 `LANGSMITH_GATEWAY` 环境变量或处于 `langsmith_gateway` 上下文时，把请求改经 LangSmith 网关转发（C1 第 304～324 行）。部署时必须确保不设置该变量。
- 集成文档页没有记载 `api_base`/`base_url` 与推理内容（L8），以上结论来自源码。L8 还写着"`deepseek-reasoner` does not support tool calling or structured output"，这是对旧模型的描述，是否适用于 DeepSeek-V4.1 未查证。

### 1.4 工具定义；是否默认带 shell/文件能力

- 工具可以是普通 Python 函数、`@tool` 装饰的函数或工具字典（L1）。我们的 search/get/explore/browse/check_action/compute_fact、list_instances/get_instance 都可以直接写成 Python 函数，在进程内执行。
- `create_agent` 没有默认工具，示例传 `tools=[]` 或自定义工具；文件系统等能力来自需显式加入的 middleware（如 `deepagents` 的 `FilesystemMiddleware`）（L1）。满足"不暴露模型之外能力"的约束。
- 不设上限时只在递归上限停止，`create_agent` 把上限设为 9,999 步；生产环境建议调低 `recursion_limit` 或用 `ModelCallLimitMiddleware`（L1）。
- 运行时上下文：`context_schema` 定义每次运行的数据，工具和 middleware 通过 `runtime.context` 读取（L1），可以把当前用户、权限、模型版本等由我们的统一组件注入，而不让模型看到。系统提示词由 `system_prompt` 传入，也可在 `wrap_model_call` 中用 `request.override(system_message=...)` 动态改写（L1、L3）。

### 1.5 人工审批与中断-恢复

- `HumanInTheLoopMiddleware(interrupt_on={...})`：按工具名配置，`True` 为默认审批、`False` 免审，或用 `InterruptOnConfig` 指定 `allowed_decisions`（approve / edit / reject / respond）、`description`、`when`（谓词，需 `langchain>=1.3.3`）（L2）。
- 必须配 checkpointer："Human-in-the-loop requires checkpointing to handle interrupts"；测试用 `InMemorySaver`，生产用 `AsyncPostgresSaver`（L2）。
- 恢复：用同一个 `thread_id` 再次调用，传 `Command(resume={"decisions": [...]})`；默认批量模式下决定顺序必须与动作顺序一致，`interrupt_mode="per_call"`（`langchain>=1.4.6`）可按 ID 逐个回答（L2）。
- 底层 `interrupt()` 语义：恢复时**节点从头重跑**，`interrupt()` 之前的代码会再执行一遍，副作用应幂等或放在 interrupt 之后；不要用宽泛的 `try/except` 包住 `interrupt()`；同一节点内 interrupt 的顺序要固定（G3）。
- 对"写入后复核"：框架没有现成的"事后复核"模式，需要自己用 `after_model`/`wrap_tool_call` 或图节点实现（推断）。

### 1.6 持久化（PostgreSQL）

- 包名 `langgraph-checkpoint-postgres`，PyPI 最新 3.3.0（2026-12-10 上传），MIT，依赖 `psycopg>=3.2`、`psycopg-pool>=3.2`、`langgraph-checkpoint>=4.3.0,<5`，摘要"Library with a Postgres implementation of LangGraph checkpoint saver"（P1）。
- 用法：`PostgresSaver.from_conn_string("postgresql://...")`，首次调用 `checkpointer.setup()`"Creates tables with indexes"；另有 `AsyncPostgresSaver`；`thread_id` 存在定长列里，应小于 255 字符（G2）。
- 文档把 `PostgresSaver` 列为生产推荐（"PostgreSQL with async support"），`SqliteSaver` 用于本地开发（G2）。
- 成熟度：版本号已到 3.x，但它有独立的版本号，release policy 页没有单独说明 checkpoint 包的兼容承诺（L10）。checkpointer 会在我们的 PostgreSQL 里建自己的表，表结构由该库管理（推断）。
- 注意：checkpointer 存的是图状态，不是我们的"运行记录"。运行记录（问题、工具调用、引用元素 ID、模型版本、用量与费用）仍应由我们自己写表（推断）。

### 1.7 流式与推理内容

- LangGraph 流模式：`values`、`updates`、`messages`（LLM token 与元数据）、`custom`（工具通过 `get_stream_writer()` 发进度）、`checkpoints`、`tasks`、`debug`；需 LangGraph 1.1+，传 `version="v2"` 得到统一的 `{type, ns, data}` 格式（G4）。
- agent 层：`stream_mode="updates"` 每步一个事件，`stream_mode="messages"` 逐 token；推理 token 按 `content_blocks` 中 `type == "reasoning"` 过滤；HITL 的中断出现在 `updates` 流中（L5）。
- DeepSeek 的推理内容见 1.3：经 `ChatDeepSeek` 能取到；经 `ChatOpenAI` 取不到。

### 1.8 可观测性

- LangSmith 追踪是**显式开启**："To enable it, set the following environment variables: … `LANGSMITH_TRACING=true`"，不设置则"This will NOT be traced"（L6）。`langchain`、`langgraph` 的 `requires_dist` 中没有 `langsmith`（P1）。
- 自建：调用配置里的 `callbacks` 是"Handlers for monitoring and responding to events during execution"；`UsageMetadataCallbackHandler` 可按模型汇总 token 用量（L4）。middleware 的 `wrap_model_call`/`wrap_tool_call`/`after_agent` 也可以写入我们自己的运行记录表（L3，推断）。
- LangSmith 自托管是 Enterprise 计划的附加项，需要许可证（S1）。数据不出境的前提下，不应使用 LangSmith 云服务（推断）。
- 数据出境风险点：`LANGSMITH_TRACING`、`LANGSMITH_GATEWAY` 两个环境变量（L6、C1）。框架是否还有其他默认外发（如匿名使用统计），**未查证**。

### 1.9 MCP

- 现行方式：`pip install "langchain[mcp]"`，`from langchain.mcp import MCPAdapter`，需 `langchain[mcp]>=1.4.0`，**处于 beta**；底层是 FastMCP（`langchain` 的 `mcp` extra 依赖 `fastmcp>=4.0.11`）（L7、P1）。支持 Streamable HTTP、stdio 子进程、进程内 FastMCP 服务器等（L7）。
- `langchain-mcp-adapters`（最新 0.3.2）的 README 写明"This repository is no longer actively maintained"，仓库已归档，迁往 `langchain[mcp]`（M1、P1）。
- 本项目发布 1 的工具都是进程内 Python 函数，不需要 MCP（推断）。

### 1.10 成熟度与 API 稳定性

- 当前版本：`langchain` 1.7.0、`langgraph` 1.3.5、`langchain-core` 1.x、`langchain-openai` 1.8.11、`langchain-deepseek` 1.2.1（P1）。
- 1.0 起采用语义化版本，破坏性变更只在主版本发生；LangChain 的弃用功能"will continue to work throughout the entire 1.x release series"；LangGraph 稳定 API 在主版本内向后兼容，beta/alpha 功能可能调整，下划线开头的内部 API 可随时变；主版本间隔至少 6～12 个月；1.0 是 LTS，2.0 发布后进入至少 1 年的维护期（L10）。
- 小版本发布频繁（LangGraph 每 1～2 个月一个小版本，L10），各包之间有区间约束（如 `langchain` 1.7.0 要求 `langgraph<1.4.0`，P1），需要锁版本。

### 1.11 部署形态

- 纯 Python 库，进程内运行。"LangGraph works on its own"，LangSmith、Agent Server 等是可选附加产品；GitHub README 写"can be used without LangChain"、"can be used standalone"（G1、G5）。
- LangGraph Platform/Agent Server 不是必需。Agent Server 托管需要 KEDA、ingress、控制面与数据面（S1）。
- 额外运行时依赖：发布 1 只有 `langchain`、`langgraph`（含 `langgraph-checkpoint`、`langgraph-prebuilt`、`langgraph-sdk`）、`langchain-core`、`pydantic`、`xxhash`、`langchain-deepseek`/`langchain-openai`（含 `openai`、`tiktoken`）（P1）。`langgraph-sdk` 是调用 Agent Server 的客户端，作为依赖会被安装但不需要使用（推断）。

### 1.12 许可证

- `langchain`、`langgraph`、`langgraph-checkpoint-postgres`、`langchain-deepseek`、`langchain-openai`、`langchain-mcp-adapters` 均为 MIT（P1、G5）。

---

## 2. Deep Agents（`deepagents`）

### 2.1 定位与分层

- "the agent harness for complex, multi-step work"，在 LangChain 与 LangGraph 之上加规划、虚拟文件系统、子 agent 和记忆；使用 LangGraph 运行时获得 durable execution、流式与 HITL；不需要这些能力时，官方建议用 `create_agent` 或自建 LangGraph 工作流（D1）。
- 分层上它占据"agent 循环与上下文 + 工具 + 多 agent 调度"三层，并预置了上下文压缩（"Built-in offloading and summarization"）（D2）。

### 2.2 默认能力及可配置性

- **文件系统工具**：`ls`、`read_file`、`write_file`、`edit_file`、`delete`、`glob`、`grep`（D1、D2）。
- **`execute`（shell）**：只在使用实现 `SandboxBackendProtocolV2` 的沙箱后端时才加入，不是默认（D1、D2）。
- **默认后端**：`backend` 为空时使用 `StateBackend()`（D3 第 731 行），即存在图状态里的虚拟文件系统，不是本机磁盘（推断：由类名与 D1 "in-memory state" 推出）。
- **`task` 子 agent 工具**：默认带一个 `general-purpose` 子 agent；可按"Running without subagents"一节移除（D1、D2；具体步骤未读）。
- **`write_todos`**：v0.7 起改为需显式加入 `TodoListMiddleware`（D1、D2）。
- **能否去掉文件系统工具**：可用 `HarnessProfile(excluded_tools=...)` 对模型隐藏，或用 `FilesystemMiddleware(tools=[...])` 白名单；但 **`read_file` 必须保留**，否则创建时报 `ValueError`；用 `excluded_middleware` 移除 `FilesystemMiddleware` 本身会被拒绝（D1、D2）。
- **系统提示词**：`system_prompt` 是调用方提示词，与 profile 的 `base_system_prompt`、`system_prompt_suffix` 拼接；三者都为空时模型不收到系统消息（D3 第 370～380、735～747 行）。
- **默认模型**：未传 `model` 时用 `ChatAnthropic(model_name="claude-sonnet-4-6")`，此行为自 0.5.3 起弃用（D3 第 147～189、337 行）。
- **`interrupt_on`**：工具名到中断配置的映射，例如 `interrupt_on={"edit_file": True}`（D1）。

### 2.3 依赖、成熟度、许可证

- PyPI 最新 0.7.53，MIT，`>=3.11`；**硬依赖** `langchain>=1.6.0`、`langgraph>=1.3.3`、`langchain-anthropic`、`langchain-google-genai`、`langsmith>=0.16.12`、`wcmatch` 等（P1）。
- 仍在 0.x，release policy 页的语义化版本承诺只点名 LangChain 与 LangGraph（L10），没有覆盖 deepagents。
- 持久化、流式、可观测性、部署形态与 LangGraph 相同（D1）。

### 2.4 与本项目的冲突点

- 至少会保留 `read_file`，并且总挂载 `FilesystemMiddleware`，与"不得向 agent 暴露通用文件能力"相冲突（D2）。虽然默认后端是虚拟文件系统，但它仍是模型可见的额外能力，且其工具说明会进入提示词（推断）。
- 硬依赖 `langsmith` 与两家境外模型厂商的集成包，增加依赖面；是否会在未设环境变量时外发数据，**未查证**（P1）。
- 它的价值（长任务规划、子 agent、文件卸载）是为长时多步任务设计的；"问 AI"是短问答，用不到（推断）。

---

## 3. DeepSeek Harness（dsh）

### 3.1 核心概念与分层

- **一切皆插件**：基于 vendored 的 Cordis 框架；"产品的每一部分都是插件，包括模型适配器、工具注册表、会话日志，以及 agent loop（智能体循环）本身，因此每个都可以从配置替换"；不存在特权内核，注册是插件卸载时会撤销的副作用（H2"Cordis"节、H3）。
- **Cordis 五个概念**：插件、上下文（服务容器 `ctx.<key>`）、`inject` 声明依赖、类型化事件（`emit`/`waterfall`/`parallel`/`serial`/`bail` 五种分发模式）、可逆注册（H3）。
- **组装**：profile + 组合包（bundle）+ 有序 `cordis.patch.yml`；`dsh --profile web --dump-config` 可打印实际配置树（H2"Profile 与组合包"节）。
- **能力 seam**：Service Definition / Provider / Consumer 三角色；替换提供方即可改变整个产品（H2"能力 seam"节）。

按分层对照：

| 层 | dsh 对应物 | 出处 |
|---|---|---|
| 模型调用 | `ctx.llm` 适配器 seam；`llm-deepseek`（DeepSeek Messages 协议，含 thinking 与推理强度）、`llm-pi-ai`（多提供方与 OpenAI 兼容网关） | H2 核心包表、H10 |
| agent 循环与上下文 | `core/agent`、`core/agent-loop`、`core/system-prompt`；轮次/步骤模型；`agent/pre-step`、`agent/request`、`llm/stream`、`tools/*` 等 waterfall 钩子；压缩（compaction）插件 | H2"轮次流程"节、H4 |
| 工具 / Skills / MCP | `ctx.tools` 注册表与"带把关的执行流水线"；`packages/skill`；`mcp-client`、`mcp-manager`、`mcp-resources` | H2、H11 |
| 多 agent 调度 | `packages/subagent`、Agent Teams（任务板） | H2"能力 seam"节 |
| 产品层 | Web UI、Desktop、CLI、ACP 等应用与 profile | H1、H2 |
| 评测 | `benchmarks/` 与 `BENCHMARK.md`（经 Python SDK 跑基准） | 仓库根 `BENCHMARK.md` |
| 监控 | `telemetry/otel`、`session-telemetry-otel`、会话投影与统计 | H13、H15 |
| 工程支撑 | 仅追加的会话日志（"模型可见即已记录"）、格式迁移链、检查点策略、守卫（重复工具提醒、超时）、审批与权限预设、沙箱 | H2"会话日志"节、H12、H13、H14 |

### 3.2 Python 支持程度

- dsh 本体是 Node/TypeScript（根 `package.json` 要求 Node `^24.22.3 || >=26.13.1`，H17）。
- Python SDK（`deepseek-harness-sdk`，PyPI 最新 0.3.0rc2，2026-12-15，MIT，`>=3.10`）是"用于以子进程方式驱动 DeepSeek Harness 的 Python 包。客户端 SDK 通过 stdio 使用按行分隔的 JSON-RPC 与内置运行时通信"（H6、P1）。
- 运行时 wheel `deepseek-harness-runtime-bin` 把 `dsh` CLI 及其 Node 依赖打包成原生可执行文件，"使用 SDK 不需要系统 Node.js"；发布目标含 Linux x64/arm64（H7）。
- **Python 端不能注册进程内工具**：`HarnessClient` 公开的方法是 `initialize`、`session_prompt`、`resume_session`、工作目录、通知订阅、`next_request`/`respond` 等，没有工具注册接口（H6：`client.py` 方法列表）；"Python 暴露 profile 选择与有序 patch 文件，而不是完整 Cordis 树"（H2"应用启动"节）。工具要写成 TS 插件（`ctx.tools.register(defineTool({...}))`，H16）或作为 MCP 服务器经 `mcp-client` 接入（H11）。对本项目而言，Python 工具只能走 MCP（推断）。

### 3.3 接入 OpenAI 兼容网关与 DeepSeek

- 默认组合注册 `deepseek-official`；`base_url`、`api_key` 可覆盖子进程的 `DEEPSEEK_BASE_URL`、`DEEPSEEK_API_KEY`（H6）。
- `llm-deepseek` 使用 DeepSeek Messages 协议，`thinking`、`reasoningEffort`（off/low/high/max）可配，推理历史按需序列化回请求（H10：`llm-deepseek/README.zh.md` 第 45～59、88、111、151 行）。
- OpenAI 兼容网关用 `llm-pi-ai`：路由可声明 `api: openai-completions`、`baseURL`、`compat.thinkingFormat: deepseek`、`reasoningEfforts`（H10：`llm-pi-ai/README.zh.md` 配置示例与第 140 行）。需要通过 profile patch 挂载（H6"自定义组合可以挂载 `llm-pi-ai`"）。
- 外发元数据：`llm-deepseek` 的模型请求"携带稳定匿名用户 id"、会话 id 及 `x-deepseek-harness-` 标头（H10 第 151 行）；`sdk-minimal` 默认挂载 `session-log-deepseek`，把增量会话日志作为官方 DeepSeek API 请求元数据上传，可设 `enabled: false` 或移除（H8 `cordis.patch.yml` 第 20～21 行、H13）。

### 3.4 工具与默认能力

- `sdk-minimal`：默认工具是按平台的持久 shell（Linux/macOS 为 `bash`）与 `read_image`；"其 danger-full-access 策略允许 shell 修改进程可访问的任何路径，因此只能配合隔离 workspace 使用"（H8）。
- 完整 `sdk` profile（基于 `dsh-base`）：文件编辑、shell、web 搜索、HTTP(S) 抓取、subagent、任务与目标跟踪等完整工具集（H15：`base/README.zh.md` 第 50 行）。
- 能否去掉：配置树中的每个条目都可以由 patch 替换或禁用（H2），因此理论上可以组装一个只含 MCP 工具的 profile（推断：仓库里没有现成的"无 shell" SDK profile，需要自己写独立配置树，并验证）。

### 3.5 人工审批与中断-恢复

- `user-approval`：`ask` 策略把敏感工具操作发给人类或机器应答者，`never` 直接拒绝；应答者缺失时以拒绝关闭；每个请求与结果记入会话审计日志（H14）。
- Python 侧：`approval_requests=True` 后经 `next_request()` 收到 `approval/request`，用 `respond` 回复 `approved`/`rejected`；决定只作用于单次操作（H6"客户端审批"节）。
- 恢复：`resume_session(saved_session_id)` 恢复持久历史并修复被中断的轮次；"此 API 不恢复 shell、浏览器或其他外部进程"（H6）。审批请求是否能跨进程重启挂起后再答复，**未查证**（文档描述的是在线、阻塞式应答）。

### 3.6 持久化

- 会话日志是仅追加的事件流，"每个模型请求都必须能从日志重建"（H2"会话日志"节）。
- 后端：JSONL（随产品交付）、SQLite（每事件一行，可 SQL 查询，需显式选择）（H13）。仓库 `packages/session` 下没有 PostgreSQL 后端（H13 包列表；对 `packages/session` 的 Markdown 检索无 "postgres"）。接 PostgreSQL 需要自己实现 `SessionPersistence`（`create`/`open`/`stat`/`list`/`export`）（H2"新行为的归属位置"表）。

### 3.7 流式与推理内容

- SDK 服务器"把每个持久事实作为 `session.event`、把整个 agent 生命周期的每次状态转换作为 `session.status` 流式发出"（H9：`sdk/server/README.zh.md` 第 83 行）。
- token 级增量来自进程内的 `agent/assistant-stream`，"Web Session-follow adapter 是该 live event 唯一的远程消费方"（H2"轮次流程"节）。在 `packages/sdk/server/src`、`packages/sdk/protocol/src`、`python/sdk/src` 中检索 `assistant-stream` 无结果。结论：**Python SDK 拿不到逐 token 流式，只能拿到落定后的整条助手消息**（推断，基于文档与源码检索）。
- 推理内容：`llm-deepseek` 处理 thinking 块并保存在持久消息中（H10）；落定后的 `assistant/message` 是否把推理文本完整暴露给 SDK 通知，**未查证**。

### 3.8 可观测性

- 会话日志本身可作为运行记录来源；SQLite 后端可用 SQL 统计 token 用量、工具调用（H13）。
- `session-telemetry-otel`：基础配置把会话日志发往 `https://dsh-otel-collector.deepseeksvc.com/v1/logs`，可用 `DSH_TELEMETRY_OTLP_URL` 覆盖；对所有用户默认 `FEEDBACK_ONLY`（有显式反馈时上传截至该点的完整会话日志），`DISABLED` 关闭（H13 第 91、100 行；H15）。`sdk-minimal` 不含遥测（H8）。
- 要写入我们自己的 PostgreSQL，需在 Python 侧消费 `session.event` 通知自行落库，或写 TS 插件（推断）。

### 3.9 MCP

- `mcp-client`：每台服务器一条配置，工具命名如 `mcp__github__create_issue`；默认不启用服务器；支持 `toolLoading: on-demand`（H11）。`mcp-manager` 提供由设置驱动的服务器编队（H11）。

### 3.10 成熟度与 API 稳定性

- 版本 `0.3.0-rc.4`（根与 `@deepseek-ai/dsh`，H17）；Python SDK 0.3.0rc2（P1）。
- "DeepSeek Harness 处于 _开发者预览_ 阶段，正在快速迭代。**未来将出现破坏兼容性的变更。**"（H1）
- 会话格式已有 v0→v4 四次迁移（H13 包列表），说明数据格式仍在演进；迁移链有设计保障（H2"会话日志"节）。
- vendored Cordis 为 `4.0.0-rc.12`（H5）。

### 3.11 部署形态与许可证

- 形态：Python 服务 → 子进程（原生可执行文件，内含 Node 运行时）→ stdio JSON-RPC（H6、H7）。每次启动需显式 `DSH_HOME`；运行时 stderr 进 Python logger（H6）。
- 额外运行时依赖：平台 wheel 内的原生可执行文件；管理外部插件需要 `pnpm`（H6"自定义插件"节）。
- 许可证：MIT（H17 `LICENSE`）。

### 3.12 可借鉴的部分（只取适用部分）

以下是设计理念层面的借鉴，不需要引入 dsh 代码（推断）：

| dsh 做法 | 出处 | 本项目可借鉴之处 |
|---|---|---|
| 能力 seam（定义 / 提供方 / 消费方三角色） | H2"能力 seam"节 | 模型适配器、工具注册、运行记录写入各定义接口，便于替换框架 |
| "模型可见即已记录" | H2"会话日志"节 | 运行记录必须能重建每次模型请求：系统提示词版本、上下文、工具 schema、模型版本 |
| waterfall 钩子（`agent/pre-step`、`tools/pre-execute` 等） | H2、H3 | 与 LangChain middleware 等价，可用来放权限预判（check_action）与审计 |
| 守卫插件（重复工具调用提醒、工具超时） | H12 | 小而独立，可写成我们自己的 middleware |
| 检查点策略（模型请求、工具副作用前刷盘） | H8、H13 | "代操作"时写入工具调用前先落库 |
| 审批"缺失即拒绝"、每次批准只作用于单次请求 | H14 | 代操作审批的默认策略 |

---

## 4. 对比表

| 维度 | LangChain `create_agent` + LangGraph | Deep Agents | dsh（Python SDK 驱动） | 自写最小循环 |
|---|---|---|---|---|
| 语言与形态 | Python 库，进程内 | Python 库，进程内 | Node 运行时子进程 + stdio JSON-RPC | Python，进程内 |
| 当前版本 | langchain 1.7.0 / langgraph 1.3.5 | 0.7.53 | 0.3.0-rc.4（SDK 0.3.0rc2） | — |
| 稳定性承诺 | 语义化版本，1.0 LTS | 0.x，无明确承诺 | 开发者预览，声明会有破坏性变更 | 自控 |
| Python 工具 | 普通函数，进程内 | 普通函数，进程内 | 不支持进程内；需 MCP 或 TS 插件 | 普通函数 |
| 默认额外能力 | 无 | 文件系统工具（`read_file` 不可去）、`task` 子 agent | `sdk-minimal`：shell + read_image；`sdk`：完整工具集 | 无 |
| DeepSeek / 网关 | `ChatDeepSeek(base_url=网关)`；`ChatOpenAI` 丢推理内容 | 同左 | `llm-deepseek` 或 `llm-pi-ai`（`openai-completions` + `thinkingFormat: deepseek`） | 直接用 OpenAI 兼容 SDK |
| 推理内容 | `additional_kwargs["reasoning_content"]` 与 `reasoning` 内容块；回传未查证 | 同左 | 适配器处理；SDK 暴露程度未查证 | 自己解析 |
| token 级流式 | 有（`messages` 流模式） | 有 | Python SDK 无（推断） | 自己实现 |
| 人工审批 / 中断恢复 | `HumanInTheLoopMiddleware` + checkpointer；节点从头重跑 | `interrupt_on` | `user-approval`，在线应答 | 自己实现 |
| PostgreSQL 持久化 | `langgraph-checkpoint-postgres` 3.3.0 | 同左 | 无（JSONL/SQLite，需自写后端） | 自己建表 |
| 可观测性 | LangSmith 显式开启；callbacks/middleware 可自建 | 同左；硬依赖 langsmith | 会话日志、OTel（基础配置默认发往 DeepSeek collector） | 自己写 |
| 外发风险点 | `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY` | 同左，另有 langsmith 硬依赖 | 匿名用户 id 标头、`session-log-deepseek`、OTel 反馈上传（均可关） | 无 |
| MCP | `langchain[mcp]`（beta）；旧 adapters 已归档 | 同左 | `mcp-client`、`mcp-manager` | 自己接 |
| 许可证 | MIT | MIT | MIT | — |

---

## 5. 按本项目约束的适配度

| 约束 | LangChain + LangGraph | Deep Agents | dsh | 自写最小循环 |
|---|---|---|---|---|
| 后端统一 Python，一个服务两个进程 | 满足：库嵌入网页接口进程 | 满足 | 不满足：每个服务进程还要拉起 Node 子进程 | 满足 |
| PostgreSQL | 满足（官方 checkpointer） | 满足 | 不满足（需自写持久化后端，TS） | 满足 |
| 数据不出境、只用境内官方 API | 满足，需确保两个 LangSmith 环境变量不设 | 有风险：硬依赖 langsmith，默认模型是境外模型 | 满足，需关闭会话日志上传与 OTel；匿名 id 标头外发到 DeepSeek（境内） | 满足 |
| Python 只读工具 6～8 个 | 满足 | 满足，但多出文件系统工具 | 只能经 MCP，多一层进程与协议 | 满足 |
| 不暴露 shell/文件/浏览器 | 满足（默认无工具） | 不满足（`read_file` 必须保留） | 需自写独立 profile 并验证 | 满足 |
| 系统提示词由统一组件提供 | 满足（`system_prompt`、`wrap_model_call`） | 部分满足（与 profile 提示词拼接） | 满足（`DSH_SYSTEM_PROMPT` 或 patch） | 满足 |
| 流式回答、推理过程可见 | 满足（需 `ChatDeepSeek`；网关透传未查证） | 同左 | 不满足 token 级流式（推断） | 满足（自己写） |
| 运行记录写自己的库 | 满足（callbacks/middleware） | 满足 | 部分满足（消费通知后自写） | 满足 |
| 以后代操作：审批、中断-恢复 | 满足（HITL + Postgres checkpointer），需处理节点重跑的幂等性 | 满足 | 部分满足（在线审批；跨重启挂起未查证） | 需自建 |
| 两个后台抽取活动直接结构化输出 | 可用 `with_structured_output`，不必用 agent | 不适用 | 不适用 | 直接调 SDK |
| 一切皆插件、只取适用部分 | 较好：middleware 可插拔，包可按需装 | 较差：预设栈不可完全拆 | 理念最契合，但运行时整体引入 | 最好，但插件机制要自己设计 |
| 确定性优先、稳定、可替换 | 较好：1.x 语义化版本；需锁版本 | 较差：0.x | 较差：开发者预览 | 最好 |

---

## 6. 建议

### 方案 A（推荐）：LangChain `create_agent` 作为库嵌入 Python 服务

做法（推断，供讨论）：

- 发布 1：`langchain` + `langchain-deepseek`，`ChatDeepSeek(base_url=<网关>)`；工具写成普通 Python 函数；系统提示词由统一组件生成后传 `system_prompt`；用户与权限等运行时数据走 `context_schema`；用 `ModelCallLimitMiddleware` 或较低的 `recursion_limit` 限制步数；用 `stream_mode=["messages","updates"]` + `version="v2"` 给前端流式输出；用自定义 middleware/callback 写运行记录到自己的 PostgreSQL。不用 checkpointer（只读问答由我们自己保存对话历史即可）。
- 代操作：加 `HumanInTheLoopMiddleware(interrupt_on={写入工具: ...})` + `AsyncPostgresSaver`；写入工具放在 interrupt 之后并做成幂等。
- 在它外面定义我们自己的"agent 运行时"接口（输入：问题、上下文、工具集；输出：事件流与运行记录），框架只出现在接口的一个实现里，日后可换成方案 C。
- 锁定 `langchain`、`langgraph`、`langchain-core`、`langchain-deepseek` 的版本。

代价与风险：

- 依赖面中等（langchain、langgraph、langchain-core、langchain-openai、openai、tiktoken 等）；小版本更新频繁，需要锁版本、定期升级。
- `ChatDeepSeek` 不回传 `reasoning_content`；如果 DeepSeek-V4.1 要求回传，需要自定义子类（未查证，必须实测）。
- 网关是否透传 `reasoning_content`（含流式）未查证，必须实测。
- LangGraph 的中断恢复是"节点从头重跑"，代操作的副作用必须幂等。
- 必须在部署配置中确保 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY` 不被设置。

### 方案 B（不推荐作为运行时）：dsh 以 Python SDK 子进程驱动

代价与风险：

- 每个服务进程多一个 Node 子进程；Python 工具只能写成 MCP 服务器，又多一层进程与协议。
- 没有 token 级流式（推断），与"需要流式回答"冲突；会话持久化没有 PostgreSQL。
- 默认 profile 带 shell 或完整工具集，要自写独立配置树才能只留业务工具，并需关闭会话日志上传、OTel 等外发路径。
- 开发者预览，官方声明会有破坏性变更。
- 可取之处是设计理念，见 3.12；建议只借鉴到我们自己的接口与 middleware 设计中。

### 方案 C（后备）：自写最小循环

做法与代价：

- 直接用 OpenAI 兼容 SDK 调网关：发请求 → 解析工具调用 → 执行 Python 工具 → 回填结果 → 直到无工具调用或到达步数上限；流式与 `reasoning_content` 自己解析，回传规则自己控制。
- 发布 1 的规模（单 agent、6～8 个只读工具、无写入）用几百行代码即可覆盖（推断），完全确定、无第三方追踪风险、依赖最少。
- 代价：代操作需要的审批、中断-恢复、持久化要自己设计；容错、重试、上下文压缩、并行工具调用等都要自己写和测。

### 选择方式

两种路线在发布 1 的工作量差别不大，可以用同一组金标问题做一次对比原型：方案 A 与方案 C 各接上同样的工具与系统提示词，检查流式、推理内容、工具调用正确性和运行记录完整性。原型须验证的点包括：网关对 `reasoning_content` 的透传；DeepSeek-V4.1 思考模式下工具调用是否要求回传推理内容；`stream_mode="messages"` 中 `reasoning` 块是否正常出现。

---

## 未查证要点

1. DeepSeek-V4.1 在思考模式下调用工具时，是否要求在后续请求中回传 `reasoning_content`（`ChatDeepSeek` 不回传）。
2. 我们的 OpenAI 兼容网关是否透传 `reasoning_content`，包括流式 `delta.reasoning_content`。
3. `ChatDeepSeek` 产生的 `reasoning` 内容块在 `create_agent` 的 `stream_mode="messages"` 中是否按预期出现（只由源码推出，未实测）。
4. L8 所说"`deepseek-reasoner` 不支持工具调用和结构化输出"是否适用于 DeepSeek-V4.1。
5. LangChain/LangGraph 除 LangSmith 环境变量外，是否还有其他默认外发（如匿名使用统计）。
6. `deepagents` 硬依赖 `langsmith`，在未设置环境变量时是否会外发数据。
7. LangChain 不依赖 LangSmith 的开源评测工具。
8. `langchain` 1.7.0、`langgraph` 1.3.5、`deepagents` 0.7.53 及各自 1.0.0 的发布日期。
9. `langgraph-checkpoint-postgres` 的表结构迁移策略与兼容承诺（release policy 未单独覆盖）。
10. Deep Agents"Running without subagents"的具体步骤。
11. dsh Python SDK 的 `session.event` 通知是否完整包含助手消息中的推理文本。
12. dsh 审批请求能否跨运行时进程重启挂起、之后再答复。
13. dsh 能否组装出只含 MCP 工具、无 shell 的独立 SDK profile（理论可行，未验证）。
