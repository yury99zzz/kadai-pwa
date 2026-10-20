#!/bin/sh
# コンテナ起動時に必ずマイグレーションを当ててから起動する
# （旧botではテーブルが作られず送信が静かに失敗した。spec「旧botからの教訓」）
set -e

echo "alembic upgrade head ..."
alembic upgrade head

# ワーカーは1つ。増やすとスケジューラが多重に動いて通知が二重になる
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
