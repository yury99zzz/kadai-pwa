#!/bin/sh
# 画面だけを、前のデザインと新しいデザインで入れ替える（VM で動かす。数秒。サーバー側の処理は止めない）。
#
#   sudo ./scripts/switch_design.sh old   前のデザイン（2026-12-24 までの本番）へ戻す
#   sudo ./scripts/switch_design.sh new   新しいデザインにする
#
# 2つの画面は、イメージの印 kadai-pwa-frontend:old-design と :new-design で残してある（消さない）。
# 新しいデザインを直してデプロイした後は、印を付け直す：
#   sudo docker tag kadai-pwa-frontend:latest kadai-pwa-frontend:new-design
# old にしている間に `docker compose up -d --build` をすると、新しいデザインに戻る。
set -eu

case "${1:-}" in
  old | new) ;;
  *)
    echo "使い方: sudo $0 old|new" >&2
    exit 2
    ;;
esac

IMAGE="kadai-pwa-frontend:$1-design"
docker image inspect "$IMAGE" > /dev/null || {
  echo "$IMAGE がない。何も変えていません" >&2
  exit 1
}

# 作り直しのない `docker compose up -d` でも、選んだほうのままにする
docker tag "$IMAGE" kadai-pwa-frontend:latest
# 画面の置き場だけに写す。backend・caddy・bark には触らない
docker run --rm -v kadai-pwa_web:/out "$IMAGE"
echo "切り替えた: $1"
