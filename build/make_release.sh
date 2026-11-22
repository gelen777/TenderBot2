#!/usr/bin/env bash
# Собирает выпуск: APK для Android + установщик Windows. Результат — build/out/.
# Требуется: makensis, aapt, javac, dalvik-exchange (или dx), zipalign, apksigner,
#            готовый build/stage/python (см. prepare_runtime.sh) и ключ подписи APK в secrets/.
set -euo pipefail
cd "$(dirname "$0")/.."
VER=$(cat app/version.txt)
KS="${APK_KEYSTORE:-secrets/tenderbot.keystore}"
KSPASS="${APK_KEYSTORE_PASS:?Укажите пароль ключа подписи: export APK_KEYSTORE_PASS=...}"
echo "== TenderBot $VER =="
# --- Android ---
J=$(ls -d /usr/lib/android-sdk/platforms/android-23/android.jar)
rm -rf android/build && mkdir -p android/build/gen android/build/classes
aapt package -f -m -J android/build/gen -M android/AndroidManifest.xml -S android/res -I "$J"
javac -encoding UTF-8 --release 8 -classpath "$J" -d android/build/classes android/src/kg/tenderbot/app/*.java android/build/gen/kg/tenderbot/app/R.java
(command -v dalvik-exchange >/dev/null && dalvik-exchange --dex --output=android/build/classes.dex android/build/classes) \
  || "$(ls /usr/lib/android-sdk/build-tools/*/dx | head -1)" --dex --output=android/build/classes.dex android/build/classes
aapt package -f -M android/AndroidManifest.xml -S android/res -I "$J" -F android/build/app.unaligned.apk
(cd android/build && aapt add app.unaligned.apk classes.dex >/dev/null && zipalign -f 4 app.unaligned.apk app.aligned.apk)
apksigner sign --ks "$KS" --ks-pass "pass:$KSPASS" --out android/build/TenderBot.apk android/build/app.aligned.apk
# --- Windows ---
rm -rf build/stage/app && cp -r app build/stage/app && find build/stage/app -name __pycache__ -prune -exec rm -rf {} +
cp android/build/TenderBot.apk build/stage/TenderBot.apk
cp build/TenderBot.ico "build/ИНСТРУКЦИЯ.txt" build/stage/
touch build/stage/installed.flag
sed -i "s/!define VER \".*\"/!define VER \"$VER\"/" build/installer.nsi
(cd build && LC_ALL=C.UTF-8 makensis -V2 launcher.nsi && LC_ALL=C.UTF-8 makensis -V2 installer.nsi)
mkdir -p build/out && rm -f build/out/*
mv build/TenderBot_Setup.exe build/out/
(cd build/out && zip -q "TenderBot_Setup_$VER.zip" TenderBot_Setup.exe)
cp android/build/TenderBot.apk "build/out/TenderBot_$VER.apk"
# проверка: в установщик не попал закрытый ключ лицензий
if 7z l build/out/TenderBot_Setup.exe | grep -qi "license_private"; then echo "ОШИБКА: в установщике закрытый ключ!"; exit 1; fi
ls -la build/out
