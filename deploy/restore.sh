#!/bin/bash
# 恢复一次备份到空的数据库和空的目录，并核对（deployment.md 第 6 节）：restore.sh <备份目录>
# TARGET_DATABASE_URL：所有者账号连接的空数据库；/restore：空目录，恢复原始文件。
set -euo pipefail
from=$1
(cd "$from" && sha256sum --quiet -c SHA256SUMS)
tables=$(psql -qAtX "$TARGET_DATABASE_URL" -c "SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace")
[ "$tables" = 0 ] || { echo "数据库不是空的，不恢复" >&2; exit 1; }
[ -z "$(ls -A /restore)" ] || { echo "/restore 不是空的，不恢复" >&2; exit 1; }
pg_restore --exit-on-error --no-owner -d "$TARGET_DATABASE_URL" "$from/db.dump"
tar -xf "$from/files.tar" -C /restore
psql -qAtX -v ON_ERROR_STOP=1 "$TARGET_DATABASE_URL" -c "SELECT relname, (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I', relname), false, true, '')))[1]
  FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace ORDER BY 1" | diff "$from/rows.txt" - || { echo "行数与备份时不一致" >&2; exit 1; }
missing=0
while read -r path; do
  [ -f "/restore/$path" ] || { echo "缺文件 $path" >&2; missing=$((missing + 1)); }
done < <(psql -qAtX "$TARGET_DATABASE_URL" -c "SELECT path FROM stored_file UNION SELECT path FROM site_snapshot WHERE path IS NOT NULL")
[ "$missing" = 0 ] || { echo "缺 $missing 个文件" >&2; exit 1; }
echo "已恢复，$(wc -l < "$from/rows.txt") 张表的行数一致，引用的文件都在"
