"""Резервная копия: сохранить все данные и настройки в один файл и загрузить их обратно (в т.ч. на другом компьютере).

Файл .tbbak:  «TBBAK1\\n» + соль (16 байт) + nonce (12 байт) + AES-256-GCM(ZIP-архив).
Ключ получается из пароля пользователя (scrypt). Без пароля файл не открыть, любое изменение файла
обнаруживается (GCM). Внутри ZIP:
  manifest.json            — что внутри, версия, дата
  data/<файл>.json         — данные (расшифрованные — файл целиком под паролем)
  data/site_passwords.json — пароли сайтов (если выбрано)
  files/templates/…, files/templates_after/…, files/company/… — файлы (если выбрано)

Пароли сайтов и данные на диске зашифрованы средствами Windows и привязаны к компьютеру, поэтому при
сохранении они расшифровываются, а при загрузке — шифруются заново уже на новом компьютере.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import shutil
import time
import zipfile

MAGIC = b"TBBAK1\n"

# что сохраняем: ключ → (имя файла в data, описание)
DATA_FILES = {
    "settings": ("settings.json", "Настройки и свои категории"),
    "profile": ("profile.json", "Моя компания (реквизиты)"),
    "sites": ("sites.json", "Сайты и логины"),
    "favorites": ("favorites.json", "Избранное"),
    "autosearch": ("autosearch.json", "Автопоиск: задания и находки"),
    "guarantees": ("guarantees.json", "ГОКЗ / ГОИД по объявлениям"),
    "history": ("history.json", "История подготовленных пакетов"),
    "org_bank": ("org_bank.json", "Банковские реквизиты заказчиков"),
    "org_buyer": ("org_buyer.json", "Данные заказчиков для договоров"),
    "track": ("track.json", "Слежение за вскрытием и итогами"),
    "my_feedback": ("my_feedback.json", "Мои обращения"),
    "counters": ("counters.json", "Счётчик исходящих номеров"),
    "search_presets": ("search_presets.json", "Мои наборы фильтров поиска"),
    "doc_counter": ("doc_counter.json", "Счётчик номеров документов"),
}
RAW = {"counters", "doc_counter"}  # эти счётчики хранятся обычным JSON


def _key(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def encrypt(data: bytes, password: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(password, salt)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, password: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise ValueError("Это не файл резервной копии TenderBot (.tbbak)")
    salt = blob[len(MAGIC):len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16:len(MAGIC) + 28]
    try:
        return AESGCM(_key(password, salt)).decrypt(nonce, blob[len(MAGIC) + 28:], MAGIC)
    except InvalidTag:
        raise ValueError("Неверный пароль или файл повреждён") from None


def _walk(folder):
    for root, _dirs, files in os.walk(folder):
        for f in files:
            if f.startswith(("~$", ".")) or f.endswith(".tmp"):
                continue
            full = os.path.join(root, f)
            yield full, os.path.relpath(full, folder).replace("\\", "/")


def folder_size_mb(folder) -> float:
    try:
        return round(sum(os.path.getsize(p) for p, _ in _walk(folder)) / 1048576, 1)
    except OSError:
        return 0.0


def export(ctx: dict, password: str, with_passwords=True, with_templates=True, with_docs=False, version="") -> bytes:
    """ctx: data (папка), load (функция чтения JSON с учётом шифрования), decrypt_pwd, folders {templates, templates_after, company}."""
    buf = io.BytesIO()
    manifest = {"app": "TenderBot", "format": 1, "version": version, "created": time.strftime("%d.%m.%Y %H:%M"),
                "computer": platform.node(), "data": {}, "files": {}, "site_passwords": 0}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for key, (fname, _desc) in DATA_FILES.items():
            path = os.path.join(ctx["data"], fname)
            if not os.path.exists(path):
                continue
            if key in RAW:
                try:
                    obj = json.load(open(path, encoding="utf-8"))
                except Exception:
                    continue
            else:
                obj = ctx["load"](path, None)
                if obj is None:
                    continue
            if key == "sites":
                pw = {}
                for s in obj:
                    if with_passwords and s.get("password_enc"):
                        try:
                            pw[s["id"]] = ctx["decrypt_pwd"](s["password_enc"])
                        except Exception:
                            pass
                    s = s  # noqa: PLW0127
                obj = [{k: v for k, v in s.items() if k != "password_enc"} for s in obj]
                if pw:
                    z.writestr("data/site_passwords.json", json.dumps(pw, ensure_ascii=False))
                    manifest["site_passwords"] = len(pw)
            z.writestr(f"data/{fname}", json.dumps(obj, ensure_ascii=False, indent=1))
            manifest["data"][key] = len(obj) if isinstance(obj, (list, dict)) else 1
        groups = []
        if with_templates:
            groups += [("templates", ctx["folders"]["templates"]), ("templates_after", ctx["folders"]["templates_after"])]
        if with_docs:
            groups.append(("company", ctx["folders"]["company"]))
        for name, folder in groups:
            n = 0
            if folder and os.path.isdir(folder):
                for full, rel in _walk(folder):
                    z.write(full, f"files/{name}/{rel}")
                    n += 1
            manifest["files"][name] = n
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    return encrypt(buf.getvalue(), password)


def inspect(zip_bytes: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        m = json.loads(z.read("manifest.json"))
    parts = [{"key": k, "name": DATA_FILES[k][1], "count": n} for k, n in m.get("data", {}).items() if k in DATA_FILES]
    names = {"templates": "Шаблоны документов", "templates_after": "Шаблоны после победы", "company": "Документы компании"}
    parts += [{"key": "files:" + k, "name": names.get(k, k), "count": n} for k, n in m.get("files", {}).items() if n]
    m["parts"] = parts
    return m


def _host(u):
    m = re.match(r"(?:https?://)?(?:www\.)?([^/]+)", (u or "").strip().lower())
    return m.group(1) if m else ""


def _merge_list(cur, new, key):
    """Объединение списков: совпадение по ключу (у сайтов — ещё и по адресу сайта)."""
    out = list(cur)
    for x in new:
        if not isinstance(x, dict):
            out.append(x)
            continue
        idx = next((i for i, y in enumerate(out) if isinstance(y, dict) and (
            (x.get(key) is not None and y.get(key) == x.get(key)) or
            (key == "id" and x.get("url") and _host(y.get("url")) == _host(x.get("url"))))), None)
        if idx is None:
            out.append(x)
        else:
            out[idx] = {**out[idx], **{k: v for k, v in x.items() if k != "id"}}
    return out


def restore(zip_bytes: bytes, ctx: dict, parts: list[str], mode: str = "merge") -> dict:
    """mode: merge — добавить к текущим (совпадающее берётся из файла), replace — заменить выбранное."""
    data = ctx["data"]
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    safety = os.path.join(data, "backups", f"до_загрузки_{stamp}")
    os.makedirs(safety, exist_ok=True)
    for _k, (fname, _d) in DATA_FILES.items():  # страховочная копия текущих файлов (как есть, зашифрованными)
        p = os.path.join(data, fname)
        if os.path.exists(p):
            shutil.copy2(p, safety)
    done = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = set(z.namelist())
        pw = json.loads(z.read("data/site_passwords.json")) if "data/site_passwords.json" in names else {}
        for key, (fname, desc) in DATA_FILES.items():
            if key not in parts or f"data/{fname}" not in names:
                continue
            new = json.loads(z.read(f"data/{fname}"))
            path = os.path.join(data, fname)
            if key in RAW:
                cur = {}
                try:
                    cur = json.load(open(path, encoding="utf-8"))
                except Exception:
                    pass
                if mode == "merge" and isinstance(cur, dict) and isinstance(new, dict):
                    for k2, v in new.items():  # счётчики — берём наибольший номер, чтобы номера не повторились
                        cur[k2] = max(cur.get(k2, 0), v) if isinstance(v, (int, float)) and isinstance(cur.get(k2), (int, float)) else v
                    new = cur
                json.dump(new, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                done.append(desc)
                continue
            if key == "sites":
                for s in new:
                    if pw.get(s.get("id")):
                        s["password_enc"] = ctx["encrypt_pwd"](pw[s["id"]])
            cur = ctx["load"](path, None)
            if mode == "merge" and cur:
                if isinstance(cur, dict) and isinstance(new, dict):
                    if key in ("settings", "profile"):
                        merged = {**cur, **{k: v for k, v in new.items() if v not in (None, "", [])}}
                        if key == "settings":
                            merged["categories"] = _merge_list(cur.get("categories", []), new.get("categories", []), "name")
                        new = merged
                    elif key == "autosearch":
                        new = {"jobs": _merge_list(cur.get("jobs", []), new.get("jobs", []), "id"),
                               "finds": {**cur.get("finds", {}), **new.get("finds", {})}}
                    else:
                        new = {**cur, **new}
                elif isinstance(cur, list) and isinstance(new, list):
                    new = _merge_list(cur, new, "id" if key == "sites" else "name")
            ctx["save"](path, new)
            done.append(desc)
        for grp in ("templates", "templates_after", "company"):
            if "files:" + grp not in parts:
                continue
            dest = ctx["folders"].get(grp)
            if not dest:
                continue
            n = 0
            for name in names:
                if not name.startswith(f"files/{grp}/") or name.endswith("/"):
                    continue
                rel = name[len(f"files/{grp}/"):]
                target = os.path.normpath(os.path.join(dest, rel))
                if not target.startswith(os.path.normpath(dest)):  # защита от путей вида ../
                    continue
                if os.path.exists(target):
                    if mode == "merge" and grp == "company":
                        continue  # документы компании не перезаписываем
                    os.makedirs(os.path.join(safety, grp, os.path.dirname(rel)), exist_ok=True)
                    shutil.copy2(target, os.path.join(safety, grp, rel))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as f:
                    f.write(z.read(name))
                n += 1
            done.append(f"{ {'templates': 'Шаблоны', 'templates_after': 'Шаблоны после победы', 'company': 'Документы компании'}[grp]}: {n} файл(ов)")
    return {"done": done, "safety": safety}
