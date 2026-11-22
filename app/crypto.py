"""Шифрование данных на диске и пароль на вход.

• Файлы с данными (реквизиты, история, сайты, банковские письма) шифруются средствами Windows
  (DPAPI). Расшифровать их может только эта учётная запись Windows на этом компьютере —
  если папку скопируют на другой ПК или в другой профиль, прочитать её не смогут.
• Пароль на вход в программу хранится не в открытом виде, а как хэш (scrypt) и тоже под DPAPI.

Папки, которые вы открываете сами в Word/Excel (Документы компании, Шаблоны, Готовые пакеты),
не шифруются — иначе их нельзя было бы открыть обычными программами. Шифруется внутренняя
папка данных, где лежат реквизиты, пароли сайтов, история и скачанные письма.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys

MAGIC = b"TBENC1\n"

if sys.platform.startswith("win"):
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _ENT = b"TenderBot-data-v1"

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data: bytes) -> bytes:
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENT)
        out = _BLOB()
        if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out)):
            raise OSError("DPAPI")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data)

    def unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data)

    HAVE_DPAPI = True
else:  # для разработки на Mac/Linux — слабое обратимое кодирование, НЕ защита
    def protect(data: bytes) -> bytes:
        return b"b64" + base64.b64encode(data)

    def unprotect(data: bytes) -> bytes:
        return base64.b64decode(data[3:])

    HAVE_DPAPI = False


# ---------------------------------------------------------------- файлы JSON (прозрачно шифруем)
def secure_save(path: str, obj):
    raw = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        blob = MAGIC + protect(raw)
    except Exception:
        blob = raw  # если DPAPI недоступен — сохраняем как есть, чтобы не потерять данные
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, path)


def secure_load(path: str, default):
    try:
        with open(path, "rb") as f:
            blob = f.read()
    except Exception:
        return default
    try:
        if blob.startswith(MAGIC):
            raw = unprotect(blob[len(MAGIC):])
        else:
            raw = blob  # старый незашифрованный файл — прочитаем, при следующем сохранении зашифруется
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return default


def protect_file(path: str):
    """Зашифровать уже существующий файл (напр. скачанное письмо) на месте."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data.startswith(MAGIC):
            return
        with open(path, "wb") as f:
            f.write(MAGIC + protect(data))
    except Exception:
        pass


def read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        data = f.read()
    return unprotect(data[len(MAGIC):]) if data.startswith(MAGIC) else data


# ---------------------------------------------------------------- пароль на вход
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    rec = json.dumps({"salt": base64.b64encode(salt).decode(), "dk": base64.b64encode(dk).decode()}).encode()
    try:
        return "p1:" + base64.b64encode(protect(rec)).decode()
    except Exception:
        return "p0:" + base64.b64encode(rec).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        tag, b64 = stored.split(":", 1)
        rec = unprotect(base64.b64decode(b64)) if tag == "p1" else base64.b64decode(b64)
        o = json.loads(rec)
        salt, dk = base64.b64decode(o["salt"]), base64.b64decode(o["dk"])
        calc = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc, dk)
    except Exception:
        return False
