# 后端：PS 链（切片 2，Q-157；待办 05 接入真实模型）

A 类代码（[ADR 0003](../docs/adr/0003-engineering-conventions.md) 第 1 节），由编码 agent 按[架构设计](../docs/design/architecture.md)和[实现设计](../docs/design/implementation.md)手写。AI 起草、修改、内容检查默认是假实现，不调用大模型；启动时加 `-ai=llm` 才接真实模型（按次计费）。

| 目录 | 类别 | 内容 |
|---|---|---|
| `db/schema.sql`、`db/queries.sql` | A | 建表（对象→表、属性→列、枚举存取值编号）与读写语句；`sqlc generate` 产出 `internal/store` |
| `api/openapi.yaml` | A | 每个活动一个命令、每个对象一个查询；在 `api/` 下运行 `oapi-codegen -config oapi.cfg.yaml openapi.yaml`，产出 `api/api.gen.go` |
| `internal/rules` | A | 事实与约束的 Go 实现；`model/cases.yaml` 正反例在 Go 侧跑通（规则两边一致） |
| `internal/domain` | A | 活动入口：权限 → 前置条件 → 扩展点 → 写入 → 状态转换 → 事件 → 运行记录；执行后判定不变量；策略触发后续活动；幂等键 |
| `internal/httpapi` | A | 生成接口 → 领域层与查询 |
| `internal/ext` | C | 扩展点：起草、修改、内容检查。`Fake` 为假实现；`LLM` 接 OpenAI 兼容接口，提示词沿用起草模型比较（Q-155、Q-156） |
| `internal/meta`、`internal/modelinfo` | B | 模型版本、编号；运行时读模型取名称（`/api/model/labels`） |
| `cmd/seed` | — | 从金标实例导入虚构数据，只用于本地试用 |

```
cd backend
go run ./cmd/seed                 # 重建 ../var/app.db 并导入虚构数据
cd ../app/web && npm run build && cd ../../backend   # 页面（含从 OpenAPI 生成类型）
go run ./cmd/server               # http://127.0.0.1:8766，AI 为假实现
go run ./cmd/server -ai=llm       # 起草用 DRAFT_*，检查用 CHECK_*（没填沿用 JUDGE_*）；读 ../evals/baseline/.env
go test ./...                     # 正反例对照、用例路径
```

`db/queries.sql` 只用 ASCII：sqlc 1.29 的 SQLite 解析器按字节切语句，多字节注释会让它出错。

接真实模型时，扩展点在写事务之前调用（`runWith` 的 prep 阶段），事务内重新查前置条件再写入；一次调用的模型、用量和耗时写入回执的 `outputs`（“AI 调用”），随运行记录保存。起草后的内容检查由策略同步执行，起草请求要等起草和检查都完成才返回。学生自改稿没有写作任务单，内容检查先调用 `Drafter.TaskList` 生成一份，写入这一版的交付说明（Q-161）；一次活动调用多次大模型时，“AI 调用”依次记下各次的用量。
