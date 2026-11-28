#!/bin/bash
# Публикация готовой версии на GitHub: открытый репозиторий ТОЛЬКО с релизами (без кода) — gelen777/TenderBot-releases.
# Программа на ПК и приложение на телефоне проверяют там последнюю версию и ставят её только при совпадении SHA-256.
# Запуск после build/make_release.sh:   build/publish_github.sh            (нужен gh с доступом к репозиторию релизов)
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="${UPDATE_REPO:-gelen777/TenderBot-releases}"
VER="$(tr -d ' \r\n' < app/version.txt)"
OUT="build/out"
STAGE="$(mktemp -d)"
cp "$OUT/TenderBot_Setup.exe" "$STAGE/TenderBot_Setup_${VER}.exe"
cp "$OUT/TenderBot_${VER}.apk" "$STAGE/TenderBot_${VER}.apk"
( cd "$STAGE" && sha256sum "TenderBot_Setup_${VER}.exe" "TenderBot_${VER}.apk" > SHA256SUMS.txt )
NOTES="${NOTES:-$(git log -1 --pretty=%s)}"
echo "Публикую v${VER} в ${REPO}…"
gh release create "v${VER}" --repo "$REPO" --title "TenderBot ${VER}" --notes "$NOTES" \
  "$STAGE/TenderBot_Setup_${VER}.exe" "$STAGE/TenderBot_${VER}.apk" "$STAGE/SHA256SUMS.txt"
cat "$STAGE/SHA256SUMS.txt"
rm -rf "$STAGE"
echo "Готово: https://github.com/${REPO}/releases/tag/v${VER}"
