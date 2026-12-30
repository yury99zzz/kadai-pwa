#!/bin/sh
# SQLite のバックアップ（spec「運用・監視」）。
# 毎日1回 cron から呼び、7日分を残す。DB は WAL なので cp ではなく .backup を使う。
#
#   backup.sh           DB と .env（毎日）
#   backup.sh --full    授業資料も全部（アップデートのたび。日曜日は付けなくても全部）
#
#   crontab -e
#   30 4 * * * /home/ubuntu/kadai-pwa/scripts/backup.sh >> /var/log/kadai-backup.log 2>&1
set -eu

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$PROJECT_DIR/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUP_DIR/app-$STAMP.db"

# 書いている途中のものも、ほかの利用者に読ませない
umask 077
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

# 合言葉（VM の中だけに置く。復元に要るので、手元の PC にも控える）があれば、DB も .env も暗号化したものだけを残す。
# そのまま置くと、このフォルダが漏れた時に CANVAS_TOKEN_KEY とトークンが揃ってしまう
PASS_FILE="${ENV_BACKUP_PASSPHRASE_FILE:-/root/.kadai-backup-pass}"
PASS_ARG=""
if [ -r "$PASS_FILE" ] && [ -s "$PASS_FILE" ]; then
  PASS_ARG="file:$PASS_FILE"
elif [ -n "${ENV_BACKUP_PASSPHRASE:-}" ]; then
  PASS_ARG="env:ENV_BACKUP_PASSPHRASE"
fi

# $1 を暗号化して $2 に書き、元に戻せることを確かめる
encrypt() {
  openssl enc -aes-256-cbc -pbkdf2 -salt -in "$1" -out "$2" -pass "$PASS_ARG"
  openssl enc -d -aes-256-cbc -pbkdf2 -in "$2" -pass "$PASS_ARG" | cmp -s - "$1" || {
    echo "暗号化したファイルを元に戻せない。失敗として扱う" >&2
    rm -f "$2"
    exit 1
  }
  # 中身は暗号化済み。手元の PC が scp で取れるように読めるようにする
  chmod 644 "$2"
}

gzip -f "$OUT"
DB_FILE="$OUT.gz"
ENC_ENV=""
if [ -n "$PASS_ARG" ]; then
  encrypt "$OUT.gz" "$OUT.gz.enc"
  rm -f "$OUT.gz"
  DB_FILE="$OUT.gz.enc"
  ENC_ENV="$BACKUP_DIR/env-$STAMP.bak.enc"
  encrypt "$PROJECT_DIR/.env" "$ENC_ENV"
else
  cp "$PROJECT_DIR/.env" "$BACKUP_DIR/env-$STAMP.bak"
  echo "[$(date -Is)] 注意: DB と .env を暗号化せずに $BACKUP_DIR に置きました。" \
    "$PASS_FILE に合言葉を置くと暗号化して残します" >&2
fi
echo "[$(date -Is)] 作成: $DB_FILE ($(du -h "$DB_FILE" | cut -f1))"

# 古いものを消す
find "$BACKUP_DIR" \( -name 'app-*.db.gz' -o -name 'app-*.db.gz.enc' -o -name 'env-*.bak' -o -name 'env-*.bak.enc' \) \
  -mtime "+$KEEP_DAYS" -delete

# Oracle Object Storage にも送る（oci CLI を設定済みで、バケット名を渡した時だけ）
# DB と平文の .env を同じバケットに置くと CANVAS_TOKEN_KEY の暗号化の意味がなくなる（spec「セキュリティ・プライバシー」）。
# そのため .env は平文では送らず、ENV_BACKUP_PASSPHRASE_FILE（または ENV_BACKUP_PASSPHRASE）が
# 指定されている時だけ openssl で暗号化してから送る。
if [ -n "${OCI_BUCKET:-}" ] && command -v oci > /dev/null 2>&1; then
  oci os object put --bucket-name "$OCI_BUCKET" --file "$DB_FILE" \
    --name "db/$(basename "$DB_FILE")" --force > /dev/null
  echo "[$(date -Is)] Object Storage に DB を送信: $OCI_BUCKET"

  if [ -n "$ENC_ENV" ]; then
    oci os object put --bucket-name "$OCI_BUCKET" --file "$ENC_ENV" \
      --name "env/env-$STAMP.bak.enc" --force > /dev/null
    echo "[$(date -Is)] Object Storage に暗号化済み .env を送信: $OCI_BUCKET"
  else
    echo "[$(date -Is)] 注意: .env は平文では Object Storage に送りません（DB と同じ場所に置くと暗号化の意味がなくなるため）。" \
      "外にも残す場合は ENV_BACKUP_PASSPHRASE_FILE で暗号化して送るか、手元の PC に別に控えてください" >&2
  fi
fi

# 管理画面に出すため、GitHub まで届いた日時を DB に書く。書けなくてもバックアップは成功のまま
record_ok() {
  docker compose -f "$PROJECT_DIR/docker-compose.yml" exec -T backend python - "$1" <<'PY' \
    || echo "[$(date -Is)] 注意: バックアップの日時を管理画面用に記録できませんでした" >&2
import sqlite3, sys
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
db = sqlite3.connect('/data/app.db', timeout=5)
with db:
    db.execute("insert or replace into sync_state (key, value, updated_at) values (?, ?, ?)",
               (sys.argv[1], now.isoformat(), now.strftime('%Y-%m-%d %H:%M:%S.%f')))
PY
}

# 非公開の GitHub リポジトリにも置く。暗号化したものだけを送る（docs/deploy.md「9. バックアップ」）
if [ -n "$ENC_ENV" ] && [ -s /root/.kadai-github-token ] && [ -s /root/.kadai-github-repo ]; then
  SEND="$PROJECT_DIR/scripts/backup_to_github.py"
  python3 "$SEND" data "$DB_FILE" "$ENC_ENV"
  if [ "${1:-}" = "--full" ] || [ "$(date +%u)" = 7 ]; then
    MATERIALS="$(docker volume inspect -f '{{.Mountpoint}}' kadai-pwa_db_data)/materials"
    BACKUP_DIR="$BACKUP_DIR" python3 "$SEND" materials "$MATERIALS"
    record_ok backup_full_ok_at
  fi
  record_ok backup_last_ok_at
else
  # VM の中にしか残っていない。VM が壊れると DB と .env（暗号化の鍵・VAPID 鍵）を同時に失う
  echo "[$(date -Is)] 注意: GitHub へ送る設定がないので、バックアップは VM の中だけです（docs/deploy.md「9. バックアップ」）" >&2
fi

echo "[$(date -Is)] バックアップ完了"
