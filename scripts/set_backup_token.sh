#!/bin/sh
# GitHub のバックアップ用トークンを VM に置き、すぐ1回全部送って確かめる。運用者が自分で動かす：
#   ssh -t -i ~/.ssh/oracle_kadai_pwa ubuntu@<IP> "sudo kadai-pwa/scripts/set_backup_token.sh"
# トークンは画面にもコマンドの履歴にも出ない。送れなかったら保存しない（前のものに戻す）。
set -eu
umask 077
DIR="$(cd "$(dirname "$0")" && pwd)"
FILE=/root/.kadai-github-token
[ -s /root/.kadai-github-repo ] || { echo "/root/.kadai-github-repo に置き場所（owner/name）がない" >&2; exit 1; }

printf 'トークンを貼り付けて Enter（画面には出ません）: '
trap 'stty echo 2>/dev/null || true' EXIT
stty -echo 2>/dev/null || true
read -r TOKEN
stty echo 2>/dev/null || true
echo
TOKEN="$(printf '%s' "$TOKEN" | tr -cd 'A-Za-z0-9_')"
# どのリポジトリにも届く古い形式（ghp_）は受け取らない
case "$TOKEN" in github_pat_*) ;; *) echo "github_pat_ で始まるトークンではありません。保存しませんでした" >&2; exit 1 ;; esac

OLD=""
[ -s "$FILE" ] && OLD="$(cat "$FILE")"
printf '%s\n' "$TOKEN" > "$FILE"
chmod 600 "$FILE"
echo "確かめるため、全部を1回送ります（5分ほど）"
if "$DIR/backup.sh" --full; then
  echo "成功：これから毎日、自動で GitHub に送ります"
else
  if [ -n "$OLD" ]; then printf '%s\n' "$OLD" > "$FILE"; else rm -f "$FILE"; fi
  echo "送れませんでした。トークンは保存していません。対象のリポジトリと「Contents: Read and write」を確かめてください" >&2
  exit 1
fi
