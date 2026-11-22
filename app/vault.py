"""Шифрование паролей. На Windows — системный DPAPI: расшифровать может только
этот пользователь Windows на этом компьютере. Пароли не хранятся открытым текстом."""
from __future__ import annotations

import base64
import sys

if sys.platform.startswith("win"):
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _ENTROPY = b"TenderBot-v1"

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data: bytes) -> bytes:
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENTROPY)
        out = _BLOB()
        if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, 0x01, ctypes.byref(out)):
            raise OSError("Ошибка шифрования Windows")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def encrypt(text: str) -> str:
        if not text:
            return ""
        return "dpapi:" + base64.b64encode(_call(_crypt32.CryptProtectData, text.encode("utf-8"))).decode()

    def decrypt(token: str) -> str:
        if not token:
            return ""
        if token.startswith("dpapi:"):
            return _call(_crypt32.CryptUnprotectData, base64.b64decode(token[6:])).decode("utf-8")
        return base64.b64decode(token.split(":", 1)[1]).decode("utf-8")
else:  # только для тестов на Mac/Linux
    def encrypt(text: str) -> str:
        return "b64:" + base64.b64encode(text.encode()).decode() if text else ""

    def decrypt(token: str) -> str:
        return base64.b64decode(token.split(":", 1)[1]).decode() if token else ""
