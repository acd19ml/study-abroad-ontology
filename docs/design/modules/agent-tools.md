# 模块详细设计：问 AI 的工具与查询

- 状态：草稿，待用户审阅。
- 上层：[agent 架构](../architecture/agent.md)第 4 节。工具的数据来自[后端架构](../architecture/backend.md)第 4 节的查询入口。
- 相关：一问的执行过程见 [ask_ai](ask_ai.md)，回答的组成和引用见[回答协议](ask-ai-answer.md)。
- 依据：Q-280、Q-282、Q-284、Q-289。

## 1. 工具清单

| 类型 | 工具 | 功能 | 参数 |
|---|---|---|---|
| 查定义 | `search_definition` 搜索定义 | 按关键词查找业务语义模型中的元素 | 关键词；元素类型（可选） |
| | `read_definition` 读取定义 | 读取一个元素的全部内容；不填编号时返回目录 | 元素编号（可选） |
| | `explore_relations` 查关系 | 列出与一个元素相连的元素 | 元素编号；方向（引用了谁、被谁引用） |
| 查数据 | `run_query` 预定义查询 | 执行第 4 节的一个查询 | 查询名；该查询的参数；要返回的内容（可选） |
| | `filter_objects` 条件查询 | 按条件列出一类对象，或分组计数 | 对象；条件；分组的属性或业务事实（可选） |
| | `evaluate_assumption` 假设判断 | 按假设的情况求值规则、业务事实或排序 | 活动、业务事实或排序规则的编号；假设的情况 |
| 界面 | `offer_choices` 请顾问选择 | 显示几个对象供点选 | 对象列表 |
| | `show_component` 显示组件 | 显示一个业务组件 | 组件名；对象或筛选条件 |

- 所有工具只读，业务写入不提供工具。
- 新增业务内容时修改模型或登记查询，工具数量不变。
- 对象和选择项只能来自本次提问的工具返回或当前对象，不接受大模型自行给出的编号。

**真实对象与假设情况分开**：真实的申请能否执行某个活动、缺什么，由“申请详情”返回，不使用 `evaluate_assumption`。假设判断只使用提问中给出的条件，缺少的条件列为“需要补充”，不用真实数据填补。

## 2. 选择工具

```mermaid
flowchart TB
  Q[问题] --> A{问什么}
  A -->|名词含义、规则、流程| D[查定义]
  A -->|某个对象或列表的情况| B{有对应的预定义查询}
  B -->|有| P[预定义查询]
  B -->|没有| F[条件查询]
  A -->|假设的情况会怎样| E[假设判断]
```

预定义查询的目录放在系统提示中，每项包含名称、用途和参数，由模型中的逻辑工具生成。大模型不需要先检索就能选用。查询超过约 20 个时，改为经 `search_definition` 查找，避免系统提示过长。

系统提示同时列出条件查询可用的对象名称，避免大模型猜测名称。

## 3. 工具的参数结构

每个工具由名称、说明和参数结构（JSON Schema）组成，直接传给大模型。所有参数结构都不允许多写字段，服务端按同一份结构校验，不符合时按“参数错误”返回。说明的写法见第 6 节。

### 3.1 `search_definition` 搜索定义

```json
{
  "name": "search_definition",
  "description": "按关键词查找业务语义模型中的名词、规则、活动等定义。不知道元素编号时用。查具体的学生、项目、申请时改用 run_query。返回元素编号、名称和类别；没有精确匹配时返回相近的结果。",
  "parameters": {
    "type": "object",
    "properties": {
      "关键词": {"type": "string", "description": "业务用语，例如规则或名词的名称"},
      "类型": {"type": "array", "items": {"type": "string"}, "description": "可选。只查这些元素类型，例如 业务对象、规则、业务活动"}
    },
    "required": ["关键词"],
    "additionalProperties": false
  }
}
```

### 3.2 `read_definition` 读取定义

```json
{
  "name": "read_definition",
  "description": "读取一个元素的完整定义。已知元素编号、需要含义或规则内容时用。不知道编号时先用 search_definition。返回含义、内容、来源和是否已上线。",
  "parameters": {
    "type": "object",
    "properties": {"编号": {"type": "string", "description": "可选。元素编号；属性写“对象编号/属性名”。不填时返回业务能力和价值流的目录"}},
    "required": [],
    "additionalProperties": false
  }
}
```

### 3.3 `explore_relations` 查关系

```json
{
  "name": "explore_relations",
  "description": "列出与一个元素相连的元素。问某条规则或属性影响哪些内容、某个活动依据什么时用。只说明定义之间的关系；查某个学生有哪些申请时改用 run_query。返回相连元素的编号、名称和关系。",
  "parameters": {
    "type": "object",
    "properties": {"编号": {"type": "string", "description": "元素编号"}, "方向": {"type": "string", "description": "引用了：它引用的元素；被引用：引用它的元素", "enum": ["引用了", "被引用", "全部"]}},
    "required": ["编号", "方向"],
    "additionalProperties": false
  }
}
```

### 3.4 `run_query` 预定义查询

```json
{
  "name": "run_query",
  "description": "查询业务数据。问某个学生、项目、申请或稿件的情况时先用它，可用的查询和参数见系统提示。没有合适的查询时用 filter_objects；问规则或名词的含义时用 search_definition。返回业务名称和取值。",
  "parameters": {
    "type": "object",
    "properties": {
      "查询": {"type": "string", "description": "查询名称", "enum": ["项目列表", "项目详情", "学生详情", "申请列表", "申请详情", "申请的 PS", "PS 版本详情", "工作台待办"]},
      "参数": {"type": "object", "description": "该查询的参数，见系统提示中的查询目录；没有参数时填 {}"}
    },
    "required": ["查询", "参数"],
    "additionalProperties": false
  }
}
```

### 3.5 `filter_objects` 条件查询

```json
{
  "name": "filter_objects",
  "description": "按条件列出一类对象，或分组计数。没有合适的预定义查询时用，例如找出检查不合格的稿件、统计各学校的项目数。有对应的预定义查询时改用 run_query。返回对象的名称、属性和业务事实，或各组的数量。",
  "parameters": {
    "type": "object",
    "properties": {
      "对象": {"type": "string", "description": "业务对象名称，见系统提示"},
      "条件": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "字段": {"type": "string", "description": "属性名或业务事实名；相连对象的写“对象.属性”"},
            "比较": {"type": "string", "description": "比较方式", "enum": ["等于", "包含", "不早于", "不晚于", "未填写"]},
            "值": {"type": "string", "description": "取值名称；日期写 YYYY-MM-DD。比较为“未填写”时不填"}
          },
          "required": ["字段", "比较"],
          "additionalProperties": false
        },
        "description": "可选。多个条件须同时满足"
      },
      "分组": {"type": "string", "description": "可选。属性名、业务事实名或“对象.属性”；填写后只返回各组数量"}
    },
    "required": ["对象"],
    "additionalProperties": false
  }
}
```

### 3.6 `evaluate_assumption` 假设判断

```json
{
  "name": "evaluate_assumption",
  "description": "按假设的情况判断能否执行某个活动、计算业务事实或排序。只在问题给出假设条件时用，例如“如果……能不能……”。问真实申请能否递交、还差什么时改用 run_query 的“申请详情”。返回结果、不满足的条件和需要补充的信息。",
  "parameters": {
    "type": "object",
    "properties": {
      "编号": {"type": "string", "description": "业务活动、业务事实或排序规则的元素编号"},
      "假设": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {"字段": {"type": "string", "description": "“对象.属性”或“对象.业务事实”，用模型中的名称"}, "值": {"type": "string", "description": "取值名称；日期写 YYYY-MM-DD"}},
          "required": ["字段", "值"],
          "additionalProperties": false
        },
        "description": "问题中给出的条件；只写问题明确说到的，不推测"
      },
      "输入": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {"名称": {"type": "string", "description": "活动所需信息的名称"}, "值": {"type": "string", "description": "取值"}},
          "required": ["名称", "值"],
          "additionalProperties": false
        },
        "description": "可选。判断活动时，活动的所需信息"
      },
      "记录": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "名称": {"type": "string", "description": "这条记录的称呼，例如“项目 A”"},
            "取值": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {"字段": {"type": "string", "description": "“对象.属性”或“对象.业务事实”，用模型中的名称"}, "值": {"type": "string", "description": "取值名称；日期写 YYYY-MM-DD"}},
                "required": ["字段", "值"],
                "additionalProperties": false
              },
              "description": "这条记录的条件"
            }
          },
          "required": ["名称", "取值"],
          "additionalProperties": false
        },
        "description": "可选。排序时使用，每个参与排序的对象一条"
      }
    },
    "required": ["编号", "假设"],
    "additionalProperties": false
  }
}
```

### 3.7 `offer_choices` 请顾问选择

```json
{
  "name": "offer_choices",
  "description": "显示几个对象供顾问点选。问题所指的对象有多个候选时用；只有一个候选时直接使用，不询问。显示后结束本次回答，等待顾问选择。",
  "parameters": {
    "type": "object",
    "properties": {
      "对象": {"type": "string", "description": "业务对象名称"},
      "选项": {"type": "array", "items": {"type": "string"}, "description": "对象 id，须来自本次提问的返回", "minItems": 2},
      "说明": {"type": "string", "description": "一句话，说明需要选择什么"}
    },
    "required": ["对象", "选项", "说明"],
    "additionalProperties": false
  }
}
```

### 3.8 `show_component` 显示组件

```json
{
  "name": "show_component",
  "description": "在回答中显示业务组件。需要展示一份申请、一个项目的要求或一组项目时用；只需说明一两个取值时直接写文字。返回是否已显示和内容摘要。",
  "parameters": {
    "type": "object",
    "properties": {
      "组件": {"type": "string", "description": "组件名称", "enum": ["申请", "项目要求", "项目列表"]},
      "id": {"type": "string", "description": "“申请”填申请 id，“项目要求”填项目 id；“项目列表”不填"},
      "内容": {"type": "array", "items": {"type": "string", "enum": ["入学条件", "语言要求", "材料", "PS 要求", "费用", "申请批次", "项目概况"]}, "description": "可选。只用于“项目要求”"},
      "筛选": {"type": "object", "description": "可选。只用于“项目列表”，参数与查询“项目列表”相同"}
    },
    "required": ["组件"],
    "additionalProperties": false
  }
}
```

### 3.9 可选值的来源

| 可选值 | 来源 |
|---|---|
| 查询名称及其参数 | 模型中的逻辑工具和查询入口的登记 |
| 申请状态、背景类别、排序规则 | 模型中的取值和规则 |
| 组件名称 | 组件登记 |
| 对象名称、属性名称 | 模型；数量多，不写成可选值，由服务端校验，错误时返回可选的名称 |

可选值由程序生成，不在代码中另写一份。问 AI 的代码属于平台能力，不含业务名称：工具说明和参数说明中的业务对象、查询名称在启动时由模型和查询登记填入，上面各节是填入后的结果。`filter_objects` 按业务事实筛选或分组时，先按其他条件查出对象，再逐个求值。

## 4. 预定义查询

### 4.1 参数结构

`run_query` 的“参数”按查询名称对应的结构校验：

```json
{
  "项目列表": {
    "type": "object",
    "properties": {
      "学校": {"type": "string", "description": "可选。全称、英文名或简称"},
      "学院": {"type": "string", "description": "可选。学院名称，包含匹配"},
      "名称": {"type": "string", "description": "可选。项目中文或英文名称中的词，用空格分开，都出现才算"},
      "批次已截止": {"type": "boolean", "description": "可选。true 只列最新申请季各批次都已截止的，false 只列还有批次没截止的"}
    },
    "required": [],
    "additionalProperties": false
  },
  "项目详情": {
    "type": "object",
    "properties": {
      "项目": {"type": "string", "description": "项目名称或 id"},
      "学校": {"type": "string", "description": "可选。项目名称对应多所学校时用"},
      "申请季": {"type": "string", "description": "可选。YYYY-MM，默认最新一季"},
      "内容": {
        "type": "array",
        "items": {"type": "string", "enum": ["入学条件", "语言要求", "材料", "PS 要求", "费用", "申请批次", "项目概况"]},
        "description": "可选，可多选。不填时返回各项目录和申请批次"
      }
    },
    "required": ["项目"],
    "additionalProperties": false
  },
  "学生详情": {
    "type": "object",
    "properties": {
      "学生": {"type": "string", "description": "学生姓名或 id"},
      "背景类别": {"type": "array", "items": {"type": "string", "enum": ["成绩", "经历", "获奖与技能", "兴趣与动机"]}, "description": "可选，可多选。不填时返回全部类别"}
    },
    "required": ["学生"],
    "additionalProperties": false
  },
  "申请列表": {
    "type": "object",
    "properties": {
      "学生": {"type": "string", "description": "可选。学生姓名或 id"},
      "状态": {"type": "string", "description": "可选。申请状态", "enum": ["准备中", "已递交", "已放弃"]},
      "排序": {"type": "string", "description": "可选。按模型中的排序规则排列；使用时必须填学生", "enum": ["PS 准备顺序", "申请时间表顺序"]}
    },
    "required": [],
    "additionalProperties": false
  },
  "申请详情": {
    "type": "object",
    "properties": {"申请": {"type": "string", "description": "申请 id，来自本次提问的返回或当前对象"}},
    "required": ["申请"],
    "additionalProperties": false
  },
  "申请的 PS": {
    "type": "object",
    "properties": {"申请": {"type": "string", "description": "申请 id，来自本次提问的返回或当前对象"}},
    "required": ["申请"],
    "additionalProperties": false
  },
  "PS 版本详情": {
    "type": "object",
    "properties": {"版本": {"type": "string", "description": "PS 版本 id，来自“申请的 PS”"}, "含正文": {"type": "boolean", "description": "可选，默认 false。只有回答需要稿件原文时填 true"}},
    "required": ["版本"],
    "additionalProperties": false
  },
  "工作台待办": {"type": "object", "properties": {}, "required": [], "additionalProperties": false}
}
```

- **名称查找**：页面搜索与“项目列表”使用同一个查询。
- **名称或 id**：给出名称且只对应一个对象时直接使用；对应多个时返回候选，由大模型请顾问选择。
- 每个查询的数据范围在查询入口登记，工具不另行判断权限。

### 4.2 返回字段

下列字段放在返回结构的“数据”中（第 5 节）。“对象”类型为 `{类型, id, 名称}`；取值类字段返回取值名称；没有值时为 `null`。

**项目列表**：每项

| 字段 | 类型 | 说明 |
|---|---|---|
| 项目 | 对象 |  |
| 英文名称 | 文本 |  |
| 学校、学院 | 文本 |  |
| 申请季 | 文本 | 最新一季，YYYY-MM |
| 最近截止日期 | 日期 | 最早一个还没截止的批次 |
| 批次已截止 | 是或否 | 该季各批次都已截止 |
| 待核对项数 | 整数 |  |

**项目详情**

| 字段 | 类型 | 说明 |
|---|---|---|
| 项目、学校 | 对象 |  |
| 申请季 | 文本 |  |
| 申请批次 | 列表 | 批次名称、开放日期、截止日期、结果公布日期、滚动录取、适用申请人 |
| 目录 | 列表 | 未指定内容时返回：各项名称、是否有内容 |
| 按分支 | 列表 | 每个分支一条：分支（没有分支时为 `null`）和所选内容 |

“按分支”中各项内容的字段：

| 内容 | 字段 |
|---|---|
| 入学条件 | 最低申请条件（成绩项、最低值）、全校一般入学要求、预修课、面试、非本地生限制 |
| 语言要求 | 语言成绩是否需要、语言要求、各考试（考试、最低分、成绩有效期、不接受的形式）、豁免条件 |
| 材料 | 材料要求、PS 以外的文书（名称、是否必交、写作要点、篇幅、文件格式、提交方式） |
| PS 要求 | 作答方式、写作要点、词数上限、每个回答的词数上限、字符数上限、长度要求确定程度、提交方式、附带要求 |
| 费用 | 学费、申请费、留位费、奖学金 |
| 项目概况 | 英文名称、项目代码、学制与修读方式、授课语言、学分、课程、特色与培养目标、就业方向、咨询邮箱 |

每项内容附“出处”（来源页面、来源范围、核实日期、核实方式）和“待核对原因”（没有时为 `null`）。

**学生详情**

| 字段 | 类型 | 说明 |
|---|---|---|
| 学生 | 对象 |  |
| 建档日期、学业状态、负责顾问 | 文本 |  |
| 背景事实 | 列表 | 按类别分组；每条含编号、内容、来源，成绩类另含成绩项、分值、考试日期 |
| 申请 | 列表 | 每条同“申请列表” |

**申请列表**：每项

| 字段 | 类型 | 说明 |
|---|---|---|
| 申请、学生、项目 | 对象 |  |
| 状态 | 文本 | 准备中、已递交、已放弃 |
| 目标批次 | 对象，含截止日期 | 未选定时为 `null` |
| 目标批次窗口 | 文本 | 业务事实的取值 |
| 剩余天数 | 整数 | 到目标批次截止日期；没有截止日期时为 `null`，已截止为负数 |
| 达标判断 | 文本 | 业务事实的取值 |
| 下一步 | 文本 | 与页面相同；没有时为 `null` |

指定“排序”时，列表按规则排列，另返回“排序结果”：已确定或未定义。未定义时写明原因，不给出顺序。

**申请详情**：包含“申请列表”的各项，另有

| 字段 | 类型 | 说明 |
|---|---|---|
| 所选分支 | 文本 |  |
| 未达标原因 | 文本 |  |
| 可选批次 | 列表 | 批次名称、开放日期、截止日期 |
| 材料清单 | 列表 | 材料、清单项类型、最终版本、客户确认日期 |
| 清单是否已发出 | 是或否 |  |
| 要求变化 | 列表 | 顾问尚未知悉的：要求项、原值、新值、日期 |
| 活动判断 | 列表 | 每个已上线、作用于申请的活动一条：活动编号、名称、判定、不满足的条件、命中的规则、需要补充 |

“判定”的取值：允许、提示、需要补充信息、转人工、拒绝。

**申请的 PS**

| 字段 | 类型 | 说明 |
|---|---|---|
| 申请 | 对象 |  |
| 版本 | 列表 | 新的在前。每条含版本（对象）、版本号、来源、语言、状态、词数、字符数、是否当前版本、学生核对确认、创建时间 |

**PS 版本详情**

| 字段 | 类型 | 说明 |
|---|---|---|
| 版本、申请 | 对象 |  |
| 版本号、来源、语言、状态 | 文本或整数 |  |
| 词数、字符数 | 整数 |  |
| 是否超长 | 文本 | 业务事实的取值，附依据：适用的上限和实际长度 |
| 各回答 | 列表 | 按要点分别作答时返回：序号、词数 |
| 正文 | 文本 | “含正文”为 true 时返回 |

**工作台待办**：按类别分组，每项

| 字段 | 类型 | 说明 |
|---|---|---|
| 类别 | 文本 | 例如项目要求待核对、待递交 |
| 对象 | 对象 | 待办所指的对象 |
| 说明 | 文本 | 需要处理的内容 |
| 发生时间 | 日期时间 |  |

## 5. 返回结构

### 5.1 统一结构

所有工具的返回使用同一结构：

```json
{
  "type": "object",
  "required": ["状态"],
  "additionalProperties": false,
  "properties": {
    "状态": {"type": "string", "description": "返回结果的类别", "enum": ["正常", "没有找到", "参数错误", "多个候选", "内容过长", "模型未定义", "功能未上线", "查询失败"]},
    "数据": {"type": "object", "description": "正常时返回，字段见各工具和查询"},
    "共": {"type": "integer", "description": "列表：符合条件的总数"},
    "已列出": {"type": "integer", "description": "列表：本次返回的条数"},
    "使用的条件": {"type": "object", "description": "没有找到或列表没有全部列出时返回"},
    "可用的筛选": {"type": "array", "items": {"type": "string"}, "description": "列表没有全部列出时返回"},
    "错误": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "参数": {"type": "string", "description": "出错的参数"},
          "原因": {"type": "string", "description": "错误原因"},
          "可选值": {"type": "array", "items": {"type": "string"}, "description": "可选的值"}
        },
        "required": ["参数", "原因"],
        "additionalProperties": false
      },
      "description": "参数错误时返回"
    },
    "候选": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "类型": {"type": "string", "description": "业务对象名称"},
          "id": {"type": "string", "description": "对象 id"},
          "名称": {"type": "string", "description": "对象名称"}
        },
        "required": ["类型", "id", "名称"],
        "additionalProperties": false
      },
      "description": "多个候选时返回"
    },
    "目录": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {"内容": {"type": "string", "description": "可以指定的内容"}, "字数": {"type": "integer"}},
        "required": ["内容", "字数"],
        "additionalProperties": false
      },
      "description": "内容过长时返回"
    },
    "说明": {"type": "string", "description": "一句话，说明原因或下一步"}
  }
}
```

### 5.2 各工具的“数据”

| 工具 | 字段 |
|---|---|
| `search_definition` | 精确匹配、相近的结果：各为列表，每条含编号、名称、类别 |
| `read_definition` | 编号、名称、类别、含义、内容、来源、相关元素（编号和名称）；业务活动另含已上线。不填编号时返回目录：价值流、业务能力及其边界 |
| `explore_relations` | 关系：列表，每条含编号、名称、类别、关系、方向 |
| `run_query` | 见 4.2；列表类查询放在“列表”中 |
| `filter_objects` | 列表：每条含对象、属性、业务事实；分组时为“分组”：每条含取值、数量 |
| `evaluate_assumption` | 编号、名称、结果类别（判定、事实、排序）、结果、不满足的条件、命中的规则、需要补充 |
| `offer_choices` | 已显示：条数 |
| `show_component` | 已显示：是或否；摘要：对象名称、条数、使用的筛选 |

- 使用业务名称和取值名称，不含数据库列名和页面专用字段。
- 下级内容直接返回，例如语言要求包含各考试的分数，不只返回 id。
- 剩余天数、下一步等派生内容由后端计算。
- 行内引用的路径从“数据”内开始，例如 `[[t2.按分支.1.语言要求.各考试.1.最低分]]`。

正常返回的示例（`run_query`，查询“项目详情”，内容“语言要求”；取值为虚构）：

```json
{
  "状态": "正常",
  "数据": {
    "项目": {"类型": "申请项目", "id": "p-001", "名称": "示例大学 · 文学硕士（传播）"},
    "申请季": "2027-09",
    "按分支": [
      {
        "分支": null,
        "语言要求": {
          "语言成绩是否需要": "需要语言成绩",
          "各考试": [{"考试": "雅思", "最低分": "6.5", "成绩有效期": "两年", "不接受的形式": null}],
          "豁免条件": null,
          "出处": {"来源页面": "https://example.edu/entry", "来源范围": "全校统一说明", "核实日期": "2026-12-01", "核实方式": "规则解析"},
          "待核对原因": null
        }
      }
    ]
  }
}
```

参数错误的示例：

```json
{"状态": "参数错误", "错误": [{"参数": "状态", "原因": "没有取值“进行中”", "可选值": ["准备中", "已递交", "已放弃"]}], "说明": "未执行查询"}
```

### 5.3 各种情况的处理

| 状态 | 返回 | 大模型的处理 |
|---|---|---|
| 没有找到 | “没有找到”和本次使用的条件 | 如实说明，或放宽条件再查 |
| 参数错误 | 出错的参数和可选值，不执行查询 | 按可选值改正 |
| 多个候选 | 候选对象 | 请顾问选择 |
| 正常，列表没有全部列出 | 前 20 条、总数和可用的筛选条件 | 缩小条件，或说明只列出一部分 |
| 内容过长 | 内容目录和各项长度，不返回截断的内容 | 指定需要的内容再查 |
| 没有找到（对象超出数据范围） | 与对象不存在时完全相同 | 同上，不透露对象存在 |
| 查询失败（故障、超时） | 失败说明 | 说明是故障，不能说成没有数据 |

- `search_definition` 没有精确命中时，将文字相近的元素单独列为“相近的结果”，并注明没有精确匹配。
- 模型中没有定义、功能尚未上线、业务数据中没有，三种情况分别返回，使回答能说明真实原因。

20 条为初定值，可在配置中调整。

## 6. 工具说明

工具说明是大模型选择工具的依据，按固定格式编写：

| 项 | 写法 |
|---|---|
| 做什么 | 一句话 |
| 什么时候用 | 对应的问题类型 |
| 什么时候改用其他工具 | 指明工具名称 |
| 返回什么 | 主要内容 |

各工具的说明见第 3 节。参数说明写明含义、格式和是否必填；取值固定的参数列出全部可选值。工具说明不包含业务规则，规则由工具从模型读取。

## 7. 测试

- 每个工具：传给大模型的参数结构与服务端校验使用同一份；返回符合第 5 节的结构。
- 每个查询：正常、没有找到、参数错误、超出数据范围。
- 错误的筛选值返回可选值，不返回未筛选的列表。
- 列表和详情超过上限时，返回总数或目录，内容不被截断。
- 故障与没有找到的返回不同。
- 逻辑工具的所需信息与查询参数一致，由合入检查核对。
- 假设判断缺少条件时列出需要补充的项，不读取业务数据。

## 8. 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 每个查询做成一个工具 | 工具随业务增加，工具说明变长，选择准确率下降 |
| 只提供条件查询 | 大模型要自行拼接多次查询，派生内容也要重复推算 |
| 查询目录不放入系统提示，全部经检索取得 | 每次提问增加若干次检索 |
| 过长的内容直接截断 | 大模型不知道内容不全，可能给出错误结论 |
| 让大模型编写 SQL | 数据范围和业务口径无法保证 |
