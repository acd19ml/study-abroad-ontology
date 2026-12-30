# 让 AI 先懂业务，再回答问题

**一个由本体驱动的留学申请顾问系统。** 业务规则只定义一次，页面、后端、AI 和测试共用同一份。

留学申请里到处是规则：PS 超过学校上限不能算合格，学生没确认的稿件不能定稿，材料没确认完不能记为已递交。这些规则如果散落在代码、提示词和人的记忆里，AI 就只能猜。

这个项目把它们写成一份机器可以执行的**本体**（项目中称“业务语义模型”），再用它驱动一个完整的业务系统。

## 效果演示

<!--
  演示视频放在这里。GitHub 不能直接播放仓库里的 mp4，做法：
  1. 在 GitHub 网页上编辑本文件，把视频拖进编辑框，GitHub 会上传并生成一个 https://github.com/user-attachments/assets/… 的地址；
  2. 用这个地址替换下面“演示视频制作中”那一行，地址单独占一行，前后各空一行。
  录制时只用测试环境的虚构学生。
-->

> 🎬 **演示视频制作中**：问 AI“这份申请现在能记为已递交吗？”，看它怎样查数据、对规则、给出依据。

看点：

- **答得有依据**：判断来自规则和当前数据，每一项都能展开看出处。
- **过程看得见**：查了什么、用了哪条规则，逐步显示。
- **守得住边界**：没有权限的数据查不到；查不到的内容直说，不靠猜。

## 一条规则，四处生效

业务上说：“材料没有定稿、清单没有全部确认的，不能记录已递交。”在模型里是这样写的（节选）：

```yaml
- id: act.apply.record_submitted
  name: 记录已递交
  executor: human                              # 由人执行
  acts_on: obj.apply.application               # 作用于“申请”
  pre_check: ["申请.待递交", "=", "是"]          # 前置条件，可以直接执行
  post:
    emits: [evt.apply.application_submitted]
```

不用再为页面、AI 和测试各写一遍：

| 谁在用 | 怎样用这条定义 |
|---|---|
| 后端 | 执行前求值，条件不满足就拒绝写入 |
| 页面 | 按钮置灰，并说明前置条件不满足 |
| AI | 回答“能不能递交”时，说出差哪个条件 |
| 测试 | 从模型自动展开场景，核对系统真的会拦住 |

业务规则变化时先改模型。模型和代码对不上，提交会被拦下。

## 和常见做法有什么不同

| | 提示词加文档检索 | 本项目 |
|---|---|---|
| 业务规则在哪 | 提示词、文档、代码各有一份 | 只有模型一份，经业务方确认 |
| 能不能做，谁来判断 | 大模型 | 规则程序；大模型负责理解问题和表达 |
| 回答的依据 | 相似的文字片段 | 具体的规则、对象和数据 |
| AI 能看到什么 | 常常要另做一套权限 | 与页面共用同一套权限和数据范围 |
| 换大模型 | 规则跟着提示词重调 | 规则和权限不受影响 |

## 已经能做什么

从录入学生到记录递交，覆盖完整流程：

- **项目知识库**：从学校官网整理授课型硕士项目的要求，保留出处，每月同步；说法冲突时交人核对。试用中已收录五所香港院校的 354 个项目。
- **学生背景**：粘贴聊天记录或上传成绩单，AI 提取成草稿，顾问逐条确认后才入库。
- **申请与材料清单**：跟踪批次、材料定稿和逐项确认，由系统算出是否可以递交。
- **PS 稿件**：管理版本、比较差异，按学校要求检查长度，记录学生确认。
- **问 AI**：用日常语言查询学生、申请和项目要求，回答附依据，也能直接显示业务卡片。
- **观测台**：复盘 AI 的每一步，对答错的回答留下反馈。

AI 起草和修改 PS 在下一个版本。

## 怎样运转

```mermaid
flowchart LR
  B[业务陈述] --> M[(业务语义模型<br>对象 · 活动 · 规则 · 事实)]
  M --> BE[后端<br>执行规则]
  M --> FE[页面<br>名称与说明]
  M --> AI[问 AI<br>理解与判断]
  M --> T[测试<br>自动展开]
  FE & AI --> BE --> DB[(业务数据)]
  AI -.使用中发现缺口.-> M
```

模型目前定义了 35 个业务对象、47 个业务活动、37 条规则和 43 种对象关系（2026 年 12 月）。

技术栈：Python（FastAPI、LangChain）、React、PostgreSQL、Redis；大模型使用 OpenAI 兼容接口，可以更换。

## 快速开始

需要 Docker、[uv](https://docs.astral.sh/uv/) 和 Node。下面用假模型启动，不需要密钥，也不产生费用：

```bash
docker compose up -d                              # PostgreSQL 和 Redis
export REDIS_URL=redis://127.0.0.1:63790/0
uv sync && (cd web && npm install)
scripts/account create demo consultant            # 建表并建登录账号，按提示输入密码（至少 12 位）
uv run python -m scripts.dev_ask_fake             # 后端，占用当前终端
```

另开一个终端启动页面，再打开 http://localhost:5173 ：

```bash
cd web && npm run dev
```

新库是空的，可以先建一名学生试用。假模型只会几句固定回答，用来看界面。

<details>
<summary>账号、测试环境和提交检查</summary>

```bash
scripts/account roles <登录名> consultant,operator  # 角色：consultant 顾问、operator 运营、supervisor 主管
scripts/env test start                             # 测试环境 http://localhost:5175；另有 stop、status
scripts/env test students                          # 录入虚构学生，已有的跳过
scripts/env test answers                           # 录入问 AI 与观测台的数据
scripts/env test account disable <登录名>           # 管理这个环境的账号
scripts/env production start                       # 生产环境的本机实例 http://localhost:5176
scripts/gate                                       # 提交前的全部测试与检查
```

测试环境和生产环境从本机导出的项目知识库建立，配置、账号和日志在 `var/env/<环境>/`，都不入库。两个环境的区别见[总架构](docs/design/architecture/overview.md)第 8 节。

</details>

## 深入了解

| 想知道 | 看 |
|---|---|
| 本体怎样设计、怎样被系统使用 | [语义模型架构](docs/design/architecture/semantic-model.md) |
| 模型长什么样 | [`model/`](model/README.md) |
| AI 怎样查询、判断和引用 | [agent 架构](docs/design/architecture/agent.md) |
| 系统由什么组成 | [总架构](docs/design/architecture/overview.md)、[设计文档目录](docs/design/README.md) |
| 产品要解决哪些问题 | [产品需求文档](docs/requirements/product-requirements-v0.1.md)、[业务术语表](GLOSSARY.md) |
| 这套方法怎样用到别的业务 | [实践标准（白皮书）](业务语义模型驱动的%20Agent%20友好开发实践标准.html)、[修订记录](docs/whitepaper/revisions.md) |
| 每个决定的来龙去脉 | [访谈与决定记录](docs/scenarios/first-scenario/questions.md)，较早的在[归档](docs/scenarios/first-scenario/questions-archive.md) |

## 当前状态

首个版本的功能已开发完成，正在用虚构学生试用；问 AI 的正式评测和上线部署还没有做。进度见[工单地图](.scratch/release1-delivery/map.md)。

这也是一次方法实践：先在一个真实的小业务里走通“用本体驱动开发”，再推广到更复杂的企业业务。
