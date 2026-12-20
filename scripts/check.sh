#!/usr/bin/env bash
# 旧入口，保留兼容：改为调用合入门禁（工单 04）。冻结的 app/ 及其旧单元测试不再检查，随 app/ 删除一并删除。
exec "$(dirname "$0")/gate" "$@"
