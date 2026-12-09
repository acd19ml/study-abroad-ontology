# compare-artifacts

对比同一个挖掘对象产出的两个已挖掘 db（没有版本记录），生成单文件 HTML 差异报告：各类数量变化、每个节点改了什么、字段结构和关系的变化，以及对不上的节点由模型推断的对应（标为疑似，等人确认）。

与业务领域无关：表名、列、metadata 内容不限，只要求节点表有 `class_code`、`code` 列，关系表用 `source_metagraph_id`、`target_metagraph_id` 指向节点表的 `metagraph_id`。技能自成一体，只依赖 Python 3.10 及以上版本的标准库，macOS、Linux、Windows 通用。

## 安装

把整个目录（连同 `scripts/`）放进你所用 coding agent 的技能目录，目录名保持 `compare-artifacts`：

| agent | 技能目录 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| cac | `~/.cac/skills/` |
| dsh | `~/.dsh/skills/` |

Windows 上 `~` 指 `C:\Users\<用户名>`。

```bash
cp -R compare-artifacts ~/.cac/skills/                                       # macOS、Linux
python3 -m unittest discover -b -s ~/.cac/skills/compare-artifacts/scripts/tests   # 自检
```

```powershell
Copy-Item -Recurse compare-artifacts $HOME\.cac\skills\                      # Windows
py -m unittest discover -b -s $HOME\.cac\skills\compare-artifacts\scripts\tests
```

装好后开一个新会话，运行 `/compare-artifacts`。

## 文件

| 文件 | 内容 |
|---|---|
| `SKILL.md` | agent 执行的步骤 |
| `matching-brief.md` | 交给子 agent 的节点对应判断任务说明 |
| `REPORT-STANDARD.md` | 报告标准和验收清单 |
| `DESIGN.md` | 方案说明，供评审 |
| `scripts/` | 全部脚本和测试 |
