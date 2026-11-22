#!/usr/bin/env bash
# Готовит встроенный Python для Windows в build/stage/python (делается один раз).
# Нужны: curl, tar, python3 с pip (на Linux тоже можно — пакеты качаются для win_amd64).
set -euo pipefail
cd "$(dirname "$0")"
PYVER="${PYVER:-3.12}"
mkdir -p stage
if [ ! -f stage/python/python.exe ]; then
  echo "Скачиваю python-build-standalone $PYVER для Windows…"
  URL=$(curl -s https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest \
    | python3 -c "import json,sys;a=json.load(sys.stdin)['assets'];print(next(x['browser_download_url'] for x in a if x['name'].startswith('cpython-$PYVER') and 'x86_64-pc-windows-msvc-install_only.tar.gz' in x['name']))")
  curl -L "$URL" -o /tmp/py.tar.gz
  tar -xzf /tmp/py.tar.gz -C stage
fi
cp stage/python/pythonw.exe stage/python/tenderbot-engine.exe   # имя процесса в диспетчере задач
python3 -m pip install --upgrade --target stage/python/Lib/site-packages \
  --platform win_amd64 --python-version "$PYVER" --only-binary=:all: -r requirements-windows.txt
echo "Готово: stage/python"
