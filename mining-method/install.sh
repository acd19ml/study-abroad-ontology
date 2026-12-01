#!/usr/bin/env bash
# 把本目录下的各技能链接到 ~/.claude/skills/。已存在且不是指向本目录的同名项会跳过。
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
dest="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
dry=0
[[ "${1:-}" == "--dry-run" ]] && dry=1

(( dry )) || mkdir -p "$dest"
for dir in "$here"/*/; do
  name="$(basename "$dir")"
  [[ -f "$dir/SKILL.md" ]] || continue
  target="$dest/$name"
  if [[ -L "$target" && "$(readlink "$target")" == "${dir%/}" ]]; then
    echo "已链接：$name"
  elif [[ -e "$target" || -L "$target" ]]; then
    echo "跳过（已存在同名项）：$target"
  elif (( dry )); then
    echo "将链接：$target -> ${dir%/}"
  else
    ln -s "${dir%/}" "$target"
    echo "已链接：$name"
  fi
done

# 检查依赖的 Matt Pocock 技能；缺少时提示，由 /setup-mining-workspace 经确认后下载
for dep in grilling domain-modeling writing-for-agents; do
  [[ -f "$dest/$dep/SKILL.md" ]] || echo "缺少依赖技能：${dep}（运行 /setup-mining-workspace 时会说明并在你确认后下载）"
done
