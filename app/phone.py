"""Доступ к программе с телефона — по Wi-Fi и через интернет (см. tunnel.py).

Включается вручную. Отдельный порт (8766) слушает локальную сеть; каждый запрос
с телефона должен нести секретный ключ (cookie), который выдаётся только после
ввода 6-значного кода, показанного на компьютере. Без кода — только страница входа.
"""
from __future__ import annotations

import io
import json
import os
import secrets
import socket
import threading
import time

PHONE_PORT = int(os.environ.get("TENDERBOT_PHONE_PORT", 8766))
COOKIE = "tbk"


class PhoneAccess:
    def __init__(self, app, data_dir):
        self.app = app
        self.file = os.path.join(data_dir, "phone.json")
        self.cfg = self._load()
        self.server = None
        self.thread = None
        self.fails: dict[str, list[float]] = {}
        if self.cfg.get("enabled"):
            try:
                self.start()
            except Exception:
                self.cfg["enabled"] = False

    # ---------- настройки ----------
    def _load(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"enabled": False}

    def _save(self):
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f)

    def new_code(self):
        self.cfg["code"] = f"{secrets.randbelow(1000000):06d}"
        self.cfg["token"] = secrets.token_urlsafe(32)  # старые телефоны теряют доступ
        self.cfg["pair"] = secrets.token_urlsafe(24)   # длинный ключ для ссылки/QR
        self.cfg.setdefault("link_id", secrets.token_urlsafe(18))
        self.cfg.setdefault("relay_key", secrets.token_urlsafe(24))
        self._save()

    def ensure_ids(self):
        changed = False
        for k, n in (("pair", 24), ("link_id", 18), ("relay_key", 24)):
            if not self.cfg.get(k):
                self.cfg[k] = secrets.token_urlsafe(n)
                changed = True
        if changed:
            self._save()

    def set_opt(self, **kw):
        self.cfg.update(kw)
        self._save()

    # ---------- сервер ----------
    def start(self):
        if not self.cfg.get("code"):
            self.new_code()
        if self.server is None:
            from werkzeug.serving import make_server
            self.server = make_server("0.0.0.0", PHONE_PORT, self.app, threaded=True)
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
        self.cfg["enabled"] = True
        self._save()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server = None
        self.cfg["enabled"] = False
        self._save()

    @property
    def enabled(self):
        return bool(self.cfg.get("enabled")) and self.server is not None

    # ---------- адреса и QR ----------
    @staticmethod
    def local_ips():
        ips = []
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ips.append(s.getsockname()[0])
            s.close()
        except Exception:
            pass
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if ip not in ips and not ip.startswith("127."):
                    ips.append(ip)
        except Exception:
            pass
        return [ip for ip in ips if ip.startswith(("192.168.", "10.", "172."))] or ips

    def lan_urls(self):
        return [f"http://{ip}:{PHONE_PORT}" for ip in self.local_ips()]

    def connect_link(self, base: str) -> str:
        """Ссылка-приглашение: открывает приложение (или браузер) и входит без ввода кода."""
        from urllib.parse import quote
        self.ensure_ids()
        return f"{base}/m/connect?pair={quote(self.cfg['pair'])}"

    def info(self, inet_url: str = "", inet: dict | None = None):
        ips = self.local_ips()
        addr = [f"{ip}:{PHONE_PORT}" for ip in ips]
        qr, qr_apk, qr_inet, link_inet = "", "", "", ""
        if self.enabled and ips:
            qr = qr_svg(self.connect_link(f"http://{ips[0]}:{PHONE_PORT}"))
            qr_apk = qr_svg(f"http://{ips[0]}:{PHONE_PORT}/TenderBot.apk")
        if self.enabled and inet_url:
            link_inet = self.connect_link(inet_url)
            qr_inet = qr_svg(link_inet)
        return {"enabled": self.enabled, "port": PHONE_PORT, "addresses": addr,
                "code": self.cfg.get("code", "") if self.enabled else "", "qr": qr, "qr_apk": qr_apk,
                "inet_on": bool(self.cfg.get("inet")), "fixed_url": self.cfg.get("fixed_url", ""),
                "inet_url": inet_url if self.enabled else "", "qr_inet": qr_inet, "link_inet": link_inet,
                "inet": inet or {}}

    # ---------- проверка запросов ----------
    def is_remote(self, request) -> bool:
        """Всё, что пришло не из окна программы на этом компьютере, — «с телефона».
        Через интернет-туннель запрос приходит с 127.0.0.1, поэтому смотрим и на порт
        сервера, и на заголовки прокси, и на имя хоста."""
        env = request.environ
        if str(env.get("SERVER_PORT", "")) == str(PHONE_PORT):
            return True
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return True
        if any(h in request.headers for h in ("Cf-Connecting-Ip", "Cf-Ray", "X-Forwarded-For", "X-Forwarded-Host")):
            return True
        host = request.host.rsplit(":", 1)[0].strip("[]").lower()
        return host not in ("127.0.0.1", "localhost", "::1")

    @staticmethod
    def via_internet(request) -> bool:
        """Запрос пришёл через интернет-туннель (а не напрямую по Wi-Fi)."""
        return request.remote_addr in ("127.0.0.1", "::1") or "Cf-Connecting-Ip" in request.headers

    def try_pair(self, request, pair: str) -> bool:
        # ключ ссылки длинный и случайный — подобрать нельзя, поэтому без блокировок
        return bool(pair) and bool(self.cfg.get("pair")) and secrets.compare_digest(pair.strip(), self.cfg["pair"])

    def _key(self, request):
        # через туннель все приходят с 127.0.0.1 — тогда лимит общий на всех (так надёжнее)
        return request.remote_addr or "?"


    extra_token = None   # ключ телефона того же аккаунта (задаёт server.py)

    def authorized(self, request) -> bool:
        got = request.cookies.get(COOKIE, "")
        tok = self.cfg.get("token")
        if tok and got and secrets.compare_digest(got, tok):
            return True
        acc = self.extra_token() if self.extra_token else ""
        return bool(acc) and bool(got) and secrets.compare_digest(got, acc)

    def try_code(self, request, code: str) -> bool:
        ip = self._key(request)
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < 300]
        self.fails[ip] = recent
        if len(recent) >= 5:
            return False
        if code and self.cfg.get("code") and secrets.compare_digest(code.strip(), self.cfg["code"]):
            self.fails.pop(ip, None)
            return True
        self.fails[ip].append(now)
        return False

    def blocked(self, request) -> bool:
        now = time.time()
        return len([t for t in self.fails.get(self._key(request), []) if now - t < 300]) >= 5


def qr_svg(text: str) -> str:
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode("utf-8")
    except Exception:
        return ""


LOGIN_HTML = """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#17231f"><title>TenderBot — вход</title>
<style>body{margin:0;font:16px/1.5 system-ui,sans-serif;background:#17231f;color:#fff;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box}
.c{width:100%;max-width:380px}h1{font-size:28px;margin:0 0 6px}h1 span{color:#7fd1b4}p{color:#b9c6c1;margin:0 0 22px}
input{width:100%;box-sizing:border-box;font-size:32px;letter-spacing:10px;text-align:center;padding:14px;border-radius:12px;border:0;margin-bottom:14px}
button{width:100%;font-size:18px;font-weight:700;padding:16px;border:0;border-radius:12px;background:#2e9b78;color:#fff}
.e{background:#5a1e1a;padding:10px 14px;border-radius:10px;margin-bottom:14px}</style></head>
<body><form class="c" method="post" action="/m/login"><h1>Tender<span>Bot</span></h1>
<p>Введите 6-значный код. Он показан в программе на компьютере: «Настройки» → «Телефон» → «Код доступа».</p>
__ERR__<input name="code" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="one-time-code" autofocus placeholder="••••••">
<button type="submit">Войти</button></form></body></html>"""
