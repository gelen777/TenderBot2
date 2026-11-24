#!/usr/bin/env bash
# Небольшое обновление для уже установленного TenderBot: только код (папка app), без Python и APK.
# Нужен только makensis. Результат: build/out/TenderBot_Update_<версия>.exe
set -euo pipefail
cd "$(dirname "$0")/.."
VER=$(cat app/version.txt)
rm -rf build/upd && mkdir -p build/upd
cp -r app build/upd/app && find build/upd/app -name __pycache__ -prune -exec rm -rf {} +
(cd build && LC_ALL=C.UTF-8 makensis -V2 -DVER="$VER" update.nsi)
mkdir -p build/out
mv build/TenderBot_Update.exe "build/out/TenderBot_Update_$VER.exe"
if 7z l "build/out/TenderBot_Update_$VER.exe" | grep -qi "license_private"; then echo "ОШИБКА: закрытый ключ в обновлении!"; exit 1; fi
rm -rf build/upd
ls -la build/out
