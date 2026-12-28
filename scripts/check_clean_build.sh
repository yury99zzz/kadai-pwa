#!/bin/sh
# コミット済みの内容（HEAD）だけを取り出して、型検査とテストが通るか確認する。
#
# 目的: 作業フォルダに未コミットのファイルが残っているせいで「手元では通るが、コミットだけだとビルドできない」
# 事故（2026-12-01 の summarizeCorrectAnswers）を、push／デプロイの前に見つける。
#
#   sh scripts/check_clean_build.sh            # frontend（tsc + vitest）と backend（pytest）
#   sh scripts/check_clean_build.sh frontend   # frontend だけ
#   sh scripts/check_clean_build.sh backend    # backend だけ
#
# 前提: frontend/node_modules と backend/.venv（または環境変数 PYTHON）が作業フォルダにあること。
# 依存は作業フォルダのものを使い、ソースは HEAD の内容だけを使う。
set -eu

REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
TARGET=${1:-all}
case "$TARGET" in all | frontend | backend | ios) ;; *) echo "使い方: $0 [all|frontend|backend|ios]" >&2; exit 2 ;; esac

# 1) 未コミットの変更の警告（失敗にはしない。HEAD の検査は下で行う）
dirty=$(git status --porcelain --untracked-files=no)
stray=$(git ls-files --others --exclude-standard -- frontend/src backend/app backend/alembic backend/tests)
if [ -n "$dirty" ] || [ -n "$stray" ]; then
  echo "[警告] 未コミットの変更があります。HEAD に含まれないので、この検査には使いません:"
  [ -n "$dirty" ] && echo "$dirty"
  [ -n "$stray" ] && echo "$stray" | sed 's/^/?? /'
  echo
fi

# 2) HEAD を取り出す。frontend は frontend/ の下に置き、親の node_modules を辿れるようにする
WORK="$REPO/frontend/.clean-check"
BACK=$(mktemp -d)
cleanup() { rm -rf "$WORK" "$BACK"; }
trap cleanup EXIT INT TERM
rm -rf "$WORK"
mkdir -p "$WORK"
HEAD_SHA=$(git rev-parse --short HEAD)
echo "検査対象: HEAD ($HEAD_SHA)"

fail=0

if [ "$TARGET" = all ] || [ "$TARGET" = frontend ]; then
  if [ ! -d frontend/node_modules ]; then
    echo "[失敗] frontend/node_modules がありません。先に (cd frontend && npm ci) を実行してください" >&2
    exit 2
  fi
  git archive HEAD frontend | tar -x -C "$WORK"
  echo "== frontend: tsc =="
  (cd "$WORK/frontend" && node "$REPO/frontend/node_modules/typescript/bin/tsc" -b --noEmit) || { echo "[失敗] frontend の型検査"; fail=1; }
  echo "== frontend: vitest =="
  (cd "$WORK/frontend" && node "$REPO/frontend/node_modules/vitest/vitest.mjs" run) || { echo "[失敗] frontend のテスト"; fail=1; }
fi

if [ "$TARGET" = all ] || [ "$TARGET" = backend ]; then
  PY=${PYTHON:-}
  if [ -z "$PY" ]; then
    for c in backend/.venv/Scripts/python.exe backend/.venv/bin/python; do
      [ -x "$c" ] && PY="$REPO/$c" && break
    done
  fi
  if [ -z "$PY" ]; then
    echo "[失敗] backend/.venv が見つかりません。PYTHON=<python のパス> で指定してください" >&2
    exit 2
  fi
  # 小テストの状態表は KadaiCore のテストと共用する
  git archive HEAD backend scripts Caddyfile docker-compose.yml ios/KadaiApp/App/AppServices.swift ios/Packages/KadaiCore/Tests/KadaiCoreTests/Fixtures | tar -x -C "$BACK"
  echo "== backend: pytest =="
  (cd "$BACK/backend" && "$PY" -m pytest -q -p no:cacheprovider) || { echo "[失敗] backend のテスト"; fail=1; }
fi

# 3) iOS（KadaiCore）。swift がある環境（macOS など）だけ。Windows では何もしない（CI の macOS ランナーで実行される）
if [ "$TARGET" = all ] || [ "$TARGET" = ios ]; then
  if command -v swift >/dev/null 2>&1; then
    IOSDIR=$(mktemp -d)
    git archive HEAD ios | tar -x -C "$IOSDIR"
    echo "== ios: swift test (KadaiCore) =="
    (cd "$IOSDIR" && swift test --package-path ios/Packages/KadaiCore) || { echo "[失敗] KadaiCore のテスト"; fail=1; }
    rm -rf "$IOSDIR"
  else
    echo "== ios: swift が無いのでスキップ（GitHub Actions の iOS Build で swift test が走ります） =="
  fi
fi

if [ "$fail" -ne 0 ]; then
  echo
  echo "HEAD ($HEAD_SHA) だけでは検査に通りません。コミット漏れ（git status の ?? や M）がないか確認してください。"
  exit 1
fi
echo
echo "OK: HEAD ($HEAD_SHA) だけで型検査・テストが通りました"
