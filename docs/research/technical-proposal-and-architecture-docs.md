# 技术提案与架构设计文档怎么写：一手模板调研与本项目差距

- 日期：2026-12-20
- 目的：用户认为现在的[技术提案（发布 1）](../design/proposal/technical-proposal-release1.md)和[架构设计（发布 1）](../design/architecture/overview.md)“都不够”。本文汇总标准、官方方法和大型开源项目的提案模板，说明这两类文档一般应包含什么，再逐节对照本项目的现状找出差距，最后给出适合本项目的两份模板骨架。对照基线是用户已确认的[软件工程基线](../whitepaper/software-engineering-baseline.md)（Q-175）和白皮书 10.3 第 1 步、第 9 步，10.7，附录 B.3、B.5、B.6。
- 性质：外部资料调研，不是本项目的事实源。文中标“推断”的是本文作者的判断，未经用户确认；标“未查证”的是没有在一手来源中找到依据的点。“发布 1 必须 / 可以简写 / 暂不需要”的分级也都是推断，供讨论。
- 读取方式说明：GitHub 上的模板（KEP、Rust RFC、PEP 1/PEP 12、Go proposal）从 `raw.githubusercontent.com` 的默认分支下载后直接阅读原文，以 2026-12-20 的版本为准；SEI 的两份 PDF 下载后提取文字阅读；iso-architecture.org 的 42010 概念模型页用 curl 取回后去标签阅读；arc42 各节用 curl 取回 `docs.arc42.org/section-N/` 后阅读；其余网页（C4、Nygard、adr.github.io、Kafka KIP、AWS、Azure、Google Cloud）经抓取工具读取，引文以原页面为准，个别措辞可能有轻微出入。

## 结论摘要

1. **技术提案**：各模板的共同核心是“摘要、动机、目标与非目标（含怎样判断达成）、方案、备选与放弃理由、缺点与风险、兼容与迁移、未决问题、状态与决定记录”；安全、测试计划、运维与回滚、成本只在部分模板中单列（PEP 有“安全影响”，KEP 有测试计划和生产就绪问卷，KIP 有测试计划和文档计划）。本项目提案已有前一半，缺的是**成功标准、安全与隐私、未决问题、运维与成本量级、修订记录**，而且 Q-193～Q-195 之后**内容已过时**（自建还是采用现成的 agent 运行时、文件解析兜底到看图大模型都没有回写提案）。
2. **架构设计**：42010 的核心是“利益相关者与关注点 → 按视点选视图 → 视图之间的对应 → 决策与理由”；arc42 把它落成 12 节，其中构建块视图写明“必须有”；C4 认为系统上下文图和容器图对所有团队都推荐，组件图和代码图不推荐。本项目架构设计写清了**边界、系统结构草图和关键决定**，但缺**质量目标与质量场景、上下文（外部系统）、组件职责表、运行时场景、部署视图、横切概念（认证、密钥、错误与重试、备份）、风险**，还缺白皮书 B.5 要求的 **BA-L1 元素对应**。
3. **最需要补的五处**（推断）：上下文与外部系统清单、运行时场景（3～5 个，含失败场景）、部署视图、横切概念、质量目标与场景；其余可以简写或引用已有文档。
4. **与基线和白皮书的冲突**：基线第 1 节说架构设计包含“横切约束（安全、扩展、性能）”，白皮书 B.5 模板没有这一项，现有架构设计跟着 B.5 也没写；B.3 的提案模板没有安全、未决问题、验证计划；B.5 没有运行时视图、上下文、质量场景、风险。这些是白皮书的缺口，可以记入 `revisions.md` 候选（本文不改）。
5. **分层不变**：开源项目的提案常把方向和规格写在一份文档里（PEP 的 Specification、KEP 的 Design Details），本项目基线按层拆成三份，这是有意的差异，不需要照搬；Go 的“先提 issue，只有被要求时才写设计文档”与基线第 4 节“按改动大小走几层”一致。

## 来源

| 编号 | 来源 | 链接 | 读取情况 |
|---|---|---|---|
| S1 | ISO/IEC/IEEE 42010 网站：Conceptual Model（含 2022 第二版的变化与 2011 第一版的核心概念） | [iso-architecture.org/ieee-1471/cm/](http://www.iso-architecture.org/ieee-1471/cm/) | 已读（标准的配套网站，不是标准正文） |
| S2 | Paul Clements, *Comparing the SEI's Views and Beyond Approach for Documenting Software Architectures with ANSI-IEEE 1471-2000*, CMU/SEI-2005-TN-017 | [PDF](https://www.sei.cmu.edu/documents/2072/2005_004_001_14498.pdf) | 已读（含 V&B 视图模板、“视图之外”模板，以及 1471 对架构描述的强制要求） |
| S3 | SEI, *Views and Beyond: The SEI Approach to Architecture Documentation*（2018 宣传页） | [页面](https://www.sei.cmu.edu/library/views-and-beyond-the-sei-approach-for-architecture-documentation/)；[PDF](https://www.sei.cmu.edu/documents/2546/2018_010_001_513864.pdf) | 已读 |
| S4 | arc42 官方文档，12 节 | [docs.arc42.org/home](https://docs.arc42.org/home/)；各节 `https://docs.arc42.org/section-1/` 至 `section-12/` | 已读（12 节全文） |
| S5 | C4 model 官方站 | [c4model.com](https://c4model.com/)；[diagrams](https://c4model.com/diagrams)；[system-context](https://c4model.com/diagrams/system-context)、[container](https://c4model.com/diagrams/container)、[component](https://c4model.com/diagrams/component)、[code](https://c4model.com/diagrams/code)、[dynamic](https://c4model.com/diagrams/dynamic)、[deployment](https://c4model.com/diagrams/deployment) | 已读 |
| S6 | Michael Nygard, *Documenting Architecture Decisions*（2011） | [cognitect.com](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions) | 已读（ADR 的原始出处） |
| S7 | adr.github.io | [adr.github.io](https://adr.github.io/) | 已读 |
| S8 | Kubernetes KEP 模板 | [keps/NNNN-kep-template/README.md](https://github.com/kubernetes/enhancements/blob/master/keps/NNNN-kep-template/README.md)；[kep.yaml](https://github.com/kubernetes/enhancements/blob/master/keps/NNNN-kep-template/kep.yaml) | 已读 |
| S9 | Rust RFC 模板 | [0000-template.md](https://github.com/rust-lang/rfcs/blob/master/0000-template.md) | 已读 |
| S10 | Python PEP 1（“What belongs in a successful PEP?”）与 PEP 12 模板 | [pep-0001.rst](https://github.com/python/peps/blob/main/peps/pep-0001.rst)（[peps.python.org/pep-0001](https://peps.python.org/pep-0001/)）；[pep-0012/pep-NNNN.rst](https://github.com/python/peps/blob/main/peps/pep-0012/pep-NNNN.rst) | 已读 |
| S11 | Go 提案流程与设计文档模板 | [golang/proposal README](https://github.com/golang/proposal/blob/master/README.md)；[design/TEMPLATE.md](https://github.com/golang/proposal/blob/master/design/TEMPLATE.md) | 已读 |
| S12 | Apache Kafka KIP 模板 | [KIP-Template](https://cwiki.apache.org/confluence/display/KAFKA/KIP-Template) | 已读 |
| S13 | AWS Well-Architected Framework：The review process（2025-02-25 版，页面标注“仅供历史参考”） | [docs.aws.amazon.com](https://docs.aws.amazon.com/wellarchitected/2025-02-25/framework/the-review-process.html) | 已读 |
| S14 | AWS Prescriptive Guidance：Architectural decision record process | [docs.aws.amazon.com](https://docs.aws.amazon.com/prescriptive-guidance/latest/architectural-decision-records/adr-process.html) | 已读 |
| S15 | Azure Well-Architected Framework：Maintain an architecture decision record | [learn.microsoft.com](https://learn.microsoft.com/en-us/azure/well-architected/architect-role/architecture-decision-record) | 已读 |
| S16 | Google Cloud Well-Architected Framework：System design（“Document your architecture”） | [docs.cloud.google.com](https://docs.cloud.google.com/architecture/framework/system-design) | 已读（只取文档相关段落） |

**未能访问或未采用的来源**

- ISO/IEC/IEEE 42010:2022 正文：付费标准；`iso.org/standard/74393.html` 和 `standards.ieee.org` 返回 403，没有读到官方摘要。42010 部分以 S1（配套网站）和 S2（SEI 对 1471 强制要求的转述）为准，不引用标准条文。`iso-architecture.org/42010/cm/` 超时，改读同站 `ieee-1471/cm/` 路径，该页已包含 2022 版的说明。
- SEI 的 *Documenting Software Architectures: Views and Beyond*（第 2 版，书）和 V&B Word 模板（`.dot`）：没有读取。V&B 部分以 S2、S3 为准。
- AWS Well-Architected 最新版的 review process 页（`/latest/framework/the-review-process.html`）返回 404，改用 2025-02-25 历史版本（S13）。
- arc42 关于“哪些节可省略”的统一说明：在 FAQ 中没有找到，**未查证**。本文只引用各节页面自己的说法（如第 5 节“必须有”、第 8 节“只挑最需要的主题”）。
- Google 内部的设计文档（design doc）写法：只有个人博客等二手来源，**仅二手来源，未采用**。
- MADR、Y-statement 等 ADR 模板：adr.github.io 只提到名字（S7），没有展开阅读。

---

## 1. 技术提案应包含什么

### 1.1 各模板的章节对照

表中“—”表示该模板没有单列这一节。

| 章节 | KEP（S8） | Rust RFC（S9） | PEP（S10） | Go 设计文档（S11） | Kafka KIP（S12） | 白皮书 B.3 |
|---|---|---|---|---|---|---|
| 摘要 | Summary | Summary | Abstract（约 200 词） | Abstract | — | — |
| 动机 / 问题 | Motivation | Motivation（“最重要的一节之一”） | Motivation（动机不足可被拒） | Background | Motivation | 动机 |
| 目标与非目标 | Goals（“How will we know that this has succeeded?”）/ Non-Goals | — | — | — | — | 目标与非目标 |
| 使用视角 | User Stories（可选） | Guide-level explanation | How to Teach This | — | — | 定位、首发故事 |
| 方案 | Proposal + Design Details | Reference-level explanation | Specification | Proposal | Proposed Changes + Public Interfaces | 方向 |
| 理由与备选 | Alternatives | Rationale and alternatives | Rationale + Rejected Ideas | Rationale | Rejected Alternatives | 备选方案及放弃理由 |
| 缺点 / 风险 | Risks and Mitigations + Drawbacks | Drawbacks | — | — | — | 代价与风险 |
| 兼容与迁移 | Upgrade / Downgrade Strategy、Version Skew Strategy | —（使用视角中提迁移指引） | Backwards Compatibility（不充分可直接拒） | Compatibility | Compatibility, Deprecation, and Migration Plan | 兼容性 |
| 安全 | 在 Risks 中问“How will security be reviewed, and by whom?” | — | Security Implications | — | — | —（数据边界写在方向中） |
| 测试与验证 | Test Plan、Graduation Criteria | — | Reference Implementation（须含测试代码） | — | Test Plan | 引用验收问题 |
| 运维、可观测、回滚 | Production Readiness Review 问卷：启用与回滚、发布与回滚计划、监控要求（SLO/SLI）、依赖、可扩展性、故障排查 | — | — | — | — | — |
| 成本与资源 | Scalability（资源用量）、Infrastructure Needed | — | — | — | — | — |
| 实施计划 | Implementation History（里程碑） | — | Reference Implementation | Implementation（步骤、谁做、何时） | — | — |
| 文档 | — | — | How to Teach This | — | Documentation Plan | — |
| 先例 | — | Prior art | Rationale 中的相关工作 | — | — | — |
| 未决问题 | 用 `<<[UNRESOLVED]>>` 标出争议段落 | Unresolved questions | Open Issues | Open issues | — | — |
| 未来可能 | — | Future possibilities | — | — | — | — |
| 状态与评审人 | kep.yaml：status、reviewers、approvers | — | Preamble 中的 Status | 讨论 issue 链接 | Status | 状态 |
| 共识与反对意见 | approvers 签字 | — | Rationale 中“evidence of consensus”和“important objections” | 提案评审会：accept / decline | — | 共识 |
| 修订记录 | Implementation History | — | Change History | Last updated | — | — |

### 1.2 共同核心与可选部分

- **所有模板都有的**：动机（或背景）、方案、理由与备选。PEP 1 明确说 Rejected Ideas 用来“preventing people from bringing up the same rejected idea again”（S10）；KEP 的 Alternatives 要求写到“enough information to express the idea and why it was not acceptable”（S8）。
- **多数模板有的**：摘要、缺点或风险、兼容与迁移、未决问题、状态。Rust RFC 单列 Drawbacks：“Why should we *not* do this?”（S9）；KEP 同样问“Why should this KEP _not_ be implemented?”（S8）。
- **目标要可判断**：只有 KEP 单列目标与非目标，并要求回答“How will we know that this has succeeded?”（S8）。本项目基线已采纳“目标与非目标”，但没有要求写判断标准。
- **按风险加的节**：安全（PEP）、测试计划（KEP、KIP）、生产就绪（KEP 的 PRR 问卷）、成本与基础设施（KEP）。KEP 注明 Test Plan“Not required until targeted at a release”（S8），即这些节可以随成熟度补。
- **轻重按改动大小**：Go 流程先提一个简短 issue，讨论后三种结果“Accept / decline / ask for a design doc”，只有被要求时才写设计文档（S11）。KEP 主张“Merge early and iterate”，先写 Summary 和 Motivation（S8）。这与基线第 4 节“小改动强行走全套是过度工程”一致。

### 1.3 与架构设计、ADR 的分工

- **开源提案常把方向和规格放在一份文档**：PEP 的 Specification 要“detailed enough to allow competing, interoperable implementations”（S10）；KEP 的 Design Details“may include API specs”（S8）；KEP 的 Proposal 节则说明“should not include things like API designs or implementation”，细节放 Design Details。也就是说，开源模板在一份文档里分节区分“做什么”和“具体怎么做”。
- **本项目基线按层拆成三份**（技术提案、架构设计、实现设计），对应上面的“动机、目标、备选、代价”留在提案，“方案”中的组件与部署进架构设计，接口与字段进实现设计。推断：这是有意的差异，适合本项目“方向一次定、结构和落地按发布迭代”的节奏，不需要改。
- **ADR 记单个决定，不是设计文档**：Nygard 的 ADR 只有 Title、Context、Decision、Status、Consequences，全文“one or two pages long”，只记影响“the structure, non-functional characteristics, dependencies, interfaces, or construction techniques”的决定（S6）。Azure 要求“Avoid making decision records design guides”，更多论证放在链接的文档中（S15）。AWS 和 Azure 都要求已采纳的 ADR 不再修改，决定变了就写新 ADR 取代旧的（S14、S15）。
- **提案与 ADR 的关系**：提案是一组方向的论证和共识，ADR 是从中抽出的、难回退的单个决定。白皮书 B.3 和本项目 ADR 0004 已按此处理（ADR 写“理由、备选和代价见提案”）。

---

## 2. 架构设计应包含什么

### 2.1 概念框架

- **42010**：架构描述是表达架构的工作产品，可以是文档、模型集或模型库，格式不限（S1）。核心概念链是：利益相关者有关注点（concern）；视点（viewpoint）为一组关注点规定建视图的约定；视图（view）按视点从一个或多个利益相关者的角度表达架构；对应关系（correspondence）表达元素之间的组合、细化、一致、追溯、依赖等关系；架构决策关联关注点和元素，架构理由（rationale）记录决定的解释和没有选的备选（S1）。2022 第二版把对象从“System of Interest”推广为“Entity of Interest”，新增“Stakeholder Perspectives”用来分组关注点、“Architecture Aspects”用来细化关注点到视图的追溯（S1）。
- **1471 的强制内容**（SEI 转述）：标识与概览（日期、状态、修订历史、范围、系统上下文、术语、参考）；利益相关者及其关注点（至少包括用户、采购方、开发者、维护者）；视点定义；视图；视图之间的一致性，并记录已知的不一致；理由，最好附上备选（S2）。
- **SEI Views and Beyond**：“documenting a software architecture involves documenting the relevant views and then documenting the information that applies to more than one view”；先按预期用途选视图（S3）。视图分三类：模块视图（代码单元）、组件与连接件视图（运行时元素）、分配视图（与硬件、团队等非软件结构的关系）（S2）。选视图分三步：列出“利益相关者 × 视图”表并标每格需要的深度（无、概览、详细）→ 合并 → 排优先级（S2）。每个视图按七部分写：主表示（图须附图例）、元素目录（含接口）、上下文图、可变性指南、理由、其他（S2）。视图之外的信息按“怎样组织、是什么、为什么”写七节：文档路线图、视图模板、系统概述、视图之间的对应、目录、术语、跨视图理由（S2）。
- **C4**：四层图是系统上下文、容器、组件、代码，另有系统全景、动态、部署三种补充图（S5）。“you don't need to use all 4 levels of diagram; only those that add value”（S5）。系统上下文图“recommended for all software development teams”，容器图同样推荐；组件图“only create component diagrams if you feel they add value”；代码图不推荐，IDE 可以按需生成；动态图“sparingly”使用；部署图推荐，每个环境一张（S5）。C4 的“容器”指“an application or a data store”（S5）。
- **arc42**：把上面的思想落成 12 节（S4），见下一节。
- **云厂商框架**：Google Cloud 要求文档“written with your use cases in mind, to provide context for the design decisions”，并保留变更历史（S16）。AWS 主张在设计早期评审以避开难以回退的“one-way doors”，上线前再评审一次；评审是“a conversation and not an audit”，产出一份按业务排序的问题清单（S13）。

### 2.2 各项内容、作用与最低要求

| 项 | 作用 | 最低要求 | 出处 |
|---|---|---|---|
| 文档信息与路线图 | 读者知道这份文档讲什么、怎么读、当前状态 | 状态、日期、范围、修订历史；说明每节回答谁的什么问题 | 1471 强制内容（S2）；V&B 文档路线图（S2）；Google Cloud 变更历史（S16） |
| 利益相关者与关注点 | 决定写哪些视图、写多深 | 一张表：谁、关心什么、需要哪些节 | 42010（S1）；arc42 1.3（S4）；V&B 选视图第 1 步（S2） |
| 质量目标 | 驱动根本性的架构决定 | 最重要的 3 个（最多 5 个）质量目标，配具体场景，按优先级排；“avoid buzzwords”；不要和项目目标混为一谈 | arc42 1.2（S4） |
| 约束 | 说清哪里没有设计自由 | 技术、组织、约定三类约束的简表及后果 | arc42 2（S4） |
| 上下文与范围 | 划清系统边界和全部外部接口 | 业务上下文（伙伴、输入、输出）和技术上下文（通道、协议）；一张上下文图或表 | arc42 3（S4）；C4 系统上下文图（S5）；V&B 上下文图（S2） |
| 解决策略 | 一页说清根本决定及其理由 | 技术选择、顶层分解、怎样达成关键质量目标；可用“质量目标 → 场景 → 方案 → 详见”表；尽量短 | arc42 4（S4） |
| 构建块视图 | 静态分解与依赖 | arc42 称“mandatory for every architecture documentation”；第 1 层白盒：总图、分解理由、每个构建块的黑盒说明（职责、接口） | arc42 5（S4）；C4 容器图（S5）；V&B 模块视图、元素目录（S2） |
| 运行时视图 | 构建块在运行时怎样协作 | 少量有架构意义的场景：重要用例、关键外部接口、启动与停止、错误与异常；“document a representative selection”；场景中的每一步都对应到已有构建块 | arc42 6（S4）；C4 动态图（S5）；V&B 组件与连接件视图（S2） |
| 部署视图 | 软件放在哪些基础设施上 | 基础设施元素与构建块的映射；记录所有相关环境（开发、测试、生产） | arc42 7（S4）；C4 部署图（S5）；V&B 分配视图（S2） |
| 横切概念 | 保证概念一致性，避免在各组件处重复 | 只挑最需要的主题，各占一个小节；“DO NOT ATTEMPT to cover all of the topics”；常见如日志、认证、持久化、错误处理 | arc42 8（S4） |
| 架构决策 | 让人能追溯为什么 | 重要、昂贵、有风险或有争议的决定及理由；可用 ADR，本节列出或链接 | arc42 9（S4）；42010 决策与理由（S1）；Nygard（S6） |
| 质量需求与质量场景 | 把质量需求变成可判定的验收条件 | 概览表；具体、可度量的场景：使用场景（刺激 → 响应 → 度量）和变更场景（改动 → 工作量或时长） | arc42 10（S4） |
| 风险与技术债 | 让管理者和后续开发知道已知问题 | 按优先级列风险或技术债，附缓解措施 | arc42 11（S4）；AWS 高风险问题清单（S13） |
| 术语 | 统一用词 | 指向项目术语表即可 | arc42 12（S4）；V&B 术语（S2） |
| 视图之间的对应 | 把各视图连成一体 | 元素在不同视图中的对应表；记录已知不一致 | 42010 对应关系（S1）；V&B 视图之间的对应（S2）；1471 一致性要求（S2） |

---

## 3. 对照本项目

分级口径（推断）：

- **发布 1 必须**：缺了它，实现时会争论上一层的问题，或者某个已确认的约束（数据不出境、AI 受限、可复盘）在实现中没有落点。
- **可以简写**：写一句话、一张小表，或者链接到已有文档。
- **暂不需要**：单人顾问、单租户、单台服务器下没有对象，等迁移到企业时再写。

### 3.1 技术提案

| 章节 | 来源模板 | 本项目现状 | 差距 | 建议 |
|---|---|---|---|---|
| 状态、评审人、修订记录 | KEP kep.yaml；PEP Preamble、Change History | 有状态和批准日期 | 没有修订记录；Q-193～Q-195 之后的变化没有体现 | **发布 1 必须**（简写）：加“修订记录”一节，每次修订写日期、改了什么、依据的 Q 编号 |
| 摘要 | KEP、Rust、PEP、Go | 无 | 读者要读完全文才知道结论 | 可以简写：3～5 行，列出方向结论 |
| 动机 | 全部 | 有 | — | 保持 |
| 定位 | B.3 | 有 | — | 保持 |
| 目标与非目标 | KEP | 有四行对照表 | 目标没有判断达成的标准 | **发布 1 必须**（简写）：每条目标配一句怎样判断，如“规则只有一套实现：仓库中只有一个求值器”“学生资料只在自己的服务器上：外发请求只到境内大模型 API 和学校官网”；整体成功标准引用 PRD 第 8 节发布验收条件 |
| 方向 | B.3；10.3 第 1 步 | 有六条 | **已过时**：10.3 第 1 步要求回答“自建还是采用现成”，agent 运行时选用 LangChain 是在架构步做的（ADR 0006），提案没有；第 6 条写“PDF、docx 解析用解析库”，Q-193 的兜底链加入了 OCR 和能看图的大模型，提案没有；ADR 0005 的“两个进程”只影响结构，不必进提案 | **发布 1 必须**：按基线第 5 节“架构假设不成立：修改技术提案”，把 agent 运行时“采用现成库、包在自己的接口后面”和文件解析兜底链的方向写回提案，“由此产生的 ADR”补 0006 |
| 备选与放弃理由 | 全部 | 有五行 | 缺 agent 运行时的备选（DeepSeek Harness、Deep Agents、自写循环） | 可以简写：加一行，理由链接到 ADR 0006 和 [agent 运行时框架调研](agent-runtime-frameworks.md) |
| 代价与风险 | KEP、Rust、B.3 | 有四条 | 只有风险，没有缓解措施；缺新依赖的风险（`langchain` 带入 `langsmith` 包） | 可以简写：每条风险后面加一句缓解措施 |
| 安全与隐私 | PEP Security Implications；KEP Risks | 只在方向第 2 条写了数据边界 | 缺四处（推断）：①服务器在公网上，访问控制的方向（单用户也要登录）；②PRD NFR-06“密码明文保存”在服务器上的存放和可见范围；③扫描件和照片发给看图大模型时，“发送前去掉身份证号等标识”对图像怎样做，没有说法；④大模型 API 密钥的保管 | **发布 1 必须**：单列一节，只写原则和边界，做法留给架构设计的横切概念 |
| 兼容与迁移 | PEP、Go、KIP、KEP | 有 | — | 保持 |
| 运维与成本 | KEP PRR、Scalability、Infrastructure Needed | 风险里一句“云服务器有运维和费用” | 没有量级：服务器规格、大模型每月费用上限、备份原则 | 可以简写：写量级和上限，不写型号 |
| 验证计划 | KEP Test Plan；KIP Test Plan；PEP Reference Implementation | “引用”中提到金标在第 5 步编写 | 没有说明怎样验证方向成立（如探针已验证流式和多轮工具调用；模型按金标比较后选定；各校解析规则的覆盖情况） | 可以简写：列出方向假设和验证方式，已验证的注明 Q 编号 |
| 实施计划 | Go Implementation；KEP 里程碑 | 无 | 发布计划在 PRD 中 | 暂不需要：引用 PRD 发布计划即可 |
| 未决问题 | Rust、PEP、Go、KEP | 无 | 已知未决的有：OCR 引擎、各任务所用大模型、运行记录保存期限与脱敏、OQ-32 官网页面的维护 | **发布 1 必须**：单列，每条写由谁、在哪一步定 |
| 先例 | Rust Prior art | 无 | — | 暂不需要 |
| 未来可能 | Rust Future possibilities | 定位中一句“以后迁到多团队企业时，在本方向上扩展” | — | 暂不需要单列 |
| 共识 | PEP；B.3 | 有 | — | 保持 |
| 由此产生的 ADR | B.3 | 只列 0004 | 0006 属方向层决定 | 补 0006；0005 属结构层，不列 |

### 3.2 架构设计

| 章节 | 来源模板 | 本项目现状 | 差距 | 建议 |
|---|---|---|---|---|
| 文档信息与路线图 | 1471；V&B 路线图 | 有状态、层级说明 | 没有修订历史；没有说明各节回答什么 | 可以简写 |
| 利益相关者与关注点 | 42010；arc42 1.3；V&B | 无（第 2 节“角色视图”讲的是系统用户角色，不是文档读者） | 不知道这份文档为谁写。推断：读者至少有用户本人（批准结构、人机边界）、实现者（编码 agent，按文档写代码）、运营者（看观测台、排查）、将来做企业迁移的人 | **发布 1 必须**（简写）：一张“读者 × 关心什么 × 看哪几节”的小表 |
| 质量目标 | arc42 1.2 | 无；相关的非功能需求散在 PRD（NFR-02 可追溯、NFR-04 AI 受限、NFR-07 数据不出境）、提案（模型可替换）、第 6 节（可复盘） | 架构的取舍没有对照的目标 | **发布 1 必须**：3～5 条，按优先级排，每条引用 NFR 编号 |
| 约束 | arc42 2 | 散在提案和 ADR 0004 | — | 可以简写：列出并链接，不重抄 |
| 上下文与范围 | arc42 3；C4 系统上下文图 | 第 2 节的图只画了浏览器、服务和数据库 | 外部系统没有列全：境内大模型 API、学校官网（香港、英国）、OCR（本地还是云服务未定；如果是云服务，同样受数据不出境约束）。每个外部接口传什么数据、出不出境，没有写 | **发布 1 必须**：上下文图加外部伙伴表（伙伴、输入、输出、是否含学生资料、是否在境内） |
| 解决策略 | arc42 4 | 第 1 节四类边界和第 2 节的要点实际承担了这一角色 | 没有“质量目标 → 方案”的对应 | 可以简写：一张表 |
| 构建块视图 | arc42 5（必须有）；C4 容器图 | 第 2 节 ASCII 图，列出两个进程和主要部件 | 缺元素目录：每个部件的职责、拥有的数据、对外接口。语义服务、上下文组装组件、投影生成、解析兜底链、定时调度在图中位置不清或没出现；投影在哪里生成（发布流水线还是服务内）没写 | **发布 1 必须**：部件职责表（部件、职责、读写的数据、被谁调用）。模块划分按基线等数据表初版之后再写回，现在留占位 |
| 运行时视图 | arc42 6；C4 动态图 | 无（第 3 节入口顺序和第 5 节兜底链是文字片段） | 关键协作没有成场景：上传文件 → 任务表 → 解析兜底 → 页面刷新；问 AI 一轮（工具调用、流式、写运行记录）；提取背景事实 → 草稿 → 顾问确认 → 入口写入；每月同步 → 对不上的项标待核对；失败场景（大模型超时、后台进程重启时正在执行的任务） | **发布 1 必须**：3～5 个场景，每个用编号步骤或时序图，每一步对应到构建块 |
| 部署视图 | arc42 7；C4 部署图 | 一句“一台境内云服务器，单租户，浏览器访问” | 两个进程怎样托管和重启、对外入口与 HTTPS、PostgreSQL 与原始文件放在哪里、投影随代码怎样部署、出网访问范围、本地开发环境与生产的差异 | **发布 1 必须**：一张部署图加每个环境一张表 |
| 横切概念 | arc42 8；基线第 1 节“横切约束” | 有控制层与入口（第 2、3 节）、运行记录（第 6 节） | 缺（推断）：认证与会话；密钥（大模型 API 密钥）；NFR-06 明文密码的存放与可见范围；去标识在哪个部件做、图像怎样处理；任务的错误处理、重试、超时和幂等；应用日志与运行记录的分工；配置（“阈值写在配置中”，配置在哪里、怎样变更）；备份与恢复；运行记录保存期限（已列为待定） | **发布 1 必须**：认证、密钥与敏感数据、错误与重试、备份四项；其余**可以简写** |
| 架构决策 | arc42 9；Nygard | 层级说明处链接 ADR 0004～0006 | 没有决定索引；Q-193～Q-196 中没进 ADR 的结构决定（如官网同步不兜底到大模型）分散在正文 | 可以简写：一张决定索引表（决定、出处、ADR 或 Q 编号） |
| 质量需求与质量场景 | arc42 10 | 无 | 推断的候选：官网改版时规则对不上，该项标待核对，静默出错为 0；换一个任务的大模型只改配置；任意一轮问 AI 能从运行记录复盘 AI 读到了什么；AI 写入都经业务活动入口，“无旁路写入”检查通过 | **发布 1 必须**：4～6 个场景，写成“刺激 → 响应 → 度量”，与第 8 节本地检查清单对应 |
| 风险与技术债 | arc42 11；AWS 高风险问题 | 无（提案中有方向层风险） | 推断的候选：单台服务器单点；学校官网反爬或访问不稳；OCR 和模型未定；任务表轮询的延迟；LangChain 升级的破坏性变更；投影版本与代码版本不一致 | **发布 1 必须**（简写）：一张表，附缓解措施 |
| 术语 | arc42 12 | 无链接 | — | 可以简写：链接根目录 `GLOSSARY.md` |
| 视图之间的对应 / BA-L1 对应 | 42010 对应关系；V&B；白皮书 B.5、10.3 第 9 步 | 写了“底稿：BA-L1、BA-L2”，没有引用元素 ID | 白皮书 10.3 第 9 步要求“架构设计引用 BA-L1 元素 ID（附录 B.5）”；B.5 要求“服务与上下文的对应”。推断：这正是 42010 所说的“对应关系”，是本项目特有、外部模板没有的价值 | **发布 1 必须**：一张表，业务活动 ID → 执行等级 → 承载部件（入口、后台任务、问 AI 工具）→ 扩展点 |
| 一致性（事务边界） | B.5 | ADR 0005 理由中提到“事务内写业务数据和登记任务” | 正文没写事务边界与 BA-L1 一致性边界的对应 | 可以简写：模块划分时一起写；现在先写任务登记与业务写入同一事务 |
| 跨仓库、跨产品的通信 | B.5 | 无 | 单产品 | 暂不需要 |
| 作用域（共享、机构） | B.5 | 单租户 | — | 暂不需要，注明“发布 1 单租户，见 OQ-20” |
| 待确认 | B.5 | 第 5 节末尾一句“待定” | 分散 | 可以简写：集中成一节 |

**层级错位**（推断，按基线第 6 节“看用语和关注点”判断）：

- 第 6 节逐项列出运行记录的字段（运行 ID、时间、模型版本……），是实现设计层的内容；架构设计只需写“运行记录是观测台和反馈的唯一来源，存在项目数据库，挂模型版本，只用 ID”。
- 第 4 节写明环境变量名（`LANGSMITH_TRACING`、`LANGSMITH_GATEWAY`），属于部署配置细节，放在部署视图或实现设计更合适；ADR 0006 已记录。
- 第 8 节本地检查清单是工程约定（ADR 0003 第 3 节）的展开，可以移到实现设计，或在架构设计中保留为质量场景的验证方式。
- 第 3 节入口的步骤顺序属于横切概念（每个业务活动都一样），留在架构设计合理。

### 3.3 ADR

| 项 | 来源 | 本项目现状 | 建议 |
|---|---|---|---|
| 结构（背景、决定、后果） | Nygard（S6）；AWS（S14）；B.3 | 0004 有决定、影响；0005 有决定、理由、影响；0006 有决定、理由、影响 | 保持 |
| 备选及放弃理由 | Azure“Options considered”（S15）；B.3 | 0004 指向提案；0006 在理由中写了；**0005 没写**（消息队列、继续用 SQLite） | 可以简写：0005 补备选（按 AWS、Azure 的做法，已采纳的 ADR 不改，补充可写新 ADR 或由用户决定是否例外） |
| 状态与取代 | Nygard；AWS；Azure | B.3 的 ADR 状态只有“提议 / 已采纳 / 已废弃” | 加“已被取代（由 ADR-x）”；Azure 建议记录决定的把握程度（confidence level），可选 |

### 3.4 与软件工程基线、白皮书的冲突或缺口

以下是本文发现的不一致，供用户判断是否记入 [`revisions.md`](../whitepaper/revisions.md)；本文不改这些文件。

1. **基线第 1 节与白皮书 B.5 不一致**：基线说架构设计包含“横切约束（安全、扩展、性能）”，B.5 模板没有横切或质量一项。现有架构设计按 B.5 写，于是没有横切概念和质量目标。外部依据：arc42 第 8 节、第 10 节（S4）。
2. **白皮书 B.5 缺运行时视图、上下文（外部系统）、质量场景、风险**：B.5 只有“系统结构：部署单元与主要组件、协作与数据流、部署形态”，“协作与数据流”没有要求写成场景，也没有外部接口清单。外部依据：arc42 第 3、6、10、11 节（S4），C4 系统上下文图对所有团队推荐（S5）。
3. **白皮书 B.3 和基线第 8 节“技术提案的最小必要内容”**：B.3 说“一两页即可”，章节中没有安全与隐私、未决问题、验证方式、修订记录。外部模板中，未决问题出现在 Rust、PEP、Go、KEP 四个模板中，安全出现在 PEP、KEP 中（第 1.1 节）。推断：可以把“未决问题”“安全与隐私（含数据边界）”“修订记录”列为最小必要内容的候选，用来回答基线第 8 节的开放问题。
4. **流程缺口：方向层决定在架构步做出后没有回写提案**：白皮书 10.3 第 1 步把“自建还是采用现成”列为技术提案回答的问题，基线第 5 节要求架构假设变化时回到提案；ADR 0006 的 agent 运行时决定和 Q-193 的文件解析兜底链都没有回到提案（见第 3.1 节“方向”一行）。这不是模板问题，是执行问题。
5. **B.3 的 ADR 状态缺“已被取代”**：提案模板有“已被取代”，ADR 模板只有“已废弃”。Nygard、AWS、Azure 都用 superseded 并链接新记录（S6、S14、S15）。
6. **分层与开源模板的差异不是冲突**：PEP、KEP 在一份文档里写方向加规格，本项目按层分三份（第 1.3 节）；Go 只在被要求时才写设计文档，与基线第 4 节一致。保持基线。
7. **范围外但相关**：[实现设计（草稿）](../design/implementation/conventions.md)第 4 节仍写 Go 的 oapi-codegen、sqlc 和“规则在 Python 和 Go 两边都要通过”，与 ADR 0004 冲突；第 1 节“运行记录表（架构设计第 3 节）”的节号已不对（现为第 6 节）。

---

## 4. 建议的模板（适配本项目）

两份模板都在白皮书 B.3、B.5 的基础上补外部模板的共同项，每节后面一句写法说明。标“可选”的节在发布 1 可以省略或一句话带过。

### 4.1 技术提案模板

```markdown
# 技术提案：<发布或方向>

- 状态：提议 / 已批准 / 已否决 / 已被取代（由 <提案>）
- 批准：<日期、批准人、Q 编号>
- 层级：只写方向和约束，不写组件、接口、字段

## 摘要
三到五行：要做什么、选了什么方向、最大的代价。

## 动机
要解决什么问题，不做会怎样；引用事实源或 PRD 中的业务陈述。

## 定位
做工具还是全托管系统；给谁用；首发必须做的故事（引用 PRD）。

## 目标与非目标
表格。每条目标后写一句“怎样判断达成”；整体成功标准引用发布验收条件。

## 方向
部署形态；数据与外部服务的边界；技术栈取舍；自建还是采用现成。每条一段，写结论和约束。

## 备选方案及放弃理由
表格：备选、放弃理由；详细比较链接到调研文档。

## 安全与隐私
哪些数据可以离开服务器、发给谁、发送前怎样处理；访问控制和敏感数据（密码、密钥）的原则。只写原则，做法交给架构设计。

## 代价与风险
每条风险写缓解措施；包括新依赖和运维负担。

## 运维与成本（可简写）
服务器规格量级、外部服务每月费用上限、备份原则。

## 兼容性
对已有代码、数据、流程、ADR 的影响。

## 验证方式
方向成立依赖哪些假设，各怎样验证（探针、金标比较、样本）；已验证的注明 Q 编号。

## 未决问题
每条写：问题、由谁定、在哪一步定。

## 引用
需求故事；建模后补 BA-L1 元素 ID 和要满足的验收问题。

## 共识
参与讨论的人、反对意见及处理、Q 编号。

## 由此产生的架构决策记录
只列方向层、难回退的决定。

## 修订记录
日期、改了什么、原因（Q 编号）；架构或实现中发现前提不成立时在这里记。
```

### 4.2 架构设计模板

```markdown
# 架构设计：<系统或发布>

- 状态、日期；对应的 BA-L1 版本与限界上下文；来源的技术提案
- 层级：只定组件、边界、协作、部署和横切约束；接口、表、字段在实现设计

## 1. 读者与关注点
小表：读者（用户、实现者、运营者……）、关心什么、看哪几节。

## 2. 质量目标
最重要的 3～5 条，按优先级排，每条引用 NFR 编号；不写空泛词。

## 3. 约束
列出并链接提案、ADR、NFR，不重抄；写明每条约束对设计的后果。

## 4. 上下文与范围
一张上下文图；外部伙伴表：伙伴、输入、输出、是否含学生资料、是否在境内。

## 5. 四类边界与执行等级
（本项目特有，B.5）按业务活动列业务、确定性、人机（执行等级）、实现边界；扩展点清单。

## 6. 解决策略
表格：质量目标 → 采用的方案 → 详见哪一节或哪条 ADR。

## 7. 构建块视图
系统结构图（C4 容器层）；部件职责表：部件、职责、读写的数据、被谁调用。
模块划分（数据表初版之后写回）：模块、对应的表、依赖、对应的上下文。

## 8. 运行时场景
3～5 个有架构意义的场景，含至少一个失败场景；编号步骤或时序图，每一步对应到第 7 节的部件。

## 9. 部署视图
部署图；每个环境（本地开发、生产）一张表：进程、数据存放位置、对外入口、出网访问、投影与代码怎样一起发布。

## 10. 横切概念
只挑需要的主题，各一小节：认证与会话、密钥与敏感数据、去标识、错误处理与重试、日志与运行记录、配置、备份与恢复、一致性（事务边界与 BA-L1 一致性边界）。

## 11. BA-L1 对应
表格：业务活动或对象 ID → 承载部件 → 执行等级 → 扩展点；偏离底稿处写理由。

## 12. 质量场景
4～6 个“刺激 → 响应 → 度量”，注明由哪项检查或测试验证。

## 13. 架构决策索引
表格：决定、出处（ADR 或 Q 编号）；正文不重复理由。

## 14. 风险与技术债
表格：风险、影响、缓解措施、何时处理（按发布计划排期）。

## 15. 待确认
集中列出，每条写由谁、在哪一步定。

## 16. 术语与修订记录
术语链接 GLOSSARY.md；修订记录写日期、改了什么、Q 编号。
```

推断：按这个骨架，发布 1 的架构设计正文大部分可以从现有第 1～7 节搬入第 5、6、7、10、13 节，新写的主要是第 1、2、4、8、9、11、12、14 节。

---

## 5. 未查证要点

1. ISO/IEC/IEEE 42010:2022 正文的强制条款（只读到配套网站的概念模型和 SEI 对 1471:2000 的转述，2022 版的“shall”清单未查证）。
2. SEI V&B 书中的完整视图目录和各视图的写法指南（只读到 2005 年技术说明和 2018 年宣传页）。
3. arc42 是否在官方页面统一声明“各节都可省略”（只查到第 5 节“必须有”、第 8 节“只挑最需要的”）。
4. AWS Well-Architected 最新版评审流程页的现行措辞（最新版地址 404，引用的是 2025-02-25 历史版本）。
5. Google 内部设计文档的模板（只有二手来源，未采用）。
6. MADR、Y-statement 等 ADR 模板的具体字段（未展开阅读）。
