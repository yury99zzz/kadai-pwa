#!/bin/sh
# デザイン比較の撮影（macOS 上で実行。コードは変えない）。
# 1 回のビルドで、今のデザイン（Before）と試作 A〜E を同じ条件で撮る。
#   sh scripts/capture_prototypes.sh            # 全部
#   sh scripts/capture_prototypes.sh shots      # ビルド済みで、静止画だけ
#   sh scripts/capture_prototypes.sh videos     # ビルド済みで、動画だけ
# 出力：captures/shots/*.png、captures/videos/*.mp4、captures/compare/*.png（ffmpeg がある時）
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/captures"
DERIVED="$ROOT/captures/build"
APP_ID=jp.ac.nu.cit.kadai.app
DEVICE_NAME="${DEVICE_NAME:-iPhone 17 Pro}"
MODE="${1:-all}"
VARIANTS="A B C D E"
SCREENS="list detail calendar"
mkdir -p "$OUT/shots" "$OUT/videos" "$OUT/compare"

UDID=$(xcrun simctl list devices available | grep -m1 "$DEVICE_NAME (" | sed -E 's/.*\(([0-9A-F-]{36})\).*/\1/')
[ -n "$UDID" ] || { echo "Simulator がありません: $DEVICE_NAME"; exit 1; }
xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b >/dev/null
# 時刻と電池の表示をそろえる
xcrun simctl status_bar "$UDID" override --time 9:41 --batteryState charged --batteryLevel 100 --cellularBars 4 --wifiBars 3

if [ "$MODE" = all ]; then
  (cd "$ROOT/ios" && xcodegen generate)
  xcodebuild -project "$ROOT/ios/Kadai.xcodeproj" -scheme KadaiApp -configuration Debug \
    -destination "id=$UDID" -derivedDataPath "$DERIVED" CODE_SIGNING_ALLOWED=NO build \
    > "$OUT/build.log" 2>&1 || { grep -E "error:|warning: unable" "$OUT/build.log" | sort -u; exit 1; }
  xcrun simctl install "$UDID" "$DERIVED/Build/Products/Debug-iphonesimulator/KadaiApp.app"
fi

launch() {
  xcrun simctl launch --terminate-running-process "$UDID" "$APP_ID" -kadai-demo 1 "$@" >/dev/null
}

shoot() { # 名前 起動の引数...
  name=$1; shift
  launch "$@"
  sleep 4
  xcrun simctl io "$UDID" screenshot "$OUT/shots/$name.png" >/dev/null 2>&1
  echo "shot $name"
}

record() { # 名前 秒数 起動の引数...
  name=$1; seconds=$2; shift 2
  xcrun simctl io "$UDID" recordVideo --codec h264 --force "$OUT/videos/$name.mp4" >/dev/null 2>&1 &
  rec=$!
  sleep 1
  launch "$@"
  sleep "$seconds"
  kill -INT "$rec"
  wait "$rec" 2>/dev/null || true
  echo "video $name"
}

if [ "$MODE" = all ] || [ "$MODE" = shots ]; then
  for scheme in dark light; do
    xcrun simctl ui "$UDID" appearance "$scheme"
    # 今のデザイン（アプリの既定の色はダーク。ライトはメニューの設定で変える）
    xcrun simctl spawn "$UDID" defaults write "$APP_ID" appearance "$scheme"
    shoot "before-list-$scheme"
    shoot "before-detail-$scheme" -kadai-link "kadai://assignment/assignment:1"
    shoot "before-calendar-$scheme" -kadai-link kadai://calendar
    for v in $VARIANTS; do
      for s in $SCREENS; do
        shoot "$v-$s-$scheme" -kadai-proto "$v" -kadai-proto-screen "$s" -kadai-proto-scheme "$scheme" -kadai-proto-chrome NO
      done
    done
  done
fi

if [ "$MODE" = all ] || [ "$MODE" = videos ]; then
  xcrun simctl ui "$UDID" appearance dark
  for v in $VARIANTS; do
    record "$v-flow" 30 -kadai-proto "$v" -kadai-proto-scheme dark -kadai-proto-chrome NO -kadai-proto-autoplay YES
  done
fi

# 横に並べた比較の画像（左から 今・A・B・C・D・E）
if command -v ffmpeg >/dev/null 2>&1 && [ "$MODE" != videos ]; then
  for scheme in dark light; do
    for s in $SCREENS; do
      set --
      for k in before A B C D E; do set -- "$@" -i "$OUT/shots/$k-$s-$scheme.png"; done
      ffmpeg -loglevel error -y "$@" -filter_complex \
        "[0]scale=402:-1,pad=414:ih:0:0:gray[a];[1]scale=402:-1,pad=414:ih:0:0:gray[b];[2]scale=402:-1,pad=414:ih:0:0:gray[c];[3]scale=402:-1,pad=414:ih:0:0:gray[d];[4]scale=402:-1,pad=414:ih:0:0:gray[e];[5]scale=402:-1[f];[a][b][c][d][e][f]hstack=inputs=6" \
        -frames:v 1 "$OUT/compare/$s-$scheme.png" || echo "比較画像を作れませんでした: $s-$scheme"
    done
  done
fi

echo "done: $OUT"
