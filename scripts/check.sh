#!/usr/bin/env bash
# 提交前检查（ADR 0003 第 4 节）。本项目没有持续集成服务；未启用的检查报“未启用”，不报通过。
set -u
cd "$(dirname "$0")/.."
fail=0
run() {  # run <名称> <命令...>
  local name=$1; shift
  if out=$("$@" 2>&1); then echo "通过    $name"; else echo "不通过  $name"; echo "$out" | tail -20 | sed 's/^/        /'; fail=1; fi
}
skip() { echo "未启用  $1（$2）"; }

run "模型校验"     bash -c 'python3 model/validate.py | tail -1 | grep -q "^错误 0 条"'
run "读模型运行的代码无业务内容" python3 scripts/check_no_business.py app/agent app/web/src
run "泄题"         python3 scripts/check_leak.py
run "单元测试"     python3 -m unittest discover -s tests -q
run "规则两边一致"   bash -c "cd backend && go test ./internal/rules/"
skip "生成区未改动"               "沉淀出翻译层后启用"
skip "编号不变、变更分类、迁移往返" "切片 2 首次生成数据库时启用 model/diff.py"
skip "无旁路写入"                 "切片 2 有后端时启用"
exit $fail
