"""Журнал ошибок: что пошло не так — понятными словами, что делать, и технические подробности для разработчика.

Записи лежат в data/errors.json (последние 400, не старше 30 дней). Пароли, токены, ИНН и номера счетов
вычищаются перед записью теми же правилами, что и при отправке обращения разработчику.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import traceback

_lock = threading.Lock()
_path = [""]
_scrub: list = []
KEEP_DAYS = 30
MAX_ITEMS = 400

CATS = {"sites": "Поиск и сайты", "docs": "Документы", "phone": "Телефон", "upd": "Обновления", "other": "Программа"}
_MOD_CAT = {
    "scraper": "sites", "bicotender": "sites", "universal": "sites", "egz": "sites", "participants": "sites",
    "results": "sites", "orgreq": "sites", "guar": "sites",
    "officefill": "docs", "documents": "docs", "docwizard": "docs", "tpledit": "docs", "autofill": "docs",
    "bankdoc": "docs", "pdfconv": "docs", "samples": "docs", "library": "docs", "vault": "docs",
    "phone": "phone", "tunnel": "phone",
}
_FUNC_LABEL = [  # часть имени функции → где случилось
    ("update", "upd", "Обновление"), ("search", "sites", "Поиск"), ("auto", "sites", "Автопоиск"),
    ("guar", "sites", "Проверка ГОКЗ"), ("result", "sites", "Вскрытие и итоги"), ("opening", "sites", "Вскрытие и итоги"),
    ("fav", "sites", "Избранное"), ("login", "sites", "Вход на сайт"), ("prep", "docs", "Подготовка документов"),
    ("pack", "docs", "Подготовка документов"), ("doc", "docs", "Документы"), ("tpl", "docs", "Шаблоны"),
    ("phone", "phone", "Телефон"), ("tunnel", "phone", "Телефон"), ("backup", "other", "Резервная копия"),
    ("license", "other", "Подписка"), ("beacon", "other", "Связь с сервером"), ("feedback", "other", "Обращение"),
]
_CAT_LABEL = {"sites": "Поиск и сайты", "docs": "Документы", "phone": "Телефон", "upd": "Обновление", "other": "Программа"}


def init(data_dir: str, scrub=()):
    _path[0] = os.path.join(data_dir, "errors.json")
    _scrub[:] = list(scrub)


def _clean(text: str) -> str:
    text = text or ""
    for rx, rep in _scrub:
        text = rx.sub(rep, text)
    return text


def _load() -> list:
    try:
        with open(_path[0], encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(items: list):
    if not _path[0]:
        return
    cut = time.time() - KEEP_DAYS * 86400
    items = [x for x in items if x.get("t", 0) >= cut][-MAX_ITEMS:]
    tmp = _path[0] + ".tmp"
    try:
        os.makedirs(os.path.dirname(_path[0]), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(tmp, _path[0])
    except Exception:
        pass


def _host(text: str) -> str:
    m = re.search(r"host='([^']+)'", text) or re.search(r"https?://([^/\s:'\"]+)", text)
    return m.group(1) if m else ""


def humanize(text: str, cat: str = "other") -> tuple[str, str]:
    """Техническая ошибка → (что случилось, что делать) простыми словами."""
    low = (text or "").lower()
    host = _host(text)
    site = f" {host}" if host else ""
    if any(x in low for x in ("timeout", "timed out", "err_timed_out", "превышено время")):
        return (f"Сайт{site} не ответил вовремя",
                "Сайт перегружен или медленный интернет. Программа повторит сама при следующей проверке; можно нажать «Найти» ещё раз позже.")
    if any(x in low for x in ("getaddrinfo", "name or service not known", "nameresolution", "err_name_not_resolved",
                              "err_internet_disconnected", "network is unreachable", "no route to host")):
        return ("Нет интернета или сайт не найден", "Проверьте интернет на компьютере. Когда связь появится, программа продолжит сама.")
    if any(x in low for x in ("connectionerror", "connection refused", "connection reset", "remotedisconnected",
                              "err_connection", "connection aborted", "max retries exceeded")):
        return (f"Нет связи с сайтом{site}", "Сайт временно недоступен или пропал интернет. Программа повторит сама.")
    m = re.search(r"\b(401|403)\b", low)
    if m and cat in ("sites", "other"):
        return ("Сайт не пустил программу", "Проверьте логин и пароль в разделе «Сайты и пароли».")
    if re.search(r"\b5\d\d\b", low) and ("http" in low or "код" in low or "status" in low):
        return (f"Сайт{site} выдал ошибку", "Проблема на стороне сайта. Программа повторит позже, ничего делать не нужно.")
    if "permissionerror" in low or "permission denied" in low or "отказано в доступе" in low:
        return ("Файл занят или нет доступа", "Закройте этот файл в Word или Excel и повторите. Если не помогло — перезапустите программу.")
    if "filenotfounderror" in low or "no such file" in low:
        return ("Файл не найден", "Файл переместили или удалили. Проверьте папку «Документы компании» и шаблоны.")
    if "badzipfile" in low or "not a zip file" in low or "package not found" in low:
        return ("Файл шаблона повреждён", "Откройте шаблон в Word и пересохраните его как .docx (или .xlsx).")
    if "keyerror" in low and cat == "docs":
        return ("В шаблоне неизвестное поле", "Проверьте поля {{…}} в шаблоне: лишние пробелы и опечатки в названии поля мешают заполнению.")
    if "no space left" in low or "memoryerror" in low or "недостаточно места" in low:
        return ("Не хватает места на диске или памяти", "Освободите место на диске C: и перезапустите программу.")
    if "word" in low and ("com" in low or "dispatch" in low):
        return ("Не удалось запустить Word", "Закройте все окна Word и повторите. Если Word не установлен — программа сделает документы без PDF.")
    return ("Внутренняя ошибка программы", "Нажмите «Отправить разработчику» — ошибка уйдёт вместе с подробностями, и её исправят.")


def _where_from_tb(tb) -> tuple[str, str]:
    """По стеку: категория и подпись «где случилось»."""
    frames = traceback.extract_tb(tb) if tb else []
    cat, label = "other", ""
    for fr in frames:
        mod = os.path.splitext(os.path.basename(fr.filename))[0]
        if mod in _MOD_CAT:
            cat = _MOD_CAT[mod]
    for fr in frames[:3]:
        fn = fr.name.lower()
        for part, c, lab in _FUNC_LABEL:
            if part in fn:
                label = lab
                if cat == "other":
                    cat = c
                break
        if label:
            break
    return cat, label or _CAT_LABEL.get(cat, "Программа")


def record(title: str, fix: str = "", tech: str = "", cat: str = "other", source: str = "", level: str = "err",
           key: str = "") -> dict:
    """Добавить запись. Одинаковая ошибка подряд (тот же key) не плодит записи — растёт счётчик."""
    now = time.time()
    tech = _clean(tech)[-4000:]
    title, fix = _clean(title)[:200], _clean(fix)[:400]
    key = key or f"{cat}|{source}|{title}"
    with _lock:
        items = _load()
        for it in reversed(items[-50:]):
            if it.get("key") == key and it.get("level") != "ok" and now - it.get("t", 0) < 86400:
                it.update(t=now, n=it.get("n", 1) + 1, tech=tech or it.get("tech", ""))
                _save(items)
                return it
        it = {"id": f"{int(now * 1000):x}", "t": now, "level": level, "cat": cat if cat in CATS else "other",
              "source": source or _CAT_LABEL.get(cat, "Программа"), "title": title, "fix": fix, "tech": tech, "key": key, "n": 1}
        items.append(it)
        _save(items)
        return it


def exc(source: str = "", cat: str = "", level: str = "err") -> None:
    """Вызывать внутри except: печатает стек в tenderbot.log (как раньше) и пишет понятную запись в журнал."""
    traceback.print_exc()
    try:
        et, ev, tb = sys.exc_info()
        if et is None:
            return
        c, label = _where_from_tb(tb)
        if not cat and c == "other" and source:
            low = source.lower()
            c = next((cc for part, cc, lab in _FUNC_LABEL if lab.lower() in low), c)
        cat = cat or c
        tech = "".join(traceback.format_exception(et, ev, tb)[-6:])
        title, fix = humanize(f"{et.__name__}: {ev}\n{tech}", cat)
        host = _host(str(ev))
        src = source or label
        if host and host not in src:
            src = f"{src} · {host}"
        record(title, fix, tech, cat, src, level)
    except Exception:
        pass


def resolve(key: str, note: str = "") -> None:
    """Ошибка ушла сама (сайт снова ответил) — помечаем последнюю такую запись решённой."""
    with _lock:
        items = _load()
        for it in reversed(items[-80:]):
            if it.get("key") == key:
                if it.get("level") != "ok":
                    it["level"] = "ok"
                    it["fix"] = note or "Решилось само — ничего делать не нужно."
                    it["resolved"] = time.time()
                    _save(items)
                return


def items() -> list:
    return list(reversed(_load()))


def clear() -> None:
    with _lock:
        _save([])


def as_text(limit: int = 60) -> str:
    out = []
    for it in items()[:limit]:
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(it.get("t", 0)))
        lv = {"err": "ОШИБКА", "warn": "ВНИМАНИЕ", "ok": "РЕШЕНО"}.get(it.get("level"), "")
        n = f" (×{it['n']})" if it.get("n", 1) > 1 else ""
        out.append(f"[{when}] {lv} {it.get('source', '')}: {it.get('title', '')}{n}")
        if it.get("tech"):
            out.append("    " + it["tech"].strip().replace("\n", "\n    "))
    return "\n".join(out) or "(журнал ошибок пуст)"
