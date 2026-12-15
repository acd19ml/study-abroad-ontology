# 28 未提交的代码原型的去留

Status: resolved
Type: grilling
出处：Q-120。记录：2026-12-14。

## 问题

proto_api.py、proto_fixtures.yaml、server.py 的三个接口、ProtoApp.tsx、proto.ts、AntD 依赖、check_no_business.py 的两处修正，目前都未提交。

## 建议

check_no_business.py 的修正提交到 main；其余按原型规则提交到一个原型分支，main 只留结论。

## Answer

2026-12-15，Q-139。检查脚本修正提交 main（2d821e8）；其余提交到分支 `proto/ui-pages`（dc1a455），main 恢复切片 1 页面。
