#!/bin/bash
# 备份数据库和原始文件（deployment.md 第 6 节）：backup.sh [daily]。daily 为常驻，每天 02:30 一次。
set -euo pipefail
KEEP_MINUTES=$((7 * 24 * 60))

once() {
  local at part done_at
  at=$(date +%Y-%m-%dT%H%M%S) part=/backup/$(date +%Y-%m-%dT%H%M%S).part
  mkdir "$part"
  # 导出与行数取自同一个快照，恢复后才能逐表核对
  coproc PSQL { psql -qAtX -v ON_ERROR_STOP=1 "$OWNER_DATABASE_URL"; }
  local pid=$PSQL_PID snapshot
  exec 3<&"${PSQL[0]}" 4>&"${PSQL[1]}"  # psql 退出后仍能读完它的输出
  echo "BEGIN ISOLATION LEVEL REPEATABLE READ; SELECT pg_export_snapshot();" >&4
  read -r -t 30 snapshot <&3
  pg_dump -Fc --snapshot="$snapshot" --file="$part/db.dump" "$OWNER_DATABASE_URL"
  echo "SELECT relname, (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I', relname), false, true, '')))[1]
        FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace ORDER BY 1;
        COMMIT;
        \\q" >&4
  cat <&3 > "$part/rows.txt"
  exec 3<&- 4>&-
  wait "$pid"
  tar -cf "$part/files.tar" -C /data .
  (cd "$part" && sha256sum db.dump rows.txt files.tar > SHA256SUMS && sha256sum --quiet -c SHA256SUMS)
  pg_restore --list "$part/db.dump" > /dev/null
  done_at=/backup/$at
  mv "$part" "$done_at"
  if [ -n "$BACKUP_REMOTE" ]; then
    rclone copy "$done_at" "sealed:$at"
    rclone check --one-way "$done_at" "sealed:$at"
    rclone delete --rmdirs --min-age 7d sealed:
  fi
  # 这一次成功以后，才删除过期的
  find /backup -mindepth 1 -maxdepth 1 -type d -name '20*' -mmin +$KEEP_MINUTES -exec rm -rf {} +
  date -Is > /backup/last-success
  echo "已备份 $at"
}

if [ "${1:-}" = daily ]; then
  while :; do
    now=$(date +%s) next=$(date -d "today 02:30" +%s)
    [ "$next" -gt "$now" ] || next=$(date -d "tomorrow 02:30" +%s)
    sleep $((next - now))
    bash "$0" || echo "备份失败，明天再试" >&2
  done
fi
once
