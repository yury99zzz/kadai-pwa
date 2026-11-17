#!/bin/sh
# SQLite のバックアップ（spec「運用・監視」）。
# 毎日1回 cron から呼び、7日分を残す。DB は WAL なので cp ではなく .backup を使う。
#
#   crontab -e
#   30 4 * * * /home/ubuntu/kadai-pwa/scripts/backup.sh >> /var/log/kadai-backup.log 2>&1
set -eu

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$PROJECT_DIR/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUP_DIR/app-$STAMP.db"

mkdir -p "$BACKUP_DIR"

echo "[$(date -Is)] バックアップ開始"

# backend コンテナの中の /data/app.db を .backup で吸い出す
docker compose -f "$PROJECT_DIR/docker-compose.yml" exec -T backend \
  sh -c "python - <<'PY'
import sqlite3, sys
src = sqlite3.connect('/data/app.db')
dst = sqlite3.connect('/tmp/backup.db')
with dst:
    src.backup(dst)
dst.close(); src.close()
PY
cat /tmp/backup.db && rm -f /tmp/backup.db" > "$OUT"

if [ ! -s "$OUT" ]; then
  echo "バックアップが空。失敗として扱う" >&2
  rm -f "$OUT"
  exit 1
fi

gzip -f "$OUT"
echo "[$(date -Is)] 作成: $OUT.gz ($(du -h "$OUT.gz" | cut -f1))"

# 7日より古いものを消す
find "$BACKUP_DIR" -name 'app-*.db.gz' -mtime "+$KEEP_DAYS" -delete

# .env（VAPID 鍵を含む）も一緒に残す。VM が壊れた時にこれがないと復元できない
cp "$PROJECT_DIR/.env" "$BACKUP_DIR/env-$STAMP.bak"
chmod 600 "$BACKUP_DIR"/env-*.bak
find "$BACKUP_DIR" -name 'env-*.bak' -mtime "+$KEEP_DAYS" -delete

# Oracle Object Storage にも送る（oci CLI を設定済みで、バケット名を渡した時だけ）
if [ -n "${OCI_BUCKET:-}" ] && command -v oci > /dev/null 2>&1; then
  oci os object put --bucket-name "$OCI_BUCKET" --file "$OUT.gz" \
    --name "db/app-$STAMP.db.gz" --force > /dev/null
  oci os object put --bucket-name "$OCI_BUCKET" --file "$BACKUP_DIR/env-$STAMP.bak" \
    --name "env/env-$STAMP.bak" --force > /dev/null
  echo "[$(date -Is)] Object Storage に送信: $OCI_BUCKET"
else
  # VM の中にしか残っていない。VM が壊れると DB と .env（暗号化の鍵・VAPID 鍵）を同時に失う
  echo "[$(date -Is)] 注意: バックアップは VM の中にしかありません。OCI_BUCKET を渡して外にも送るか、" \
    "手元の PC に定期的に写してください（docs/deploy.md「9. バックアップ」）" >&2
fi

echo "[$(date -Is)] バックアップ完了"
