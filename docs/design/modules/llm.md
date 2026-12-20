# 模块详细设计：`llm` 大模型出口

- 状态：用户已审阅（2026-12-20，Q-212）。
- 类别：B 类。
- 依据：ADR 0006；架构设计 9.3、9.6；技术提案“安全与隐私”“运维与成本”。

## 1. 职责

所有大模型调用的唯一出口：按任务类别选模型、去标识、超时与重试、用量与费用记录、费用告警。问 AI 的 LangChain `ChatDeepSeek` 也经这里构造，不在别处直接建客户端（本地检查“外发地址”）。

## 2. 接口

```python
def structured(task: str, messages, schema, run_id, names=None) -> (obj, Usage)  # 后台 AI 活动：结构化输出
def vision_text(task: str, image_bytes, content_type, run_id) -> (str, Usage)    # 解析兜底链：看图读文字
def chat_model(task: str) -> BaseChatModel                              # 问 AI：返回已配置的 LangChain 模型
```

`task` 为任务类别（如 `ask_ai`、`extract_facts`、`extract_requirement`、`vision_parse`），配置中每类指定模型、思考模式、超时、并发上限。具体选哪个模型排在编码阶段按样本比较。

## 3. 去标识

发出前对文字做确定性替换：身份证号、护照号、手机号、邮箱按正则替换为占位符（`[ID]`、`[PASSPORT]`、`[PHONE]`、`[EMAIL]`）；人名由调用方经 `names`（姓名 → 替换词）给出，如学生姓名替换为“学生”（本模块是 B 类，不含业务名称）。返回内容中的占位符不还原（输出写入的是事实内容，不需要姓名）。手写测试逐条覆盖。

配置来自环境变量：`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`（缺省模型）、`LLM_MODEL_<任务类别>`、`LLM_PRICE_IN`/`LLM_PRICE_OUT`（每百万 token，元）、`LLM_ALERT`、`LLM_TIMEOUT`。没配时出口为空：兜底链跳过看图，AI 活动由调用方处理。发布 1 提取与看图都用 DeepSeek（Q-238）。

## 4. 用量与费用

- 每次调用记入 `llm_call`（运行记录的一部分，按运行 ID 关联）：模型、输入输出 token、耗时、费用（按配置的单价算）、重试次数、结果。另起连接写入，调用方回滚也保留（钱已经花了）。
- 当月累计费用达到告警线（¥200，配置）时写告警日志并在观测台显示；不自动停止调用（停用会影响业务，由人决定）。

## 5. 失败

超时（配置，默认 60 秒；问 AI 流式不设总超时，只设首字超时）或 5xx 时重试 2 次，指数退避；仍失败抛出，由调用方决定（转兜底链下一步、任务失败待处理、问 AI 显示失败）。4xx 不重试；结构化输出不是 JSON 时直接抛出。

## 6. 测试约束

手写：去标识规则、重试与放弃、费用累计与告警；对境内网关的连通用一次探针脚本，不进自动测试。
