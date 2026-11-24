"""Доступ с телефона через интернет (без общей сети Wi-Fi).

Запускает cloudflared («быстрый туннель» Cloudflare, бесплатно, без регистрации):
он даёт адрес вида https://слова.trycloudflare.com, который ведёт на порт телефона
(8766) этого компьютера. Наружу открывается только то же, что и по Wi-Fi:
страница входа по коду и программа для телефона с ключом доступа.

Адрес быстрого туннеля меняется при каждом перезапуске. Телефон узнаёт новый адрес
сам: по Wi-Fi (дома/в офисе), через ваш сервер поддержки (если он настроен)
или по сообщению в Telegram. Если у вас есть свой домен в Cloudflare — можно
указать постоянный адрес, тогда он не меняется.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time

URL_RX = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
REG_RX = re.compile(r"Registered tunnel connection|Connection [0-9a-f-]+ registered", re.I)
PROTOCOLS = ("http2", "quic")   # http2 идёт по обычному HTTPS (TCP 443) — работает почти в любой сети;
                                # quic (UDP) часто закрыт у провайдеров — только как запасной
DL_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class Tunnel:
    def __init__(self, tools_dir: str, port: int, on_url=None):
        self.tools_dir = tools_dir
        self.port = port
        self.on_url = on_url          # вызывается с новым адресом
        self.proc = None
        self.url = ""
        self.state = "off"            # off | download | starting | on | error
        self.error = ""
        self.progress = 0
        self._want = False
        self._lock = threading.Lock()
        self._thread = None
        self._gen = 0                 # номер запуска: старый поток после «стоп» ничего не трогает
        self.proto_i = 0
        self.reg_timeout = 45
        self.checked = ""             # "" — не проверяли, "ok" — адрес открывается из интернета, "fail" — нет
        self.check_note = ""

    # ---------- где взять cloudflared ----------
    def exe(self) -> str:
        name = "cloudflared.exe" if os.name == "nt" else "cloudflared"
        cands = [os.path.join(self.tools_dir, name), shutil.which("cloudflared") or ""]
        if os.name == "nt":
            for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
                if base:
                    cands.append(os.path.join(base, "cloudflared", "cloudflared.exe"))
        for c in cands:
            if c and os.path.isfile(c):
                return c
        return ""

    def _download(self):
        import requests
        os.makedirs(self.tools_dir, exist_ok=True)
        dst = os.path.join(self.tools_dir, "cloudflared.exe")
        tmp = dst + ".part"
        self.state, self.progress = "download", 0
        with requests.get(DL_URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            got = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    if not self._want:
                        raise RuntimeError("отменено")
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        self.progress = int(got * 100 / total)
        with open(tmp, "rb") as f:
            head = f.read(2)
        if head != b"MZ" or os.path.getsize(tmp) < 5 * 1024 * 1024:
            os.remove(tmp)
            raise RuntimeError("скачался не тот файл")
        os.replace(tmp, dst)
        return dst

    # ---------- запуск / остановка ----------
    def start(self):
        with self._lock:
            self._want = True
            if self._thread and self._thread.is_alive() and getattr(self._thread, "gen", -1) == self._gen:
                return
            self.error = ""
            self._thread = threading.Thread(target=self._run, args=(self._gen,), daemon=True)
            self._thread.gen = self._gen
            self._thread.start()

    def stop(self):
        with self._lock:
            self._want = False
            self._gen += 1
            p = self.proc
            self.proc = None
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self.url, self.state = "", "off"
        try:
            os.remove(self._pidfile())
        except Exception:
            pass

    def _pidfile(self):
        return os.path.join(self.tools_dir, "tunnel.pid")

    def _kill_stale(self):
        """Если программа в прошлый раз закрылась аварийно — гасим оставшийся туннель
        (только свой, по сохранённому номеру процесса; чужой cloudflared не трогаем)."""
        try:
            pid = int(open(self._pidfile()).read().strip())
        except Exception:
            return
        try:
            if os.name == "nt":
                out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                                     capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout
                if "cloudflared" in out.lower():
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=10,
                                   creationflags=NO_WINDOW)
        except Exception:
            pass
        try:
            os.remove(self._pidfile())
        except Exception:
            pass

    def _selfcheck(self, url, gen):
        """Проверяем с этого компьютера, что адрес действительно открывается из интернета
        (новому адресу trycloudflare нужно до минуты, чтобы стать доступным)."""
        import requests
        self.checked, self.check_note = "", "Проверяю, открывается ли адрес из интернета…"
        last = ""
        for _ in range(18):
            if not self._alive(gen) or self.url != url:
                return
            try:
                r = requests.get(url + "/m/ping", timeout=10)
                if r.ok and "tenderbot" in r.text:
                    self.checked, self.check_note = "ok", ""
                    return
                last = f"ответ {r.status_code}"
            except Exception as e:
                last = e.__class__.__name__
            time.sleep(5)
        if self._alive(gen) and self.url == url:
            self.checked = "fail"
            self.check_note = ("Адрес выдан, но из интернета пока не открывается (" + last + "). "
                               "Обычно это проходит само за 1–2 минуты. Если нет — нажмите «Выключить» и «Включить» "
                               "доступ через интернет, проверьте антивирус/брандмауэр (разрешите cloudflared).")

    def _alive(self, gen):
        return self._want and gen == self._gen

    def _run(self, gen):
        delay = 5
        os.makedirs(self.tools_dir, exist_ok=True)
        self._kill_stale()
        while self._alive(gen):
            try:
                exe = self.exe()
                if not exe:
                    if os.name != "nt":
                        raise RuntimeError("cloudflared не установлен")
                    exe = self._download()
                if not self._alive(gen):
                    break
                self.state = "starting"
                self.checked, self.check_note = "", ""
                started = time.time()
                proto = PROTOCOLS[self.proto_i % len(PROTOCOLS)]
                p = subprocess.Popen(
                    [exe, "tunnel", "--no-autoupdate", "--protocol", proto, "--edge-ip-version", "auto",
                     "--url", f"http://127.0.0.1:{self.port}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                    creationflags=NO_WINDOW)
                self.proc = p
                if not self._alive(gen):      # пока запускали — нажали «выключить»
                    p.terminate()
                    break
                try:
                    with open(self._pidfile(), "w") as f:
                        f.write(str(p.pid))
                except Exception:
                    pass
                pending = {"url": ""}
                registered = {"ok": False}

                def watchdog(proc=p, g=gen):
                    # нет подключения к Cloudflare за 45 с — пробуем другой способ связи
                    time.sleep(self.reg_timeout)
                    if self._alive(g) and not registered["ok"] and proc.poll() is None and pending["url"]:
                        try:                       # вдруг подтверждение пишется иначе — проверим адрес напрямую
                            import requests
                            if "tenderbot" in requests.get(pending["url"] + "/m/ping", timeout=10).text:
                                registered["ok"] = True
                                self.url, self.state, self.error, self.checked = pending["url"], "on", "", "ok"
                                if self.on_url:
                                    threading.Thread(target=self.on_url, args=(self.url,), daemon=True).start()
                                return
                        except Exception:
                            pass
                    if self._alive(g) and not registered["ok"] and proc.poll() is None:
                        self.proto_i += 1
                        self.error = "Cloudflare не отвечает этим способом — пробую другой…"
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                threading.Thread(target=watchdog, daemon=True).start()
                for raw in iter(p.stderr.readline, b""):
                    line = raw.decode("utf-8", "replace")
                    m = URL_RX.search(line)
                    if m:
                        pending["url"] = m.group(0)
                    if REG_RX.search(line):
                        registered["ok"] = True
                    # «включено» — только когда Cloudflare подтвердил подключение, а не когда просто выдал адрес
                    if registered["ok"] and pending["url"] and pending["url"] != self.url and self._alive(gen):
                        self.url, self.state, self.error = pending["url"], "on", ""
                        delay = 5
                        threading.Thread(target=self._selfcheck, args=(self.url, gen), daemon=True).start()
                        if self.on_url:
                            threading.Thread(target=self.on_url, args=(self.url,), daemon=True).start()
                    if not self._alive(gen):
                        break
                p.wait()
                if self._alive(gen):
                    self.url = ""
                    self.state = "error"
                    if not registered["ok"]:
                        delay = 3
                        self.error = self.error or "Не удалось связаться с Cloudflare — пробую ещё раз…"
                    else:
                        self.error = "Связь с Cloudflare прервалась — переподключаюсь…"
                    if time.time() - started > 600:
                        delay = 5
            except Exception as e:
                if not self._alive(gen):
                    break
                self.state, self.url = "error", ""
                self.error = f"Не удалось включить доступ через интернет: {e}"
            if not self._alive(gen):
                break
            for _ in range(int(delay * 2)):   # спим короткими шагами, чтобы быстро реагировать на «выключить»
                if not self._alive(gen):
                    break
                time.sleep(0.5)
            delay = min(delay * 2, 300)
        if gen == self._gen:
            self.state = "off"

    def info(self):
        return {"state": self.state, "url": self.url, "error": self.error, "progress": self.progress,
                "checked": self.checked, "check_note": self.check_note,
                "protocol": PROTOCOLS[self.proto_i % len(PROTOCOLS)]}
