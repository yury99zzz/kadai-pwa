#!/bin/sh
# GitHub Actions が作った署名済み IPA（暗号化済み）を取ってきて、手元の鍵で元に戻す。
#
#   sh scripts/fetch_ipa.sh [run の番号]     # 省略すると、最後に成功した iOS Build
#
# 出力: .certs/ipa/Kadai-Signed.ipa（Git 対象外）
set -eu
cd "$(git rev-parse --show-toplevel)"
REPO=${GH_REPO:-$(git remote get-url github | sed -E 's#.*github.com[:/]##; s#\.git$##')}
RUN=${1:-$(gh run list -R "$REPO" --workflow ios-build.yml --status success --limit 1 --json databaseId -q '.[0].databaseId')}
KEY=.certs/ipa-key/private.pem
[ -r "$KEY" ] || { echo "$KEY がありません" >&2; exit 1; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
gh run download "$RUN" -R "$REPO" -n Kadai-Signed-IPA-Encrypted -D "$TMP"
mkdir -p .certs/ipa
openssl smime -decrypt -binary -inform DER -in "$TMP/Kadai-Signed.ipa.enc" -inkey "$KEY" -out .certs/ipa/Kadai-Signed.ipa
echo "できた: .certs/ipa/Kadai-Signed.ipa（run $RUN）"
