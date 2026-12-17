"""Вход в TenderBot по аккаунту (логин и пароль выдаёт владелец программы).

Как устроено — без своего сервера:
  • Список аккаунтов лежит в открытом репозитории обновлений (gelen777/TenderBot-releases, файл accounts.json).
    В нём нет паролей — только их стойкие хэши (PBKDF2-SHA256, 200 000 повторов, своя соль у каждого).
  • Список подписан закрытым ключом владельца. В программе — только открытый ключ: проверить подпись можно,
    подделать список или дописать себе аккаунт — нельзя.
  • Программа скачивает список при входе и потом раз в час. Отключённый (или удалённый из списка) аккаунт
    теряет доступ при следующей проверке.
  • Без интернета программа продолжает работать 7 дней с последней удачной проверки — чтобы клиента не выбивало,
    если пропала связь.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time

import requests

LIST_URLS = [
    "https://raw.githubusercontent.com/gelen777/TenderBot-releases/main/accounts.json",
    "https://github.com/gelen777/TenderBot-releases/raw/main/accounts.json",
    "https://cdn.jsdelivr.net/gh/gelen777/TenderBot-releases@main/accounts.json",   # зеркало; список подписан — подделать нельзя
]
OFFLINE_DAYS = 7
REFRESH_SEC = 3600

# Открытый ключ списка аккаунтов (пара к accounts_private.pem, который хранится только у владельца).
_PUB_N = int("0xb95950485b11eead03a83a8b33d3e315ef97616a00f8201a6b6374ed852d52c0d1ff0e0ead45440ff89bdd09e4ac5afd790bd92dbfcefd2145bbaf39b66948e7586d489140f9bfcee5a8640f6f09f7c5d6bbad162384fe94000e11550c154bcdf401da4264fcac41f6696d44aead4edae33adfb1005761756cea989b319e506232299c4dfdd688e105f65ebbe256a26c9433d99eb2d66e5f894d6bce337b5310682b27f535649294059a352d64d83779ae81bf6a4ed16452eb857a8da272417bea740cdae73c95ae820506d0248a68c74464f76a52576d7006c1b5376b022f326b8c8694dd9e337fe06b0035f12aeafd6b01356b159c1d8d3b6d25b0caa58bab", 16)
_PUB_E = 65537


def _verify(message: bytes, signature: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 / SHA-256, без сторонних библиотек."""
    try:
        k = (_PUB_N.bit_length() + 7) // 8
        if len(signature) != k:
            return False
        em = pow(int.from_bytes(signature, "big"), _PUB_E, _PUB_N).to_bytes(k, "big")
        prefix = bytes.fromhex("3031300d060960864801650304020105000420")
        expected = b"\x00\x01" + b"\xff" * (k - len(prefix) - 32 - 3) + b"\x00" + prefix + hashlib.sha256(message).digest()
        return hmac.compare_digest(em, expected)
    except Exception:
        return False


def canonical(doc: dict) -> bytes:
    """Что именно подписывается: весь список без поля sig, ключи по алфавиту."""
    body = {k: v for k, v in doc.items() if k != "sig"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def pw_hash(password: str, salt_hex: str, iters: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iters).hex()


def norm_login(s: str) -> str:
    return (s or "").strip().lower()


def link_key(password: str, login: str) -> str:
    """Общий секрет телефона и компьютера одного аккаунта. Считается из пароля при входе, в открытом списке его нет."""
    return hmac.new(password.encode("utf-8"), ("tenderbot-link:" + norm_login(login)).encode("utf-8"), hashlib.sha256).hexdigest()


def login_id(s: str) -> str:
    """В открытом списке логины не хранятся — только их хэш."""
    return hashlib.sha256(("tenderbot:" + norm_login(s)).encode("utf-8")).hexdigest()[:32]


class Accounts:
    def __init__(self, data_dir: str):
        self.f_cache = os.path.join(data_dir, "accounts_cache.json")
        self.f_session = os.path.join(data_dir, "account.json")
        self._lock = threading.Lock()
        self._last_try = 0.0
        self.last_error = ""

    # ---- файлы
    def _read(self, path, default):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    def _write(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)

    # ---- список аккаунтов
    def _valid(self, doc) -> bool:
        try:
            return isinstance(doc, dict) and isinstance(doc.get("accounts"), list) and \
                _verify(canonical(doc), base64.b64decode(doc.get("sig", "")))
        except Exception:
            return False

    def refresh(self, force=False) -> bool:
        """Скачать свежий список. True — скачан и подпись верна."""
        with self._lock:
            if not force and time.time() - self._last_try < 60:
                return False
            self._last_try = time.time()
        for url in LIST_URLS:
            try:
                r = requests.get(url, params={"t": int(time.time())}, timeout=15,
                                 headers={"Cache-Control": "no-cache", "User-Agent": "TenderBot"})
                if r.status_code != 200:
                    self.last_error = f"код {r.status_code}"
                    continue
                doc = r.json()
                if not self._valid(doc):
                    self.last_error = "подпись списка аккаунтов не сходится"
                    continue
                old = self._read(self.f_cache, {}).get("doc") or {}
                if old and doc.get("issued", 0) < old.get("issued", 0):   # не даём подсунуть старый список
                    doc = old
                self._write(self.f_cache, {"doc": doc, "checked": time.time()})
                self.last_error = ""
                return True
            except Exception as e:
                self.last_error = str(e)[:200]
        return False

    def _list(self):
        try:
            mt = os.path.getmtime(self.f_cache)
        except OSError:
            return None, 0
        memo = getattr(self, "_memo", None)
        if memo and memo[0] == mt:
            return memo[1], memo[2]
        c = self._read(self.f_cache, {})
        doc = c.get("doc")
        doc = doc if self._valid(doc) else None
        self._memo = (mt, doc, c.get("checked", 0))
        return doc, c.get("checked", 0)

    def _find(self, doc, login):
        lid = login_id(login)
        for a in (doc or {}).get("accounts", []):
            if a.get("id") == lid:
                return a
        return None

    # ---- вход / выход
    def login(self, login: str, password: str) -> tuple[bool, str]:
        self.refresh(force=True)
        doc, _ = self._list()
        if not doc:
            return False, ("Не удалось получить список аккаунтов. Проверьте интернет и попробуйте ещё раз."
                           + (f" ({self.last_error})" if self.last_error else ""))
        a = self._find(doc, login)
        if not a or not hmac.compare_digest(pw_hash(password, a["salt"], int(a.get("iter", 200000))), a["hash"]):
            time.sleep(1.0)   # медленнее подбирать
            return False, "Неверный логин или пароль."
        if a.get("disabled"):
            return False, "Этот аккаунт отключён. Свяжитесь с тем, кто его выдал."
        self._write(self.f_session, {"login": norm_login(login), "since": time.time(),
                                     "pw": a["hash"][:16], "lk": link_key(password, login)})
        return True, ""

    def logout(self):
        try:
            os.remove(self.f_session)
        except OSError:
            pass

    def session(self) -> dict:
        return self._read(self.f_session, {})

    def status(self) -> dict:
        """Можно ли работать сейчас, и почему нет."""
        s = self.session()
        if not s.get("login"):
            return {"ok": False, "reason": "login"}
        if not s.get("lk"):   # вошли в 1.29.0 — нужен повторный вход, чтобы связать телефон через аккаунт
            return {"ok": False, "reason": "login",
                    "msg": "Войдите ещё раз: теперь телефон и компьютер связываются через аккаунт."}
        doc, checked = self._list()
        if time.time() - checked > REFRESH_SEC:
            threading.Thread(target=self.refresh, daemon=True).start()
        a = self._find(doc, s["login"])
        if not doc or not a:
            self.logout()
            return {"ok": False, "reason": "gone", "msg": "Аккаунт больше не действует. Войдите заново."}
        if a.get("disabled"):
            return {"ok": False, "reason": "disabled", "msg": "Аккаунт отключён. Свяжитесь с тем, кто его выдал.",
                    "login": s["login"]}
        if a["hash"][:16] != s.get("pw"):   # пароль сменили — нужен повторный вход
            self.logout()
            return {"ok": False, "reason": "login", "msg": "Пароль аккаунта сменили. Войдите с новым паролем."}
        age = time.time() - checked
        if age > OFFLINE_DAYS * 86400:
            return {"ok": False, "reason": "offline", "login": s["login"],
                    "msg": f"Программа {OFFLINE_DAYS} дней не могла проверить аккаунт. Подключите интернет."}
        return {"ok": True, "login": s["login"],
                "checked": time.strftime("%d.%m.%Y %H:%M", time.localtime(checked)),
                "offline_days_left": max(0, round(OFFLINE_DAYS - age / 86400, 1))}

    # ---- связь телефона и компьютера через аккаунт
    def _lk(self) -> str:
        return self.session().get("lk", "")

    def phone_token(self) -> str:
        """Ключ доступа телефона этого аккаунта к компьютеру (вместо кода/QR)."""
        lk = self._lk()
        return hmac.new(lk.encode(), b"phone-token", hashlib.sha256).hexdigest() if lk else ""

    def beacon_topic(self) -> str:
        lk = self._lk()
        return ("tb-acc-" + hashlib.sha256(("topic:" + lk).encode()).hexdigest()[:28]) if lk else ""

    def sign(self, msg: str) -> str:
        return hmac.new(self._lk().encode(), msg.encode("utf-8"), hashlib.sha256).hexdigest()

    def active(self) -> bool:
        return bool(self.status().get("ok"))
