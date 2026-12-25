# 权限模型调研：从"角色 × 业务活动"看各类授权模型

- 日期：2026-12-15
- 目的：为留学咨询产品设计权限体系提供依据。产品现在只有一位顾问在用，以后要迁移到多团队企业。白皮书主张"权限点由角色 × 业务活动推出"（见白皮书 7.1 生成范围表"页面与权限点 ← 角色、业务活动、业务对象、状态"，10.5 "角色对应权限点"，10.7 "角色与业务活动对应权限点"）。本文对照一手资料，判断这一主张在哪些维度成立、在哪些维度不够，比如数据范围（行级可见性）、非业务角色（如查看 agent 运行日志的模型负责人）、AI agent 代人执行。
- 性质：外部资料调研，不是本项目的事实源。文中标"推断"的是本文作者的判断，未经用户确认。
- 读取方式说明：PDF（NIST RBAC 论文、SP 800-162、Zanzibar、Salesforce 两份白皮书）是下载后逐页读的原文；网页（OpenFGA、SpiceDB、OPA、Cedar、Salesforce Architects、RFC 8693、MCP、OWASP）经抓取工具读取，英文引文以原页面为准，个别引文可能有轻微出入。

## 来源

| 编号 | 来源 | 链接 | 读取情况 |
|---|---|---|---|
| S1 | Sandhu, Ferraiolo, Kuhn. *The NIST Model for Role-Based Access Control: Towards a Unified Standard*, ACM RBAC Workshop 2000 | [PDF（NIST CSRC）](https://csrc.nist.gov/CSRC/media/Publications/conference-paper/2000/07/26/the-nist-model-for-role-based-access-control-towards-a-unified-/documents/sandhu-ferraiolo-kuhn-00.pdf) | 已读（扫描版，逐页渲染阅读） |
| S2 | NIST SP 800-162, *Guide to Attribute Based Access Control (ABAC) Definition and Considerations* | [doi.org/10.6028/NIST.SP.800-162](https://doi.org/10.6028/NIST.SP.800-162)（[PDF](https://nvlpubs.nist.gov/nistpubs/specialpublications/NIST.SP.800-162.pdf)） | 已读 |
| S3 | Pang et al. *Zanzibar: Google's Consistent, Global Authorization System*, USENIX ATC 2019 | [PDF](https://www.usenix.org/system/files/atc19-pang.pdf) | 已读 |
| S4 | OpenFGA 文档：Concepts | [openfga.dev/docs/concepts](https://openfga.dev/docs/concepts) | 已读 |
| S5 | SpiceDB 文档：Schema | [authzed.com/docs/spicedb/concepts/schema](https://authzed.com/docs/spicedb/concepts/schema) | 已读 |
| S6 | Open Policy Agent 文档：Introduction；Decision Logs | [概述](https://www.openpolicyagent.org/docs/latest/)；[Decision Logs](https://www.openpolicyagent.org/docs/management-decision-logs) | 已读 |
| S7 | Cedar 文档：Policy syntax；Authorization | [syntax-policy](https://docs.cedarpolicy.com/policies/syntax-policy.html)；[authorization](https://docs.cedarpolicy.com/auth/authorization.html) | 已读 |
| S8 | Cutler et al. *Cedar: A New Language for Expressive, Fast, Safe, and Analyzable Authorization*, arXiv:2403.04651 | [arXiv](https://arxiv.org/abs/2403.04651) | 只读了摘要页 |
| S9 | Salesforce, *Record-Level Access: Under the Hood*（Winter '27） | [PDF](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/salesforce_record_access_under_the_hood.pdf) | 已读 |
| S10 | Salesforce Architects, *Platform Sharing Architecture* | [architect.salesforce.com](https://architect.salesforce.com/docs/architect/fundamentals/guide/platform-sharing-architecture.html) | 已读 |
| S11 | Salesforce, *Designing Record Access for Enterprise Scale* | [PDF](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/draes.pdf) | 已读（检索相关段落） |
| S12 | RFC 8693, *OAuth 2.0 Token Exchange* | [rfc-editor.org/rfc/rfc8693](https://www.rfc-editor.org/rfc/rfc8693.html) | 已读 |
| S13 | MCP 规范 2026-07-28：Authorization；Authorization Security Considerations；Tools；规范总览 | [Authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)；[Security Considerations](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations)；[Tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)；[总览](https://modelcontextprotocol.io/specification/2026-07-28) | 已读 |
| S14 | OWASP Top 10 for LLM Applications 2025, *LLM06:2025 Excessive Agency* | [genai.owasp.org](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | 已读 |

**未能访问的来源**

- ANSI INCITS 359（RBAC 标准正文）：付费标准，没有读取。RBAC 部分以 S1（该标准的前身论文）和 S2 对 RBAC 的转述为准，没有引用 359 的条文。
- NIST CSRC RBAC 项目页（`csrc.nist.gov/projects/role-based-access-control`）：抓取时返回 503 或超时。
- Salesforce Help（`help.salesforce.com`，如 Organization-Wide Sharing Defaults 等文章）：页面靠脚本渲染，抓到的是错误页；`developer.salesforce.com` 的 Security Implementation Guide 返回 403。Salesforce 部分改用 S9–S11 三份官方文档。
- Cedar 论文正文（S8）：只读了 arXiv 摘要，没有读全文。

---

## 1. ACL（访问控制列表）

**核心概念**：每个对象挂一张列表，写明哪些身份可以对它做哪些操作。SP 800-162 把它归入基于身份的访问控制（IBAC）："IBAC employs mechanisms such as access control lists (ACLs) to capture the identities of those allowed to access the object"，并指出 "Each object needs its own ACL"（[S2 §2，第 4 页 IBAC/ACLs](https://doi.org/10.6028/NIST.SP.800-162)）。

**能回答的问题**：某个具体身份能不能对某个具体对象做某个操作。

**适用场景**：对象少、共享关系由对象所有者逐个决定的场合，如文件共享。

**代价与局限**：
- 授权在请求之前就做完了。主体、对象或情境变化后要人工重新评估，否则"users accumulating privileges"（权限累积）（[S2 §2，第 4 页](https://doi.org/10.6028/NIST.SP.800-162)）。
- SP 800-162 认为 ACL 只用到"身份"这一个属性："ACLs work on the attribute of 'identity'"（[S2 §2，第 5 页](https://doi.org/10.6028/NIST.SP.800-162)）。
- Zanzibar 认为"按对象存 ACL"不利于统一管理，改为用关系元组统一表示 ACL 和组（[S3 §2.1](https://www.usenix.org/system/files/atc19-pang.pdf)），见第 4 节。

**对本项目的启示**：单顾问阶段用"所有者 = 自己"其实就是最简单的 ACL。到了多团队阶段，逐条记录给谁共享会造成权限累积，需要更上层的机制（角色、关系、规则）来推导。（推断）

---

## 2. RBAC（基于角色的访问控制）

**核心概念**（[S1](https://csrc.nist.gov/CSRC/media/Publications/conference-paper/2000/07/26/the-nist-model-for-role-based-access-control-towards-a-unified-/documents/sandhu-ferraiolo-kuhn-00.pdf)）：
- 基本思路："establish permissions based on the functional roles in the enterprise, and then appropriately assign users to a role or set of roles"（§1，第 1 页）。
- 四个累积层级（第 4 页表 1）：
  - **Flat RBAC**：用户经角色获得权限；用户与角色、权限与角色都是多对多；支持用户与角色分配的审查；一个用户可以同时行使多个角色的权限。
  - **Hierarchical RBAC**：角色层次是偏序，"senior roles acquire the permissions of their juniors"（§2.2，第 3 页）。分为一般层次（任意偏序）和受限层次（树或倒树）。
  - **Constrained RBAC**：强制职责分离（SOD）。分为静态 SOD（基于用户与角色的分配）和动态 SOD（基于会话中激活的角色）；"The exact form of SOD that is supported is left open"（§2.3，第 3 页）。
  - **Symmetric RBAC**：增加权限与角色的反向审查，即能查出某个权限分配给了哪些角色（§2.4，第 3–4 页）。
- 附录 A 给出替代模型：把角色结构、约束、对称性看作三个可以独立选择的维度（第 15 页）。

**能回答的问题**：某个用户凭借所担任的角色，能执行哪些"操作 × 对象类型"；哪些用户持有某个角色；（Symmetric 层）某个权限落在哪些角色上；两个角色能否由同一人担任（SOD）。

**适用场景**：组织岗位相对稳定、权限主要随岗位走的企业系统。S1 的理由是："Because the roles within an enterprise are relatively persistent with respect to user turnover and task re-assignment, RBAC provides a powerful mechanism for reducing the complexity, cost and potential for error"（§1，第 1 页）。

**代价与局限**（多数出自 S1 第 7 节"Other RBAC Attributes"，即 NIST 模型有意不覆盖的部分）：
- **权限的性质不在模型内**。§7.4 写明："The nature of permissions is not specified in the NIST RBAC model"；权限可以细到单个对象，也可以粗到整个子系统，可以是读写这类原语，也可以是"credit and debit"这类抽象操作。还举了例子："a Physician role can be granted permission to read medical records but only for those patients assigned to the individual doctor in question"（第 11–12 页）。也就是说，"只能看分给自己的病人"这类数据范围要求，需要在权限定义里另行处理，RBAC 本身不提供。
- **角色工程不在模型内**。§7.6："The NIST RBAC model does not provide guidelines for designing roles and assigning permissions and users to roles... this issue is outside the scope"（第 12 页）。
- **管理授权不在模型内**。§7.8：谁有权把用户分配给角色、把权限分配给角色，NIST 模型不规定（第 12 页）。
- **否定权限与撤销语义**。§7.3 提醒否定权限"can be very confusing, especially in presence of general hierarchies"；§7.9 没有规定撤销角色时对已有会话的影响（第 11–12 页）。
- **多因素与动态决策**。SP 800-162 认为："RBAC does not easily support multi-factor decisions"；用角色表达这类决策会产生大量临时、成员很少的角色，即"role explosion"（[S2 §2.1，第 6 页](https://doi.org/10.6028/NIST.SP.800-162)）。

**对本项目的启示**：白皮书的"角色 × 业务活动 → 权限点"正对应 RBAC 的"权限—角色分配"，其中"业务活动"相当于 S1 §7.4 说的"抽象操作"（credit/debit 一类）。这一部分有标准依据。S1 自己说明，"只能操作分配给自己的记录"不在 RBAC 之内，这正是本项目"顾问只能看自己的学生"这类需求所在的维度。（推断）SOD（如"报价人不能审批自己的报价"）也可以在角色层表达，但 NIST 模型没有规定具体形式，需要本项目自己定义。

---

## 3. ABAC（基于属性的访问控制，NIST SP 800-162）

**核心概念**（[S2](https://doi.org/10.6028/NIST.SP.800-162)）：
- 定义（§2.2，第 7 页）："An access control method where subject requests to perform operations on objects are granted or denied based on assigned attributes of the subject, assigned attributes of the object, environment conditions, and a set of policies that are specified in terms of those attributes and conditions."
- 要素（§2.2）：主体（subject，"a human user or NPE"，即人或非人实体）、对象、操作、策略、环境条件（"current time, day of the week, location of a user, or the current threat level"）。
- 与 ACL、RBAC 的关系（§2，第 5 页）："ACLs and RBAC are in some ways special cases of ABAC... RBAC works on the attribute of 'role'."
- 企业级概念（§2.4.1，第 12–13 页）：自然语言策略（NLP）→ 数字策略（DP，"Access control rules that compile directly into machine executable codes"）→ 元策略（MP，处理优先级和冲突）。参考架构采用 XACML 的 PDP、PEP、PAP、PIP（§2，第 5 页）。

**能回答的问题**：在当前属性和环境下，这个主体能否对这个对象做这个操作。属性可以包括记录的所有者、所属团队、敏感级别、时间、地点、是否完成培训等。

**适用场景**：跨组织共享、需要多因素决策、"不预先知道主体与对象"的场合。S2 的说法是："policies can be created and managed without direct reference to potentially numerous users and objects"（§2，第 5 页）。

**代价与局限**：
- 属性要有人定义、维护和共享，并保证可信："subject attribute management capability"和"object attribute management capability"（§2.4）。第 3 节按 SDLC 阶段列了大量需要回答的治理问题，包括业务论证、属性来源与质量、策略冲突消解、性能（第 17–18 页）。
- 自然语言策略"may be ambiguous and thus hard to derive in formally actionable elements"（§2.4.1，第 12 页）。
- 推断：ABAC 擅长表达决策条件。"某人到底能看到哪些记录"这类问题要靠反向枚举，SP 800-162 没有专门讨论。

**对本项目的启示**：SP 800-162 的 NLP → DP 链条，与本项目"业务陈述 → 模型 → 生成"的思路同构。（推断）业务规则里形如"仅当学生处于某状态、由本人负责时才能做某活动"的条件，本质上是 ABAC 策略：主体属性是角色和团队，对象属性是负责人和状态。白皮书生成表已把"状态"列为权限点的输入（7.1），说明它已经在往 ABAC 方向走，只是没有点明。

---

## 4. ReBAC（基于关系的访问控制）：Zanzibar、OpenFGA、SpiceDB

**核心概念**：
- **关系元组**（Zanzibar）：`⟨object⟩#⟨relation⟩@⟨user⟩`，其中 user 可以是用户 ID，也可以是 userset（`object#relation`，比如某个组的成员），因此支持嵌套组。例如 `doc:readme#parent@folder:A#...` 表示文档在文件夹 A 中（[S3 §2.1，表 1](https://www.usenix.org/system/files/atc19-pang.pdf)）。论文指出，有些关系（如 viewer）直接定义访问，有些关系（如 parent）"only define abstract relations between objects"，但会通过改写规则间接影响访问。
- **Userset 改写规则**：按命名空间定义关系之间的推导，有三种叶子节点：`this`（直接存的元组）、`computed_userset`（如 editor 都是 viewer）、`tuple_to_userset`（如"look up the parent folder of the document and inherit its viewers"）。支持并、交、差（[S3 §2.3.1，图 1](https://www.usenix.org/system/files/atc19-pang.pdf)）。
- **API**：Check（某用户是否在 `object#relation` 中）；Expand（返回有效 userset 树，用于"reason about the complete set of users and groups that have access to their objects"）（[S3 §2.4.4–2.4.5](https://www.usenix.org/system/files/atc19-pang.pdf)）。
- **一致性**："new enemy"问题，即忽略 ACL 更新顺序或拿旧 ACL 套新内容，会导致越权可见。Zanzibar 用 zookie 保证检查不早于内容版本（[S3 §2.2](https://www.usenix.org/system/files/atc19-pang.pdf)）。
- **OpenFGA**：type、object、user、relation、relationship tuple、authorization model；条件元组（condition 是 CEL 表达式）；上下文元组（只在当次请求中存在、不落库）；Check 和 ListObjects（"returns all objects of a given type that a user has a specified relationship with"）（[S4](https://openfga.dev/docs/concepts)）。
- **SpiceDB**：schema 中区分 relation（名词，存储的关系，如 reader）和 permission（动词，计算出的主体集合，如 edit）；运算符有 `+`、`&`、`-`、`->`（箭头沿关系走到相关对象上求权限，如 `parent_folder->read`）；caveat 是挂在关系上的布尔表达式，检查时求值。"You can write relationships that reference relations but not permissions"，因此改 permission 比改 relation 容易（[S5](https://authzed.com/docs/spicedb/concepts/schema)）。

**能回答的问题**：某用户与某对象之间是否存在一条通向某权限的关系路径；某用户能访问哪些对象（ListObjects）；谁能访问某对象（Expand）。

**适用场景**：数据范围由业务关系决定的系统，如所有者、团队成员、上级、分配给谁、在哪个文件夹或项目下。Zanzibar 支撑 Calendar、Drive、YouTube 等服务（[S3 §1](https://www.usenix.org/system/files/atc19-pang.pdf)）。

**代价与局限**：
- 需要把业务关系同步成元组（或在请求时以上下文元组传入），存在双写和一致性问题，Zanzibar 为此专门设计了 zookie（[S3 §2.2](https://www.usenix.org/system/files/atc19-pang.pdf)）。
- 纯关系难以表达时间、IP 一类情境条件，OpenFGA 和 SpiceDB 都另加了条件或 caveat（[S4](https://openfga.dev/docs/concepts)、[S5](https://authzed.com/docs/spicedb/concepts/schema)）。
- 推断：字段级可见性不是 ReBAC 的主要关注点，上述来源都以对象为粒度。

**对本项目的启示**：SpiceDB 的"relation 是名词、permission 是动词"与本项目的模型分层高度对应。（推断）业务语义模型里的关系（学生的负责顾问、顾问所属团队、合同对应学生）就是 ReBAC 的 relation；"角色 × 业务活动"的结果是 permission 的名字。数据范围（能看哪些学生）用 `学生#负责顾问`、`团队#成员`、`团队 → 学生` 这类箭头推出。白皮书生成表的输入已有"业务对象"，但没有显式列出"关系"，这是可以考虑补的缺口。

---

## 5. 策略即代码：OPA（Rego）与 Cedar

### 5.1 OPA

**核心概念**：通用策略引擎，"decouples policy decision-making from policy enforcement"；调用方把任意结构化数据作为 `input` 传入，策略还可以引用预先加载的 `data`；输出可以是任意结构化数据，不限于是或否；策略用 Rego 编写，Rego 是声明式语言，"purpose-built for expressing policies over complex hierarchical data structures"（[S6 概述](https://www.openpolicyagent.org/docs/latest/)）。决策日志记录 input、result、bundle revision、decision_id，用于"auditing and offline debugging of policy decisions"（[S6 Decision Logs](https://www.openpolicyagent.org/docs/management-decision-logs)）。

**能回答的问题**：在给定输入和数据下，策略给出什么决定（允许或拒绝、违规清单、过滤条件等）；以及事后：某次决策用的是哪个版本的策略、依据什么输入。

**适用场景**：横跨基础设施、API、数据的统一策略层；需要策略版本化和审计的场合。

**代价与局限**：领域无关意味着没有内建的"主体、动作、资源"或实体层次，权限的语义要自己约定。推断：OPA 不负责保存业务关系数据，关系要以 data 或 input 的形式提供。

### 5.2 Cedar

**核心概念**：
- 每条策略有一个效果（`permit` 或 `forbid`），作用域必须写明 `principal`、`action`、`resource`，可选的条件写在 `when` 和 `unless` 中；`context` 携带单次请求的信息，如时间、IP、认证状态（[S7 syntax](https://docs.cedarpolicy.com/policies/syntax-policy.html)）。
- 实体层次：`in` 判断实体是否在另一个实体的层次中，可用于组、相册、动作组，如 `action in Action::"admin"`。文档不建议把角色或组当作 principal（[S7 syntax](https://docs.cedarpolicy.com/policies/syntax-policy.html)）。
- 授权算法：默认拒绝；"any satisfied `forbid` policy overrides"任何 permit；出错的策略被跳过；返回"determining policies"，即决定结果的策略清单（[S7 authorization](https://docs.cedarpolicy.com/auth/authorization.html)）。
- 论文摘要称 Cedar "naturally leveraging concepts from role-based, attribute-based, and relation-based access control models"，并在 Lean 中证明了设计性质，支持"sound and complete logical encoding"以做策略分析（[S8](https://arxiv.org/abs/2403.04651)）。

**能回答的问题**：在 PARC（主体、动作、资源、上下文）下的允许或拒绝，以及是哪几条策略决定了这个结果；（借助分析工具）两套策略是否等价、某个改动是否放大了权限。

**适用场景**：需要在一种语言里组合角色、属性和层次，并且要求策略可分析、可解释的应用级授权。

**代价与局限（OPA 与 Cedar 共有）**：策略和数据分开以后，属性和关系数据的正确性仍要由应用保证；策略本身成为需要测试、评审和版本管理的代码。推断：Cedar 的 forbid 优先简化了"例外禁止"，但规则多了以后，"为什么被拒"仍然要靠 determining policies 和诊断信息来解释。

**对本项目的启示**：Cedar 的四元组（主体、动作、资源、上下文）与"角色 × 业务活动 × 业务对象 × 状态或情境"几乎一一对应；action 组的层次可以承载业务活动的分组。（推断）"策略可审计"这一维度（OPA 的决策日志、Cedar 的 determining policies）是"角色 × 业务活动"矩阵不能自动提供的，而白皮书的权限点用途正是回答"为什么没有权限、要申请什么权限"（白皮书 5.2 存量扩展包表）。要回答"为什么"，需要决策给出依据，单靠一张静态矩阵不够。

---

## 6. Salesforce 记录共享模型

**核心概念**：
- 两大类访问控制：对象级访问（含字段级）和记录级访问。"Object-level access determines whether a user has access to a particular object, which fields they can see on that object, and which actions they can perform"；Read/Create/Edit/Delete 对象权限决定能对可访问的记录做什么；字段级安全（FLS）"allows you to prevent certain users from seeing sensitive or confidential information contained in records they can see"；"View All"和"Modify All"可以绕过记录级设置（[S9 第 2 页"Data Access: Architect's Perspective"](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/salesforce_record_access_under_the_hood.pdf)）。
- 记录级访问（"Sharing"）的工具：组织级默认（OWD）、角色层次、地域层次、共享规则、团队、手工共享、程序化共享（[S9 第 2–3 页](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/salesforce_record_access_under_the_hood.pdf)）。
- 所有权："Every record must be owned by a single user or a queue"（[S10 Record Ownership](https://architect.salesforce.com/docs/architect/fundamentals/guide/platform-sharing-architecture.html)）。
- OWD 设定基线，做法是先"lock your data to the most restrictive level"，再用其他工具按需放开；角色层次保证"managers always have access to the same data as their employees"（自定义对象可以关闭"Grant Access Using Hierarchies"）；共享规则分基于所有者和基于条件两种，基于条件的规则中"Record ownership is not a consideration"；以上工具都只放宽、不收紧；限制规则（Restriction Rules）是例外，"instead of opening up access to users, they further restrict it"（[S10](https://architect.salesforce.com/docs/architect/fundamentals/guide/platform-sharing-architecture.html)）。
- 实现：访问授予分为显式、组成员、继承、隐式四类（隐式指父子记录之间的内建共享）；为了满足性能要求，"Salesforce calculates record access data only when configuration changes occur"（[S9 第 3–4 页](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/salesforce_record_access_under_the_hood.pdf)）。

**能回答的问题**：能对某类对象做哪些操作（profile 或 permission set）；能看到这类对象的哪些记录（OWD、所有权、层次、共享）；能看到记录的哪些字段（FLS）。三个问题分开配置、分开回答。

**适用场景**：多团队、有上下级、按客户或地域分配数据的 CRM 类业务。这和"多团队留学咨询机构"的形态很接近。（推断）

**代价与局限**：
- 配置复杂，变更会触发大规模重算。S9 提到配置变更会在组织内连锁影响记录访问，大型组织重算需要时间（第 3 页）。S11 专门讨论"ownership data skew"（单个用户拥有超过 10,000 条某对象记录时）和改角色层次时的锁冲突，并建议"Remove redundant paths of access"（[S11](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/draes.pdf)）。
- 共享工具只放宽，要收紧就需要限制规则等另一套机制（[S10](https://architect.salesforce.com/docs/architect/fundamentals/guide/platform-sharing-architecture.html)）。

**对本项目的启示**：Salesforce 是"角色 × 动作 ≠ 能看哪些记录"最直接的工业例证。（推断）它的 profile 和 permission set 大致对应"角色 × 业务活动"，而记录范围另有一套以所有权和角色层次为核心的机制；字段可见性又是第三套。注意 Salesforce 中"角色"（role hierarchy，表示汇报线，决定数据可见性）和"profile 或 permission set"（决定功能权限）是两个不同概念。本项目的"角色"一词如果同时承担这两层含义，迁移到企业时容易混淆，建议在 GLOSSARY 中区分。

---

## 7. AI agent 授权：代表谁执行

### 7.1 RFC 8693 OAuth 2.0 Token Exchange

**核心概念**：
- 两种语义（[S12 §1.1](https://www.rfc-editor.org/rfc/rfc8693.html#section-1.1)）：模拟（impersonation）："A is given all the rights that B has within some defined rights context"；委托（delegation）："principal A still has its own identity separate from B"。
- `subject_token` 表示"on behalf of whom the request is being made"；`actor_token` 表示"the identity of the acting party"（[S12 §2.1](https://www.rfc-editor.org/rfc/rfc8693.html#section-2.1)）。
- `act` 声明表示发生了委托，嵌套的 act 记录委托链："The outermost act claim represents the current actor while nested act claims represent prior actors"。但做访问控制时只看顶层声明，之前的执行者"informational only"（[S12 §4.1](https://www.rfc-editor.org/rfc/rfc8693.html#section-4.1)）。
- `may_act` 声明表示某一方被授权可以成为另一方的执行者（[S12 §4.4](https://www.rfc-editor.org/rfc/rfc8693.html#section-4.4)）。
- 安全考虑："Any time one principal is delegated the rights of another principal, the potential for abuse is a concern"，建议用 scope 和较短的有效期来限制（[S12 §5](https://www.rfc-editor.org/rfc/rfc8693.html#section-5)）。

### 7.2 MCP 授权规范（2026-07-28）

- 授权是可选的；采用 HTTP 传输时应遵循本规范。MCP 服务器是 OAuth 2.1 资源服务器，MCP 客户端"making protected resource requests on behalf of a resource owner"（[S13 Authorization：Purpose、Roles](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)）。
- 最小权限：服务器 SHOULD 在 `WWW-Authenticate` 中给出所需 scope；客户端 SHOULD"follow the principle of least privilege by requesting only the scopes necessary"；scope 不足时返回 403 `insufficient_scope`，代表用户的客户端 SHOULD 走"step-up"增量授权（[S13 Scope Selection Strategy、Scope Challenge Handling](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)）。
- 受众绑定：客户端 MUST 用 RFC 8707 的 `resource` 参数；服务器 MUST 校验令牌是签发给自己的；服务器调用上游 API 时，"The MCP server MUST NOT pass through the token it received from the MCP client"，要另行获取上游令牌（[S13 Security Considerations：Access Token Privilege Restriction](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations)）。
- 人在回路："there SHOULD always be a human in the loop with the ability to deny tool invocations"；客户端 SHOULD 对敏感操作提示确认、调用前展示参数、"Log tool usage for audit purposes"；服务器 MUST "Implement proper access controls"；`tools/list` 可以按请求所带的授权返回不同的工具集（[S13 Tools：User Interaction Model、Capabilities、Security Considerations](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)）。总览中的原则："Hosts must obtain explicit user consent before invoking any tool"（[S13 总览：Security and Trust & Safety](https://modelcontextprotocol.io/specification/2026-07-28)）。

### 7.3 OWASP LLM06:2025 Excessive Agency

- 三个根因：功能过多（excessive functionality）、权限过大（excessive permissions）、自主性过高（excessive autonomy，即高影响操作没有独立核验或批准）（[S14](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)）。
- 缓解措施：最小化扩展权限；"Execute extensions in the user's context"，即以用户身份和最小 scope 执行；高影响操作需要人工批准；"Complete mediation"，即在下游系统中做授权，不交给 LLM 判断（[S14](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)）。

**能回答的问题**：这次操作代表谁执行、由谁实际执行（委托链）、被授予的范围多大、是否经过人工确认。

**适用场景**：agent 代顾问查询或操作业务数据；agent 以自身身份执行系统任务（如定时巡检）。

**代价与局限**：
- RFC 8693 规定访问控制只看顶层声明，委托链上的前序执行者不参与决策（[S12 §4.1](https://www.rfc-editor.org/rfc/rfc8693.html#section-4.1)）。如果要求"agent 能做的 ≤ 用户能做的 ∩ agent 自身被允许做的"，需要资源方的策略同时读取 sub 和 act。这一规则 RFC 没有规定。（推断）
- MCP 的人工确认和日志多是 SHOULD 级别的客户端行为，规范自己也说"MCP itself cannot enforce these security principles at the protocol level"（[S13 总览](https://modelcontextprotocol.io/specification/2026-07-28)），所以业务系统不能依赖客户端做把关。（推断，依据 S14 的 complete mediation）

**对本项目的启示**：agent 不是新的"业务角色"，而是一个执行者维度：主体 = 顾问（sub），执行者 = agent（act）。（推断）"代查、代操作"题需要的权限判断是"顾问在该记录上能否做该活动"，再叠加"这个 agent 是否被允许代做该活动、是否需要人工确认"。后者是业务活动的一个属性，如高影响、不可逆，与白皮书中"幂等要求由业务容忍度和是否可逆推出"的思路一致（10.7），可以由模型推出，但不是由"角色"推出。

---

## 横向对比

图例："是"表示模型的核心概念直接回答该问题；"部分"表示可以表达但不是主要设计目标，或需要扩展；"否"表示不在模型范围内。判定依据见各节，带"推断"的格子是本文的判断。

| 模型 | 能做什么操作 | 能看哪些记录 | 能看哪些字段 | 代表谁执行 | 策略可审计 |
|---|---|---|---|---|---|
| ACL | 是（逐对象逐身份） | 是（列表即范围） | 否 | 否 | 部分（可以列出每个对象的 ACL；推断） |
| RBAC（NIST） | 是（角色 → 权限） | 否（S1 §7.4：权限性质与"只看分配给自己的病人"不在模型内） | 否 | 否 | 部分（用户与角色、权限与角色的审查，S1 表 1） |
| ABAC（SP 800-162） | 是 | 是（以对象属性如所有者、团队为条件） | 部分（字段可以视为对象；推断） | 部分（主体可以是 NPE，没有委托语义；推断） | 部分（NLP → DP 可追溯，第 3 节为治理建议） |
| ReBAC（Zanzibar、OpenFGA、SpiceDB） | 是（permission 由 relation 计算） | 是（关系路径；ListObjects、Expand） | 否（以对象为粒度；推断） | 否 | 部分（Expand 可以展开"谁有权"；Zanzibar 有一致性快照） |
| OPA | 是（自定义） | 部分（可以输出过滤条件；推断） | 部分（自定义） | 部分（取决于 input 中是否带执行者；推断） | 是（决策日志含 input、result、bundle revision） |
| Cedar | 是（action 与 action 组） | 是（`in` 层次和属性条件） | 部分（推断） | 部分（context 或属性可以带执行者；推断） | 是（determining policies；可形式化分析，S8） |
| Salesforce | 是（profile 或 permission set 的对象权限） | 是（OWD、所有权、角色层次、共享规则、限制规则） | 是（FLS） | 否（推断：上述来源没有涉及） | 部分（访问授予记录了来源工具类型，S9 第 3 页） |
| RFC 8693 / MCP / OWASP | 部分（scope） | 否（需要资源方另做） | 否 | 是（sub 与 act、may_act；MCP 中客户端代表资源所有者） | 部分（act 委托链；MCP 中客户端 SHOULD 记录工具调用日志） |

---

## 与"角色 × 业务活动推出权限点"的对照

**覆盖的维度**

1. **能做什么操作（功能权限）**。这对应 NIST RBAC 的权限—角色分配（S1），以及 Salesforce 的对象级权限（S9）。业务活动相当于 S1 §7.4 说的抽象操作，比 CRUD 更贴近业务，因此"角色 × 业务活动"这一推导在本维度有标准依据，成立。
2. **职责分离**。如果模型能表达"同一业务流中两个活动不能由同一人完成"，可以在角色层落为 SOD 约束（S1 §2.3）。推断：这需要模型显式记录活动之间的互斥，现在不在"角色 × 活动"的二元组之内。
3. **按状态限制**。白皮书 7.1 已经把"状态"列为权限点的输入。严格说，这已经超出 RBAC，属于 ABAC 的对象属性条件（S2 §2.2）。推断：建议在白皮书中点明"状态条件是属性策略"，不要把它算作角色推导的一部分。

**需要其他机制的维度**

| 维度 | 为什么角色 × 活动推不出 | 可借用的机制 | 依据 |
|---|---|---|---|
| 数据范围（能看哪些学生、合同） | S1 §7.4 明确把"只能看分配给自己的病人"放在 RBAC 模型之外；Salesforce 用另一套记录级机制处理 | 所有权与关系（ReBAC 的 relation 和箭头；Salesforce 的所有者、角色层次、共享规则）；或以属性条件表达（ABAC、Cedar） | S1、S3 §2.3.1、S5、S9、S10 |
| 组织层次（主管看下属的数据） | 这是人与人、人与团队之间的关系，不是活动 | Salesforce 角色层次；ReBAC 的 `team#member`、`tuple_to_userset` | S10、S3 §2.3.1 |
| 字段可见性（如合同金额、证件号） | 权限点以活动为粒度，不区分字段 | 字段级安全（Salesforce FLS）；或在属性策略中把敏感字段当作对象 | S9 第 2 页 |
| 非业务角色（如模型负责人查看 agent 运行日志） | 这些操作的对象（运行日志、评测结果）不是业务对象，对应的活动也不在业务活动清单里，"角色 × 业务活动"矩阵中没有这一行和这一列 | 推断：把这些对象和操作放在业务模型之外的"运营上下文"里，单独用 RBAC 定义；日志若包含学生数据，还要叠加数据范围或脱敏 | 推断；参考 S2 §2.2 对象的定义（"processes, programs"等都可以是对象） |
| agent 代人执行 | 角色描述"谁"，不描述"由谁代办"；agent 不应得到一个独立的"万能角色" | 委托语义（RFC 8693 的 sub 与 act、may_act）；最小 scope 和 step-up（MCP）；高影响活动人工确认、下游完全中介（MCP Tools、OWASP LLM06） | S12、S13、S14 |
| 情境条件（时间、设备、紧急状态） | 与角色和活动都无关 | ABAC 环境条件；Cedar context | S2 §2.2、S7 |
| 例外禁止与解释 | 矩阵只表达"允许"；"为什么被拒"需要决策依据 | Cedar 的 forbid 优先与 determining policies；OPA 决策日志 | S7、S6 |
| 授权的管理（谁能给谁分配角色） | NIST RBAC 自己也把它排除在外（§7.8） | 管理角色（ARBAC 一类，S1 提及 [SBM99]，本文未读原文）；Salesforce 由管理员和所有者手工共享 | S1 §7.8、S10 |

**小结（推断）**

"角色 × 业务活动 → 权限点"相当于 RBAC 的功能权限层，在"能做什么操作"这一维成立，并且比 CRUD 级权限更贴近业务语义。如果白皮书把它当作权限体系的全部，就会漏掉至少三条独立的轴：

1. 数据范围：由业务模型中的**关系**（负责、所属、上下级）推出，而不是由角色推出。
2. 代理执行：由**委托**（主体与执行者）加上活动的**风险属性**（是否需要人工确认）推出。
3. 非业务操作：位于业务模型之外，需要单独的运营权限域。

前两条的输入（关系、活动的可逆性和影响）本来就在业务语义模型中，所以"权限由模型推出"的大方向可以保留。需要修订的是推导公式：由"角色 × 业务活动"改为"角色 × 业务活动 × 关系或属性条件 × 执行者"，并承认运营权限域不在业务模型之内。是否这样修订，由用户决定；如果采纳，按项目约定先记入 `docs/whitepaper/revisions.md`。
