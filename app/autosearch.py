"""Автопоиск: задания, которые сами ищут тендеры по расписанию (сутки, неделя, месяц, всегда)
и складывают находки в отдельный список с разбивкой по сайтам, суммам, срокам и заданиям.

Здесь — только логика без Flask: сроки заданий, сводка находок, выгрузка в Excel (CSV).
Сам поиск на сайтах и отбор делает server.py (там же категории и кэш объявлений)."""
from __future__ import annotations

import csv
import io
import secrets
import time
from datetime import datetime, timedelta

DURATIONS = {"day": 1, "3days": 3, "week": 7, "month": 30, "forever": 0}
DUR_RU = {"day": "сутки", "3days": "3 дня", "week": "неделя", "month": "месяц", "forever": "всегда", "until": "до даты"}
INTERVALS = (15, 30, 60, 120, 180, 360, 720)
MAX_FINDS = 3000
SNAP = ("name", "org", "amount", "deadline", "published", "source", "source_name", "url", "number", "type",
        "method", "region", "status", "category")


def new_id():
    return secrets.token_hex(4)


def _parse_day(s):
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime((s or "").strip()[:10], fmt)
        except ValueError:
            pass
    return None


def normalize(job: dict, old: dict | None = None) -> dict:
    """Проверяет и дополняет задание из формы."""
    old = old or {}
    j = {
        "id": old.get("id") or new_id(),
        "name": (job.get("name") or "").strip()[:80] or "Автопоиск",
        "cats": [c for c in (job.get("cats") or []) if isinstance(c, str)][:30],
        "words": (job.get("words") or "").strip()[:500],
        "exclude": (job.get("exclude") or "").strip()[:500],
        "sites": [s for s in (job.get("sites") or []) if isinstance(s, str)],
        "types": [t for t in (job.get("types") or []) if t in ("Товары", "Работы", "Услуги")],
        "min": max(0.0, float(job.get("min") or 0)),
        "max": max(0.0, float(job.get("max") or 0)),
        "interval": int(job.get("interval") or 60),
        "duration": job.get("duration") if job.get("duration") in DUR_RU else "week",
        "until": (job.get("until") or "").strip()[:10],
        "notify": {k: bool((job.get("notify") or {}).get(k, d)) for k, d in
                   (("popup", True), ("phone", True), ("telegram", True))},
        "guar": "nogokz" if job.get("guar") == "nogokz" else "",
        "active": bool(job.get("active", True)),
        "created": old.get("created") or time.time(),
        "started": old.get("started") or time.time(),
        "runs": old.get("runs", 0), "found": old.get("found", 0),
        "last_run": old.get("last_run", 0), "last_new": old.get("last_new", 0),
        "last_error": old.get("last_error", ""), "initial_done": old.get("initial_done", False),
    }
    if j["interval"] not in INTERVALS:
        j["interval"] = min(INTERVALS, key=lambda x: abs(x - j["interval"]))
    if j["max"] and j["min"] > j["max"]:
        j["min"], j["max"] = j["max"], j["min"]
    if j["duration"] == "until" and not _parse_day(j["until"]):
        raise ValueError("Укажите дату окончания автопоиска")
    if not j["cats"] and not j["words"]:
        raise ValueError("Выберите хотя бы одну категорию или впишите слова для поиска")
    # срок или настройки изменились — считаем срок заново от сегодняшнего дня
    if (old and (old.get("duration") != j["duration"] or old.get("until") != j["until"])) or \
            (j["active"] and not old.get("active", True)):
        j["started"] = time.time()
    j["ends"] = ends_at(j)
    if j["active"] and j["ends"] and j["ends"] <= time.time():
        if j["duration"] == "until":
            raise ValueError("Дата окончания уже прошла — выберите другую")
        j["started"] = time.time()          # срок закончился, а задание включают снова — новый срок
        j["ends"] = ends_at(j)
    return j


def ends_at(j) -> float:
    if j["duration"] == "until":
        d = _parse_day(j["until"])
        return (d + timedelta(days=1)).timestamp() if d else 0
    days = DURATIONS.get(j["duration"], 7)
    return j["started"] + days * 86400 if days else 0


def due(j, now=None) -> bool:
    now = now or time.time()
    return j.get("active") and now - j.get("last_run", 0) >= j.get("interval", 60) * 60


def expired(j, now=None) -> bool:
    now = now or time.time()
    return bool(j.get("ends")) and now >= j["ends"]


def _left(sec):
    if sec <= 0:
        return "сейчас"
    m = int(sec // 60)
    if m < 60:
        return f"{m} мин"
    h = m // 60
    if h < 48:
        return f"{h} ч {m % 60:02d} мин" if h < 6 else f"{h} ч"
    return f"{h // 24} дн"


def describe(j, running_id="", now=None):
    """Состояние задания для экрана."""
    now = now or time.time()
    d = dict(j)
    if running_id == j["id"]:
        d["state"], d["state_ru"] = "running", "Ищет сейчас…"
    elif not j.get("active"):
        d["state"] = "finished" if j.get("ends") and now >= j["ends"] else "paused"
        d["state_ru"] = "Завершено" if d["state"] == "finished" else "На паузе"
    else:
        d["state"], d["state_ru"] = "active", "Работает"
    d["next_in"] = _left(j.get("last_run", 0) + j["interval"] * 60 - now) if j.get("active") else ""
    d["ends_in"] = ("бессрочно" if not j.get("ends") else _left(j["ends"] - now)) if j.get("active") else ""
    d["ends_ru"] = datetime.fromtimestamp(j["ends"]).strftime("%d.%m.%Y %H:%M") if j.get("ends") else "без срока"
    d["last_ru"] = datetime.fromtimestamp(j["last_run"]).strftime("%d.%m %H:%M") if j.get("last_run") else "ещё не искал"
    d["duration_ru"] = DUR_RU.get(j["duration"], "")
    return d


def snapshot(t: dict) -> dict:
    return {k: t.get(k) for k in SNAP if t.get(k) not in (None, "")}


def add_finds(store: dict, job_id: str, tenders: list) -> list:
    """Добавляет найденное в список находок. Возвращает только новые для этого списка."""
    finds = store.setdefault("finds", {})
    fresh = []
    now = time.time()
    for t in tenders:
        f = finds.get(t["id"])
        if f is None:
            f = finds[t["id"]] = {"id": t["id"], "jobs": [job_id], "found": now, "new": True, "hidden": False}
            fresh.append(t)
        elif job_id not in f["jobs"]:
            f["jobs"].append(job_id)
        f["t"] = snapshot(t)
    if len(finds) > MAX_FINDS:  # старые — убираем, начиная с самых давних
        for tid in sorted(finds, key=lambda k: finds[k]["found"])[:len(finds) - MAX_FINDS]:
            finds.pop(tid)
    return fresh


def deadline_bucket(days):
    if days is None:
        return "Срок не указан"
    if days < 0:
        return "Приём закрыт"
    if days < 3:
        return "Меньше 3 дней"
    if days < 7:
        return "3–7 дней"
    if days < 14:
        return "1–2 недели"
    return "Больше 2 недель"


BUCKETS = ["Меньше 3 дней", "3–7 дней", "1–2 недели", "Больше 2 недель", "Срок не указан", "Приём закрыт"]
SUM_BUCKETS = [(0, 100_000, "до 100 тыс."), (100_000, 500_000, "100–500 тыс."), (500_000, 1_000_000, "0,5–1 млн"),
               (1_000_000, 5_000_000, "1–5 млн"), (5_000_000, 1e18, "больше 5 млн")]


def sum_bucket(a):
    if not a:
        return "Сумма не указана"
    for lo, hi, name in SUM_BUCKETS:
        if lo <= a < hi:
            return name
    return "Сумма не указана"


def guar_bucket(t):
    g = t.get("guar")
    k = (g or {}).get("gokz")
    if not g:
        return "ГОКЗ ещё не проверен"
    if g.get("na"):
        return "Смотреть в объявлении"
    if not k:
        return "Не указано"
    if k["kind"] == "decl":
        return "Без ГОКЗ (декларация)"
    if k["kind"] == "pct":
        return f"ГОКЗ {k['pct']:g}%"
    return "ГОКЗ — фиксированная сумма"


def stats(items: list, job_names: dict) -> dict:
    """Сводка: сколько и на какую сумму — по сайтам, заданиям, категориям, срокам и размеру суммы."""
    def group(keyf, order=None):
        g = {}
        for t in items:
            keys = keyf(t)
            for k in (keys if isinstance(keys, list) else [keys]):
                r = g.setdefault(k, {"name": k, "count": 0, "sum": 0.0, "new": 0, "nosum": 0})
                r["count"] += 1
                r["sum"] += t.get("amount") or 0
                r["new"] += 1 if t.get("is_new") else 0
                r["nosum"] += 0 if t.get("amount") else 1
        rows = list(g.values())
        if order:
            rows.sort(key=lambda r: order.index(r["name"]) if r["name"] in order else 99)
        else:
            rows.sort(key=lambda r: (-r["sum"], -r["count"]))
        return rows

    return {
        "total": len(items), "sum": sum(t.get("amount") or 0 for t in items),
        "new": sum(1 for t in items if t.get("is_new")),
        "open": sum(1 for t in items if (t.get("days_left") is None or t["days_left"] >= 0)),
        "by_site": group(lambda t: t.get("source_name") or "Госзакупки КР"),
        "by_job": group(lambda t: [job_names.get(j, "Удалённое задание") for j in t.get("jobs", [])] or ["—"]),
        "by_cat": group(lambda t: t.get("cat_list") or ["Без категории"]),
        "by_deadline": group(lambda t: deadline_bucket(t.get("days_left")), BUCKETS),
        "by_sum": group(lambda t: sum_bucket(t.get("amount")), [b[2] for b in SUM_BUCKETS] + ["Сумма не указана"]),
        "by_type": group(lambda t: t.get("type") or "Не указано"),
        "by_guar": group(guar_bucket, ["Без ГОКЗ (декларация)", "ГОКЗ 0.5%", "ГОКЗ 1%", "ГОКЗ 2%", "ГОКЗ 3%", "ГОКЗ 5%"]),
    }


def to_csv(items: list, job_names: dict) -> bytes:
    """Таблица для Excel (точка с запятой, UTF-8 с BOM — Excel открывает по двойному щелчку)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Найдено", "Сайт", "Номер", "Название", "Заказчик", "Вид", "Сумма, сом", "ГОКЗ", "Срок подачи",
                "Осталось дней", "Категории", "Задание", "Ссылка"])
    for t in items:
        w.writerow([datetime.fromtimestamp(t.get("found_ts", 0)).strftime("%d.%m.%Y %H:%M") if t.get("found_ts") else "",
                    t.get("source_name", ""), t.get("number", ""), t.get("name", ""), t.get("org", ""), t.get("type", ""),
                    f'{t.get("amount") or 0:.2f}'.replace(".", ","), guar_bucket(t), t.get("deadline", ""),
                    "" if t.get("days_left") is None else int(t["days_left"]),
                    ", ".join(t.get("cat_list") or []), ", ".join(job_names.get(j, "") for j in t.get("jobs", [])),
                    t.get("url", "")])
    return ("﻿" + buf.getvalue()).encode("utf-8")
