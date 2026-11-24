"""Лицензия и пробный период TenderBot.

Как это работает (честно, без обещаний «невзламываемости»):
  • Пробный период — 7 дней с первого запуска. Дата первого запуска хранится в нескольких
    местах (папка данных, реестр Windows), берётся самая ранняя — чтобы переустановка не сбрасывала отсчёт.
  • Лицензия — это подписанный файл: {ID компьютера, срок, имя}. Подпись ставится вашим
    закрытым ключом на сервере активации. В программе лежит только открытый ключ — проверить
    подпись она может, а подделать лицензию без закрытого ключа нельзя.
  • Привязка к компьютеру: лицензия действует только на том ПК, чей ID в ней записан.
  • Проверка идёт без интернета (по подписи). Сервер нужен только один раз — чтобы выдать лицензию после оплаты.

Против обычного пользователя этого достаточно. Абсолютной защиты у программы, которая целиком
работает на чужом компьютере, не существует ни у кого — это честное ограничение, а не недоработка.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import time
import uuid

TRIAL_DAYS = 7
# Пока продажи не начались — программа бесплатна и без ограничений у всех.
# Чтобы включить пробный период и подписку снова — поставьте False и выпустите новую версию.
FREE_MODE = True

# Открытый ключ лицензии (пара к license_private.pem, который хранится только у вас на сервере).
_PUB_N = int("0xc3cdc05da406fd4398ada01e69a6048c179fb2f94b10e72ab430f8401dcc9a873ae05ffabb5c726dd9b3476879e467c30d1538355775336f003f630815afe00a4542eadbe774108369112bdc1afc3085c126365d0e61486ad79441a57a2e6acd101ab93ecc41bbf913be7fc5e4cdbf767248d58b17592fef2fac99c23d72b28e7f59f274179dc9c416de33f261c770f2f93cdc98d4e3401d3395659cf52e28a2c686ea2fbe6d9842210a891d178eb19ba44b0c43edfbb00b6347fed1a97ebc28ac77f3e4acd219845d0133221bdc7fe59e615a335d778e94fdaeaa2af06204956556a9c11dc9a2cd8b577fe24da7d3e077b32378f30cfb38184a3bc3db7abd0d", 16)
_PUB_E = 65537


# ---------------------------------------------------------------- ID компьютера
def machine_id() -> str:
    """Стабильный идентификатор компьютера. На Windows — из реестра (MachineGuid) и серийника тома."""
    parts = []
    if sys.platform.startswith("win"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
                parts.append(winreg.QueryValueEx(k, "MachineGuid")[0])
        except Exception:
            pass
        try:
            import ctypes
            vol = ctypes.c_uint()
            ctypes.windll.kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p("C:\\"), None, 0, ctypes.byref(vol), None, None, None, 0)
            parts.append(str(vol.value))
        except Exception:
            pass
    if not parts:
        parts.append(str(uuid.getnode()))  # MAC-адрес как запасной вариант
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest().upper()
    return "-".join(digest[i:i + 5] for i in range(0, 20, 5))  # 4 группы по 5 символов — удобно диктовать


# ---------------------------------------------------------------- проверка подписи (чистый Python)
def _i2osp(x: int, length: int) -> bytes:
    return x.to_bytes(length, "big")


def _verify_signature(message: bytes, signature: bytes) -> bool:
    """Проверка RSASSA-PKCS1-v1_5 с SHA-256 открытым ключом. Без сторонних библиотек."""
    try:
        k = (_PUB_N.bit_length() + 7) // 8
        if len(signature) != k:
            return False
        sig_int = int.from_bytes(signature, "big")
        m_int = pow(sig_int, _PUB_E, _PUB_N)
        em = _i2osp(m_int, k)
        # Ожидаемая строка: 0x00 01 FF..FF 00 <DigestInfo SHA-256> <hash>
        prefix = bytes.fromhex("3031300d060960864801650304020105000420")
        expected = b"\x00\x01" + b"\xff" * (k - len(prefix) - 32 - 3) + b"\x00" + prefix + hashlib.sha256(message).digest()
        return em == expected
    except Exception:
        return False


def _canon(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_license(text: str, mid: str) -> dict:
    """Проверяет лицензию. Возвращает {ok, reason, name, expires, days_left} и т.п."""
    try:
        raw = base64.b64decode((text or "").strip().encode())
        obj = json.loads(raw)
        payload, sig = obj["lic"], base64.b64decode(obj["sig"])
    except Exception:
        return {"ok": False, "reason": "Ключ повреждён или введён не полностью"}
    if not _verify_signature(_canon(payload), sig):
        return {"ok": False, "reason": "Подпись неверна — ключ поддельный или не от этой программы"}
    if payload.get("mid") not in ("*", mid):
        return {"ok": False, "reason": "Ключ выдан для другого компьютера"}
    exp = payload.get("exp", 0)
    now = int(time.time())
    if exp and exp < now:
        return {"ok": False, "reason": "Срок лицензии истёк", "expired": True,
                "name": payload.get("name", ""), "expires": _fmt(exp)}
    return {"ok": True, "name": payload.get("name", ""), "mid": payload.get("mid"),
            "expires": _fmt(exp) if exp else "бессрочно", "forever": not exp,
            "days_left": (exp - now) // 86400 if exp else None}


def payload_exp(text: str) -> int:
    """Срок из текста лицензии (без проверки подписи — только чтобы сравнить, какая новее)."""
    try:
        return int(json.loads(base64.b64decode((text or "").strip().encode()))["lic"].get("exp", 0))
    except Exception:
        return -1


def _fmt(ts):
    return time.strftime("%d.%m.%Y", time.localtime(ts)) if ts else ""


# ---------------------------------------------------------------- состояние: пробный/платный
class License:
    def __init__(self, data_dir: str):
        self.dir = data_dir
        self.f_lic = os.path.join(data_dir, "license.key")
        self.f_trial = os.path.join(data_dir, ".trial")
        self.mid = machine_id()

    # --- пробный период: первая дата из всех «следов», чтобы переустановка не сбрасывала ---
    def _trial_marks(self) -> list[int]:
        marks = []
        for p in (self.f_trial, os.path.join(os.environ.get("LOCALAPPDATA", self.dir), "TenderBot", ".tb"),
                  os.path.join(os.environ.get("APPDATA", self.dir), ".tenderbot")):
            try:
                marks.append(int(open(p).read().strip()))
            except Exception:
                pass
        if sys.platform.startswith("win"):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\TenderBot") as k:
                    marks.append(int(winreg.QueryValueEx(k, "s")[0]))
            except Exception:
                pass
        return [m for m in marks if m > 1600000000]

    def _write_trial(self, ts: int):
        for p in (self.f_trial, os.path.join(os.environ.get("LOCALAPPDATA", self.dir), "TenderBot", ".tb"),
                  os.path.join(os.environ.get("APPDATA", self.dir), ".tenderbot")):
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w").write(str(ts))
            except Exception:
                pass
        if sys.platform.startswith("win"):
            try:
                import winreg
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\TenderBot") as k:
                    winreg.SetValueEx(k, "s", 0, winreg.REG_SZ, str(ts))
            except Exception:
                pass

    def trial_start(self) -> int:
        marks = self._trial_marks()
        if marks:
            start = min(marks)
            self._write_trial(start)  # восстановить стёртые следы
            return start
        start = int(time.time())
        self._write_trial(start)
        return start

    def status(self) -> dict:
        """Главная проверка: активна ли программа (пробный период или лицензия)."""
        if FREE_MODE:
            return {"state": "free", "mid": self.mid}
        if os.path.exists(self.f_lic):
            info = verify_license(open(self.f_lic, encoding="utf-8").read(), self.mid)
            if info.get("ok"):
                return {"state": "licensed", "mid": self.mid, **info}
            lic_reason = info.get("reason")
            lic_expired = info.get("expired")
        else:
            lic_reason = lic_expired = None
        start = self.trial_start()
        left = TRIAL_DAYS - int((time.time() - start) // 86400)
        if left > 0:
            return {"state": "trial", "mid": self.mid, "trial_days_left": left, "trial_total": TRIAL_DAYS,
                    "trial_until": _fmt(start + TRIAL_DAYS * 86400), "lic_reason": lic_reason}
        return {"state": "expired", "mid": self.mid, "trial_days_left": 0,
                "lic_reason": lic_reason, "lic_expired": lic_expired}

    def active(self) -> bool:
        return self.status()["state"] in ("free", "trial", "licensed")

    def install(self, text: str) -> dict:
        info = verify_license(text, self.mid)
        if not info.get("ok"):
            return info
        open(self.f_lic, "w", encoding="utf-8").write(text.strip())
        return info

    def remove(self):
        try:
            os.remove(self.f_lic)
        except Exception:
            pass
