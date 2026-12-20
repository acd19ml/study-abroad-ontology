# 0006 “问 AI”的 agent 运行时：LangChain create_agent 作为库

- 状态：已采纳（2026-12-20，用户：“都按建议”，Q-195）
- 来源：第 9 步架构设计；调研见 [agent 运行时框架调研](../research/agent-runtime-frameworks.md)。

## 决定

1. “问 AI”的 agent 循环用 LangChain 1.x 的 `create_agent`（底层 LangGraph），作为库嵌入 Python 服务；模型经 `ChatDeepSeek` 接境内网关。
2. 外面包一层项目自己的 agent 运行时接口；换框架或改为自写循环时只改这一层。
3. 发布 1 只装 `langchain` 和 `langchain-deepseek`，不启用 LangSmith（部署环境不设 `LANGSMITH_TRACING`、`LANGSMITH_GATEWAY`），不用持久化；代操作上线时再加人工审批中间件和 PostgreSQL 持久化。
4. 两个后台 AI 活动（提取背景事实、AI 抽取项目要求）不走 agent 循环，直接调用大模型的结构化输出。
5. 运行记录以项目数据库为准，由运行时接口在每轮结束时写入。

## 理由

- 普通 Python 库，工具就是 Python 函数，默认不带任何工具，满足“不得向 agent 暴露模型之外的能力”；[ADR 0004](0004-backend-stack-and-deployment.md) 不用改。
- 探针实测（4 道金标题）：推理内容可取到并逐段流式输出，思考模式下多轮工具调用（最多 18 次）没有报错，回答逐字流式。
- 放弃 DeepSeek Harness：Node 运行时只能以子进程驱动，Python SDK 拿不到逐字流式，工具只能写成 MCP 服务器或 TS 插件，处于开发者预览。其设计思路（能力可替换、模型可见即记录、守卫插件、审批缺省拒绝）用于运行时接口设计。放弃 Deep Agents：文件读取工具去不掉，硬依赖境外厂商的包。

## 影响

- 新增依赖 `langchain`、`langchain-deepseek`（会带入 `langsmith` 包，只装不用）。
- 后备方案：自写最小循环（发布 1 只有只读工具）。
