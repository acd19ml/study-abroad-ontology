# agent 侧：语义服务与工具

切片 1（首个场景 × 读模型）的 agent 侧代码，属于“读模型运行的代码”（[ADR 0003](../../docs/adr/0003-engineering-conventions.md) 第 1 节）：代码中不含业务内容，运行时读 `model/contexts/*/*.yaml` 和 `GLOSSARY.md`。

| 文件 | 内容 |
|---|---|
| `semantic.py` | 语义服务：search、browse、get、explore、check_action、compute_fact |
| `instances.py` | 读业务数据（US-1805）：按模型的对象、标识、关系读 `var/app.db`（只读），业务事实用模型的受限表达式算；工具 list_instances、get_instance、offer_choices |
| `tools.py` | 函数调用外壳（OpenAI 兼容的 tools 定义）；描述中的示例加载时从模型取 |
| `cli.py` | 命令行，人工排查用 |
| `runtime.py` | agent 运行时：一次提问调用工具作答，写运行记录（`var/runs/`）；“答错了”写反馈（`var/feedback.jsonl`）。系统提示词的内容取自模型 |
| `server.py` | 本地 HTTP 服务（只用标准库，只监听本机）：`/api/ask`、`/api/feedback`、`/api/element`，并提供 `app/web/dist` 的提问页 |

```
cd app/web && npm install && npm run build && cd ../..   # 构建提问页（一次）
AGENT_FAKE=1 python3 app/agent/server.py                 # 测试模式：不调用大模型，不花钱
python3 app/agent/server.py                              # 正式：调用大模型（配置见下），按调用计费
python3 app/agent/cli.py search '{"query": "放弃"}'
scripts/check.sh          # 提交前检查：模型校验、无业务内容、泄题、单元测试
```

打开 http://127.0.0.1:8765 提问；切片 2 起也可以从 PS 链后端（http://127.0.0.1:8766）的“问 AI”进入，后端把 `/api/ask` 等转给本服务。对话焦点（`focus`）随提问传入并写进运行记录。大模型接口读环境变量 `AGENT_BASE_URL`、`AGENT_API_KEY`、`AGENT_MODEL`、`AGENT_PRICE_IN`、`AGENT_PRICE_OUT`；没有设置时用 `evals/baseline/.env` 中的 `BASELINE_*`（当前为 GLM-5.3-Flash）。密钥文件不入库。

由评测分支 `eval/read-model` 的 `model/read_eval/` 提升而来（Q-118）；评测脚本留在评测分支。
