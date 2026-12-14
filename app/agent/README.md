# agent 侧：语义服务与工具

切片 1（首个场景 × 读模型）的 agent 侧代码，属于“读模型运行的代码”（[ADR 0003](../../docs/adr/0003-engineering-conventions.md) 第 1 节）：代码中不含业务内容，运行时读 `model/contexts/*/*.yaml` 和 `GLOSSARY.md`。

| 文件 | 内容 |
|---|---|
| `semantic.py` | 语义服务：search、browse、get、explore、check_action、compute_fact |
| `tools.py` | 函数调用外壳（OpenAI 兼容的 tools 定义）；描述中的示例加载时从模型取 |
| `cli.py` | 命令行，人工排查用 |

```
python3 app/agent/cli.py search '{"query": "放弃"}'
scripts/check.sh          # 提交前检查：模型校验、无业务内容、泄题、单元测试
```

由评测分支 `eval/read-model` 的 `model/read_eval/` 提升而来（Q-118）；评测脚本留在评测分支。
