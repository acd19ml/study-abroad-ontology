#!/usr/bin/env python3
"""把本目录下的各技能装进所用 coding agent 的技能目录。macOS、Linux、Windows 通用，只用标准库。

  python3 install.py --agent cac            # Windows 上用 py install.py --agent cac
  python3 install.py --agent dsh --dry-run  # 只显示将要做什么
  python3 install.py --agent claude --copy  # 复制而不是链接

--agent 必须给出，不猜：claude 装到 ~/.claude/skills（设了 CLAUDE_CONFIG_DIR 时装到它下面的 skills），
cac 装到 ~/.cac/skills，dsh 装到 ~/.dsh/skills。其他位置用 --dest 指定。

默认用链接，克隆下来的目录不要删除或移动，git pull 后技能随之更新。macOS、Linux 用符号链接；
Windows 用目录联接（junction），不需要管理员权限。--copy 改为复制，更新时重跑一次即可：
本脚本复制出的目录带有标记文件，重跑时会被替换；目标位置已有的其他同名项一律跳过，不覆盖。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

AGENTS = {"claude": ".claude", "cac": ".cac", "dsh": ".dsh"}
MARK = ".mining-method-copy"
# 外部依赖技能及其下载地址，缺少时由 /setup-mining-workspace 经确认后下载
DEPS = {"writing-for-agents": "https://github.com/mattpocock/skills/tree/main/skills/productivity/writing-for-agents"}


def skills_dir(agent: str) -> Path:
    if agent == "claude" and os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "skills"
    return Path.home() / AGENTS[agent] / "skills"


def same_place(a: Path, b: Path) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return False


def link(src: Path, dst: Path) -> None:
    if os.name == "nt":
        import _winapi  # CPython 自带；目录联接不需要管理员权限或开发者模式
        _winapi.CreateJunction(str(src), str(dst))
    else:
        os.symlink(src, dst, target_is_directory=True)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", choices=sorted(AGENTS), help="装给哪个 coding agent")
    p.add_argument("--dest", help="直接指定技能目录，代替 --agent")
    p.add_argument("--copy", action="store_true", help="复制而不是链接")
    p.add_argument("--dry-run", action="store_true", help="只显示将要做什么")
    a = p.parse_args(argv)
    if not a.agent and not a.dest:
        p.error("请用 --agent 指出装给哪个 coding agent（claude、cac、dsh），或用 --dest 指定技能目录")
    dest = Path(a.dest).expanduser() if a.dest else skills_dir(a.agent)
    here = Path(__file__).resolve().parent
    print(f"技能目录：{dest}")
    if not a.dry_run:
        dest.mkdir(parents=True, exist_ok=True)

    for src in sorted(d for d in here.iterdir() if (d / "SKILL.md").is_file()):
        dst = dest / src.name
        exists = dst.exists() or os.path.islink(dst)
        if exists and not a.copy and same_place(dst, src):
            print(f"已链接：{src.name}")
            continue
        if exists and not (dst / MARK).is_file():
            print(f"跳过（已存在同名项）：{dst}")
            continue
        verb = "复制" if a.copy else "链接"
        if a.dry_run:
            print(f"将{verb}：{dst} -> {src}" + ("（替换上次复制的版本）" if exists else ""))
            continue
        if exists:  # 上次由本脚本复制出的目录
            shutil.rmtree(dst)
        if a.copy:
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (dst / MARK).write_text(str(src), encoding="utf-8")
        else:
            try:
                link(src, dst)
            except OSError as e:
                print(f"无法链接 {src.name}：{e}。可以加 --copy 改为复制。")
                return 1
        print(f"已{verb}：{src.name}")

    for dep in DEPS:
        if not (dest / dep / "SKILL.md").is_file():
            print(f"缺少依赖技能：{dep}。运行 /setup-mining-workspace 时会说明，并在你确认后下载；"
                  f"内网拉不到 GitHub 时，自己下载 {DEPS[dep]} ，把整个目录复制为 {dest / dep}")
    print("自检：python3 -m unittest discover -b -s " + str(here / "mining-toolkit" / "scripts" / "tests")
          + "（Windows 上把 python3 换成 py）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
