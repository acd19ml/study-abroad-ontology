# 工具包读取的文件格式

`mining.py` 各子命令读取的文件格式。术语见 `mining-vocabulary` 技能。标“待确认”的格式是按流水线设计推断的，`/setup-mining-workspace` 时与实际产物核对。

## 元模型快照 `metamodel/<版本>/`

**`schema.json`**：表结构，即 `db init` 用来建表的结构。可以是表的数组，也可以是 `{"tables": [...]}`。每张表：

```json
{"name": "metagraph_node",
 "columns": [{"cid": 0, "name": "code", "type": "TEXT", "notnull": true, "default": null, "pk": false}],
 "indexes": [{"name": "idx_node_code", "columns": ["renter_id", "application_code", "code"], "unique": false, "partial": false}],
 "unique_constraints": [],
 "foreign_keys": [{"column": "source_metagraph_id", "ref_table": "metagraph_node", "ref_column": "metagraph_id"}]}
```

**`classes.json`**（可选，待确认）：类、属性和关系的定义。没有它时，`semantic` 和 `uncovered` 类变更无法检出。

```json
{"classes": [
  {"class_code": "BUSINESS_OBJECT", "name": "业务对象", "definition": "……",
   "attributes": [{"code": "owner_module", "name": "所属模块", "type": "TEXT", "required": false, "definition": "……"}],
   "relations": [{"to": "BUSINESS_ENTITY", "definition": "包含"}]}
]}
```

元模型平台的实际格式不同时，写一个转换脚本把它转成以上形状，不改工具包。

## 契约 `contract.json`

见 `setup-mining-workspace/templates/contract.json`。字段：

| 字段 | 含义 |
|---|---|
| `skill` | skill 名，与流水线表一致 |
| `role` | 写入关口填 `"gate"`（即 db-init），其他省略 |
| `consumes` | 读取的上游：写 skill 名（如 `db-init`）表示读它的产出；写 `class:<类>` 表示读该类的全部产出者；`metamodel` 表示读元模型快照。`contract-diff` 据此建立依赖图 |
| `writes_tables` | 写入的表 |
| `produces.classes` | 产出的 `class_code` |
| `produces.node_fields` | 填写的节点列 |
| `produces.metadata_keys` | 按类列出写入 `metadata_content` 的键 |
| `produces.relations` | 产出的关系，`{"from": 类, "to": 类}` |

契约只描述 skill 产出什么。怎么评测写在评测计划 `evals/plans/<skill>.md` 中。

## 证据 `source_evidence`

JSON 对象或对象数组。`path` 相对代码库根目录；行号从 1 开始，含首尾；`snippet` 可选，按空白规范化后必须出现在所指行内。

```json
{"path": "src/order/Order.java", "start_line": 12, "end_line": 30, "snippet": "public class Order"}
```

## 台账 `ledger.jsonl`

一行一条，也可以是 JSON 数组。同一候选出现多次时，以最后一条为准（重试会覆盖之前的记录）。`stored`、`rejected`、`failed` 是终态，其他状态都视为未终结。

```json
{"candidate": "shard-03/17", "state": "stored", "key": "BUSINESS_OBJECT:order"}
{"candidate": "shard-03/18", "state": "rejected", "reason": "工具类，规则 R3"}
{"candidate": "shard-04/02", "state": "failed", "reason": "timeout"}
```

`stored` 必须带 `key`（即业务键），`ledger --db` 用它与 db 对账。

## 参照来源文件 `evals/sources/<样本>/<来源>.json`

每个参照来源（外部事实的导出、独立的发现方法）各输出一份业务键列表，供 `crosscheck` 使用。也可以写成 `"CLASS:code"` 字符串的列表。

```json
[{"class_code": "BUSINESS_OBJECT", "code": "order"}]
```

`score --candidates` 也接受这个格式，用来计算某一个来源的覆盖率。

## 埋点 `evals/seeds/<样本>/`

样本副本中植入的已知对象。为了让 `score` 直接计算埋点召回率，期望结果写成只含正例的金标格式：`seeds.json`。每条注明它代表哪种写法：

```json
{"nodes": {"positive": [{"class_code": "BUSINESS_OBJECT", "code": "seed_wrapped_send", "pattern": "经封装工具类调用"}]}}
```

## 金标 `gold.json`

金标是共识金标：多个独立来源的共识，加上人的裁决。正例必须产出，反例不得产出。`fields` 列出要核对的字段，`metadata_content` 的键写成 `metadata_content.<键>`。

每条注明来源和依据。`score` 会忽略这两个字段，它们供人和 `/grill-change` 使用：

| 字段 | 取值 |
|---|---|
| `source` | `consensus`（独立来源一致）、`adjudicated`（人裁决分歧）、`external`（外部事实）、`rule-example`（规则示例）、`spot-check`（抽查） |
| `basis` | 依据的规则条目和元模型版本，例如 `"R3@v12"`。元模型口径变化后，按这个字段找出可能失效的条目 |

```json
{"nodes": {
   "positive": [{"class_code": "BUSINESS_OBJECT", "code": "order", "source": "consensus", "basis": "R1@v12",
                 "fields": {"name": "订单", "metadata_content.owner_module": "trade"}}],
   "negative": [{"class_code": "BUSINESS_OBJECT", "code": "string_utils", "source": "rule-example", "basis": "R3@v12",
                 "reason": "工具类，不是业务对象"}]},
 "relations": {
   "positive": [{"source": ["BUSINESS_OBJECT", "order"], "target": ["BUSINESS_ENTITY", "order_line"]}],
   "negative": []}}
```

`gold-proposals.json` 格式相同，每条可以加 `"confirmed": true`。

## 及格线 `bars/<skill>.json`

按评测手段分节。`score` 一节可以直接传给 `score --bar`，其余各节由 `/evolve-skill` 逐项对照。

```json
{"score": {"recall": 0.9, "precision_judged": 0.95, "field_accuracy": 0.9,
           "per_class": {"BUSINESS_OBJECT": {"recall": 0.85}}},
 "seeds": {"recall": 0.95},
 "crosscheck": {"estimated_coverage": 0.9},
 "flow_completeness": 1.0,
 "stability": 0.9}
```

某个指标无法计算（分母为 0）时视为未达标，说明需要补参照。

## 对照文件（`artifact-diff --mapping`）

节点对应关系，JSON 数组或 JSONL。`a` 是旧库业务键，`b` 是新库业务键，写成 `<class_code>:<code>`。

```json
[{"a": "MQ:AIApprovalReasonConsumer_begin", "b": "MQ:T_CFS_APPLY_TO_EACCOUNTING", "kind": "related",
  "source": "model", "confidence": "疑似（两次一致）", "reason": "两边都写到杂收推送 eaccounting"},
 {"a": "API:ICommUserService_findUser", "b": "API:API-CommUserServiceFindUser", "kind": "same",
  "source": "人工", "confidence": "confirmed", "reason": "同一接口换了写法"}]
```

| 字段 | 含义 |
|---|---|
| `kind` | `same`：同一个节点，配对后逐字段比较；`related`：不是同一个节点但互相对应（例如换了口径），只并排展示，可以一对多、多对一。默认 `same` |
| `source` | 对应关系从哪来：`model`、`人工`、`excel`、`消息平台`、`代码搜索` 等 |
| `confidence` | `confirmed`，或 `疑似（两次一致）`、`疑似（不稳定）` |
| `reason` | 依据，一句话 |

键不在库里的条目、和已有配对冲突的 `same` 条目不会被使用，列在输出的 `pairing.mapping_issues` 里。

## 待匹配清单（`artifact-diff --pending`）

所有还没配上、也不在对照文件里的节点，各带预选的候选，供模型判断对应：

```json
{"groups": [{"group": "MQ", "classes_a": ["MQ"], "classes_b": ["MQ"], "a": 395, "b": 124,
             "a_with_candidates": 380, "b_with_candidates": 120},
            {"group": "跨类", "classes_a": ["Job"], "classes_b": ["Task"], "a": 12, "b": 15, "…": "…"}],
 "forward": [{"group": "MQ", "key": "MQ:T_CFS_APPLY_TO_EACCOUNTING", "name": "…", "description": "…",
              "source_types": ["excel"], "neighbors": ["Entity:…"],
              "candidates": [{"key": "MQ:AIApprovalReasonConsumer_begin", "name": "…", "description": "…",
                              "source_types": ["code"], "neighbors": ["…"], "score": 1.42,
                              "shared_words": ["eaccounting", "apply"], "mentions_code": true,
                              "shared_neighbors": ["Entity:…"]}]}],
 "reverse": [{"group": "MQ", "key": "MQ:AIApprovalReasonConsumer_begin", "…": "…", "candidates": ["…"]}]}
```

- 分组：同一个类两边都有剩余的自成一组；只在一边有剩余的类合成一个“跨类”组（`group` 为 `跨类`），类改了名也能对上。
- `forward` 是新库节点，候选在旧库；`reverse` 是旧库节点，候选在新库。每条自成一体，可以切片分批。
- 候选按三样依据打分：名称、描述、code 里的共同词，按词在两个库中的稀有程度加权；一方的文字（含 metadata 里的值）直接写着另一方的 code（`mentions_code`，加 1 分）；已配上的共同邻居（每个加 0.2 分，最多 3 个）。每个节点最多 5 个（`--cand-k`）。
- `diff.json` 里只保留 `groups`，不含 `forward` 和 `reverse`。

## 模型判断（`artifact-merge` 的输入）

正向、反向各一个或多个文件，每个是 JSON 数组：

```json
[{"a": "MQ:AIApprovalReasonConsumer_begin", "b": "MQ:T_CFS_APPLY_TO_EACCOUNTING", "kind": "related",
  "reason": "消费者 metadata 里写着这个 topic"}]
```

`mm artifact-merge` 把两个方向合并成对照文件：两个方向都选中的标 `疑似（两次一致）`，只有一个方向选中的标 `疑似（不稳定）`；两个方向都判为 `same` 且两边都只有这一个对应时记为 `same`，其余记为 `related`；`--existing` 里的条目原样保留。

## `artifact-diff` 的阈值

都是参数，默认值见 `mm artifact-diff --help`：
- 改名：已配对节点上一致率至少 0.9（`--min-agreement`），至少 5 对（`--min-pairs`），旧值至少 3 种（`--min-distinct`，防止状态、布尔这类值误判）。
- 口径变化（只作说明，不决定哪些节点交给模型）：配上的节点不到两边较少一方的 10%（`--scope-overlap`）。
- 候选：每个节点最多 5 个（`--cand-k`）；出现在两库一半以上节点里的词不参与打分（`--cand-common`）。
- 动态键区：一个对象位置上至少 20 种键（`--dyn-min-keys`），且每个键平均只出现在不到 20% 的对象里（`--dyn-max-share`）。

改过阈值的，在结论里写明。

## 运行 `runs/<运行号>/run.json`

```json
{"metamodel_version": "v12", "skills": {"db-init": "<提交>", "mine-business-objects": "<提交>"},
 "repo_commit": "<提交>", "fixture": "<样本名>", "attempt": 1}
```

## 评测计划 `evals/plans/<skill>.md`

由 `/design-eval` 写入，模板见该技能。

## 提案包 `proposal.md`

放在提案分支的根目录，由 `/submit-skill-change` 生成，`/assess-proposal` 读取：

```markdown
# 提案：<标题>

- 提交人：<名字>
- 基于主线提交：<提交号>
- 改动的 skill：<列表>
- 类型：skill 改动 / 参照或规则改动（两者不能混在一个提案里）

## 改动与假设
| 编号 | 改动 | 文件 | 假设：会让哪些条目从什么错误变为正确 | 能否单独生效 |

## 契约变化
`mm contract-diff` 的摘要

## 自测
样本、运行次数、`compare` 摘要（只作参考，系统会重跑）
```

## 评测基点 `base.json`

每份评审报告旁边都放一份，记录报告是在什么前提下得出的。`stale` 读它来判断报告是否失效。

```json
{"metamodel_version": "v12",
 "mainline_commit": "<报告评测时主线的提交>",
 "branch_commit": "<被评测分支的提交>",
 "fixtures": {"<样本名>": "<样本代码库的提交>"},
 "closure": ["<本报告评测覆盖的 skill>"]}
```

## 迁移记录 `changes/<变更号>/migration.md`

```markdown
# 迁移：<变更号>

- 迁移分支：migrate/<变更号>
- 开出时的主线提交：<提交>
- 起始元模型版本：<metamodel/CURRENT 中的版本>
- 目标元模型版本：<版本>（迁移期间元模型再次更新时改写，并记录历史）
- 状态：进行中 / 待切换 / 已切换

## 迁移期间合并进主线的提案
| 提案 | 与迁移闭包的交集 | 补的迁移卡 |
```
