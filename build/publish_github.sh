#!/bin/bash
# Публикация обновления на GitHub — открытый репозиторий ТОЛЬКО с готовыми файлами (без кода): gelen777/TenderBot-releases.
#   files/TenderBot_Update_<в>.exe — маленькое обновление программы на ПК (только папка app, ставится поверх)
#   files/TenderBot_<в>.apk        — приложение для телефона
#   latest.json                    — версия, что нового и SHA-256 файлов (программа и телефон ставят только при совпадении)
# Запуск после build/make_release.sh (и make_update.sh):   build/publish_github.sh [папка клона TenderBot-releases]
set -euo pipefail
cd "$(dirname "$0")/.."
REL="${1:-${RELEASES_DIR:-../tenderbot-releases}}"
VER="$(tr -d ' \r\n' < app/version.txt)"
UPD="build/out/TenderBot_Update_${VER}.exe"
APK="build/out/TenderBot_${VER}.apk"
[ -f "$UPD" ] || build/make_update.sh >/dev/null
[ -f "$APK" ] || { echo "Нет $APK — сначала build/make_release.sh"; exit 1; }
git -C "$REL" pull -q --ff-only origin main || true
mkdir -p "$REL/files"
cp "$UPD" "$APK" "$REL/files/"
NOTES="${NOTES:-$(git log -1 --pretty=%s)}"
python3 - "$REL" "$VER" "$NOTES" <<'PY'
import hashlib, json, os, sys, time, re
rel, ver, notes = sys.argv[1:4]
f = lambda n: {"name": n, "size": os.path.getsize(os.path.join(rel, "files", n)),
               "sha256": hashlib.sha256(open(os.path.join(rel, "files", n), "rb").read()).hexdigest()}
m = {"version": ver, "date": time.strftime("%d.%m.%Y %H:%M"), "notes": notes,
     "exe": f(f"TenderBot_Update_{ver}.exe"), "apk": f(f"TenderBot_{ver}.apk")}
json.dump(m, open(os.path.join(rel, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
# в папке оставляем файлы трёх последних версий
vt = lambda n: tuple(int(x) for x in re.findall(r"\d+", n)[:3])
names = sorted(os.listdir(os.path.join(rel, "files")), key=vt)
vers = sorted({vt(n) for n in names})[-3:]
for n in names:
    if vt(n) not in vers:
        os.remove(os.path.join(rel, "files", n))
print(json.dumps(m, ensure_ascii=False, indent=2))
PY
cd "$REL"
git add -A
git -c user.name="TenderBot release" -c user.email="noreply@anthropic.com" commit -qm "TenderBot ${VER}: ${NOTES}"
git push -q origin main
echo "Опубликовано: https://github.com/gelen777/TenderBot-releases (версия ${VER})"
