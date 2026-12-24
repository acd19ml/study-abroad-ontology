# 数据库快照工具

从 GaussDB 只读取得存储过程源码、库内定时作业和任务配置，存成固定的快照，供 `metagraph-job-inventory` 和 `metagraph-job-extract` 使用。这是可选工具：不配置时，两个 skill 照常运行，走存储过程的任务标为部分完成。设计依据见[设计方案](../../designs/定时任务语义抽取skill设计方案.md) 3.3。

## 使用

1. 申请只有读取权限的专用账号，优先用测试库或备库。需要目标 schema 的 USAGE 权限，任务配置表的 SELECT 权限；读取库内定时作业还要 `PG_JOB` 和 `PG_JOB_PROC` 的读取授权，没有时记为缺口，不影响其他内容。
2. 安装 PyYAML 和 psycopg2。psycopg2 用 GaussDB 驱动包（文件名形如 `GaussDB-Kernel_…_Python.tar.gz`）中自带的，版本与数据库对应；通用版本不支持 GaussDB 的 sha256 认证，可能登录不上。不要为此把数据库改成 MD5 认证。
3. 把 `config.example.yaml` 复制到不受 Git 管理的位置，填写后把 `enabled` 改为 `true`。密码放在环境变量里。
4. 运行：

```bash
python snapshot.py fetch --config <配置文件> --out <快照目录>
python snapshot.py find --snapshot <快照目录>/DB-1-<指纹> 包名.过程名
```

5. 首次使用时抽看快照，确认没有漏掉的密码和个人信息，再交给 skill：`--repos DB-1=<快照目录>/DB-1-<指纹>`。

| 退出码 | 含义 |
|---|---|
| 0 | 全部取到，或没有启用 |
| 1 | 配置有误 |
| 2 | 已取到，但有缺口，见 `manifest.yaml` 的 `gaps` |
| 3 | 已启用，但有数据库没取到 |

## 保证

- 只执行 `snapshot.py` 中固定的查询，每次都在只读事务中，带超时和行数上限；不执行任何存储过程。
- 表名和列名逐个校验；不支持 `*`；像密码、联系方式、操作人的列拒绝读取。
- 写文件前遮盖口令、邮箱、证件号、手机号和 IP 地址，记录位置。规则可能有遗漏。
- 内容相同就是同一个快照；每次运行的查询、时间和行数记在 `runs.jsonl`。

## 验证情况

- **已测试**：`python -m unittest discover -s lab/tools/db-snapshot`，使用模拟连接。另在临时 PostgreSQL 16 上，按公开文档补建 `GS_PACKAGE`、`PG_JOB`、`PG_JOB_PROC` 后跑通一次，确认了查询语法、只读拦截、超时和权限警告。
- **未验证**：没有连接过 GaussDB。各版本系统表的差异、普通账号能看到多少源码、包内过程的标识、官方驱动的登录，都要在目标环境确认。
- **未实现**：运行情况汇总（`run_summary`）。
