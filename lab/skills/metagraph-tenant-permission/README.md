# metagraph-tenant-permission（给维护者看）

- skill 版本：0.1
- 依据《租户权限语义提取 skill 设计方案》v0.2。与其他权限 skill 无关，一次运行完成。

| 文件 | 作用 |
|---|---|
| `scripts/scan.py` | 认仓、找表，结果写到 `_state/scan.json` |
| `scripts/extract.py` | 转写成 `Permission.md` |
| `scripts/check.py` | 重新读取 CSV，与文档核对 |
| `scripts/tables.py` | 认表、读表、还原错位，三个脚本共用 |
| `references/rules.md` | 认仓、认表和转写规则；改动时同步改脚本 |

测试：`python -m unittest discover -s lab/skills/tests`。

## 验证情况

- **已测试**：虚构的图书馆系统上，认仓的三种结果、按表头找表、跳过伪装的 Excel、GB18030、描述含换行、角色表错位、一个权限点多个接口、同一权限点多个功能点、非租户定义、标记删除、缺表、一表多份、检查脚本能发现漏行、错标和责任人泄漏。
- **未验证**：没有在真实代码仓上运行；没有由 Agent 按 `SKILL.md` 完整走过一次。
- **已知限制**：认仓规则依据少量仓得出，换产品要重新核对；表头改名时不会自动匹配；检查脚本与转写脚本共用读表代码，读表本身的错误它发现不了。
