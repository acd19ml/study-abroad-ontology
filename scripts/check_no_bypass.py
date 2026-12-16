#!/usr/bin/env python3
"""无旁路写入（docs/design/architecture.md 第 2、4 节）：业务活动入口之外没有写库代码。

后端 Go 代码中，调用写语句（Insert*/Update*/Delete*）或直接写 SQL 的，只允许出现在：
- backend/internal/domain/（活动入口）
- backend/internal/store/（sqlc 生成的数据访问代码）
- backend/cmd/seed/（本地导入虚构数据，不经业务活动；只用于试用）
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1] / "backend"
ALLOWED = ("internal/domain/", "internal/store/", "cmd/seed/")
WRITE_CALL = re.compile(r"\.(Insert|Update|Delete)[A-Z]\w*\(")
WRITE_SQL = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", re.I)

bad = []
for f in ROOT.rglob("*.go"):
    rel = f.relative_to(ROOT).as_posix()
    if rel.startswith(ALLOWED) or rel.endswith("_test.go"):
        continue
    for i, line in enumerate(f.read_text().splitlines(), 1):
        code = line.split("//", 1)[0]
        if WRITE_CALL.search(code) or WRITE_SQL.search(code):
            bad.append(f"{rel}:{i}: {line.strip()}")
if bad:
    print("活动入口之外有写库代码：")
    print("\n".join(bad))
    sys.exit(1)
print("无旁路写入")
