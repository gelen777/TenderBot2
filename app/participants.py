"""Поиск по УЧАСТНИКАМ тендеров Портала ЭГЗ (goszakupki.okmot.kg): где участвовали, например, строительные компании.

Открытые данные портала:
  POST /api/public_search/searchExtended?first=<стр>&rows=100  {"status": [...]}  — вскрытые и завершённые тендеры
  GET  /api/public_submission/getSubmissionsbyTenderId?tenderId=<id>            — участники и их цены
Участники завершённых тендеров больше не меняются, поэтому они хранятся в кэше (data/egz_participants.json),
и повторный поиск идёт за секунды; заново читаются только новые и ещё не завершённые тендеры.
"""
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import egz

STATUSES = ["PROTOCOL_OPENED", "EVALUATION_APPLIED_BY_PROCUREMENT", "EVALUATION_COMPLATED",
            "EVALUATION_FIRST_PACKAGE_PUBLISHED", "EVALUATION_FIRST_STAGE_COMPLETED", "EVALUATION_SECOND_PACKAGE_OPENED",
            "EVALUATION_SECOND_STAGE_COMPLETED", "EVALUATION_THIRD_STAGE_COMPLETED", "WAITING_SIGN_CONTRACT",
            "CONTRACT_SIGNED", "FRAMEWORK_CONTRACT_SIGNED"]
FINAL = {"CONTRACT_SIGNED", "FRAMEWORK_CONTRACT_SIGNED"}

# «строительные компании»: по названию участника (рус., кырг., англ.)
BUILDERS = r"стро[йи]|курулуш|build|constr|констр|\bсму\b|\bпмк\b|\bдсу\b|дорстрой|ремстрой|монтаж|инжинир|бетон|асфальт|девелоп|архитект"
PRESETS = {"builders": ("🏗 Строительные компании", BUILDERS)}

STATUS_RU = {"PROTOCOL_OPENED": "Вскрытие проведено", "EVALUATION_COMPLATED": "Оценка завершена",
             "WAITING_SIGN_CONTRACT": "Ждёт договора", "CONTRACT_SIGNED": "Договор подписан",
             "FRAMEWORK_CONTRACT_SIGNED": "Рамочный договор", "EVALUATION_APPLIED_BY_PROCUREMENT": "Оценка утверждена"}

JOB = {"running": False, "done": 0, "total": 0, "msg": "", "q": "", "result": None, "error": ""}
_lock = threading.Lock()


def _rx(q: str):
    q = (q or "").strip()
    if q in PRESETS:
        return re.compile(PRESETS[q][1], re.I)
    words = [re.escape(w) for w in re.split(r"[\s,;]+", q.lower()) if len(w) >= 2]
    return re.compile("|".join(words), re.I) if words else None


def _list(e: egz.Egz):
    """Все вскрытые/завершённые тендеры портала (короткие записи)."""
    out, page = [], 0
    while True:
        r = e.s.post(e.base + f"/api/public_search/searchExtended?first={page}&rows=100", json={"status": STATUSES}, timeout=60)
        r.raise_for_status()
        j = r.json()
        items = j.get("content") or []
        out += items
        JOB["msg"] = f"Список вскрытых тендеров: {len(out)} из {j.get('totalElements', '?')}"
        if j.get("last", True) or not items:
            return out
        page += 1


def scan(q: str, cache_file: str, workers: int = 8) -> dict:
    rx = _rx(q)
    if not rx:
        raise ValueError("Напишите, кого искать среди участников (например: строй)")
    e = egz.Egz()
    try:
        cache = json.load(open(cache_file, encoding="utf-8"))
    except Exception:
        cache = {}
    items = _list(e)
    todo = [t for t in items if t["id"] not in cache or not (cache[t["id"]].get("final") and t.get("status") in FINAL)]
    JOB.update(total=len(todo), done=0)

    def one(t):
        try:
            subs = e.get(f"/api/public_submission/getSubmissionsbyTenderId?tenderId={t['id']}") or []
            parts = [{"n": (s.get("companyName") or "").strip(), "inn": str(s.get("companyInn") or ""),
                      "p": round(sum(float(l.get("totalAmount") or 0) for l in (s.get("lots") or []) if not l.get("priceHidden")), 2)}
                     for s in subs]
            cache[t["id"]] = {"parts": parts, "final": t.get("status") in FINAL, "ts": time.time()}
        except Exception:
            pass
        JOB["done"] += 1
        JOB["msg"] = f"Читаю участников: {JOB['done']} из {JOB['total']}"

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    tmp = cache_file + ".tmp"
    json.dump(cache, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, cache_file)

    hits = []
    for t in items:
        parts = (cache.get(t["id"]) or {}).get("parts") or []
        found = [p for p in parts if rx.search(p["n"])]
        if not found:
            continue
        rec = egz.record(t)
        rec.update(status=STATUS_RU.get(t.get("status"), rec.get("status")), status_code=t.get("status"),
                   date=egz._dt(t.get("dateContest")), parts=sorted(parts, key=lambda p: p["p"] or 9e18),
                   matched=[p["n"] for p in found])
        hits.append(rec)
    hits.sort(key=lambda r: _date_key(r.get("date", "")), reverse=True)
    firms = {}
    for h in hits:
        for n in h["matched"]:
            firms[n] = firms.get(n, 0) + 1
    return {"q": q, "label": PRESETS.get(q, (q,))[0], "checked": len(items), "found": len(hits),
            "firms": sorted(([n, c] for n, c in firms.items()), key=lambda x: -x[1]), "items": hits,
            "time": time.strftime("%d.%m.%Y %H:%M")}


def _date_key(d: str) -> str:
    m = re.match(r"(\d\d)\.(\d\d)\.(\d{4})\s*(\d\d:\d\d)?", d or "")
    return f"{m.group(3)}{m.group(2)}{m.group(1)}{m.group(4) or ''}" if m else ""


def start(q: str, cache_file: str, result_file: str):
    with _lock:
        if JOB["running"]:
            return False
        JOB.update(running=True, done=0, total=0, msg="Начинаю…", q=q, error="")

    def work():
        try:
            res = scan(q, cache_file)
            JOB["result"] = res
            json.dump(res, open(result_file, "w", encoding="utf-8"), ensure_ascii=False)
            JOB["msg"] = f"Готово: найдено тендеров — {res['found']} (просмотрено {res['checked']})"
        except Exception as ex:
            JOB["error"] = str(ex)
            JOB["msg"] = f"Не получилось: {ex}"
        finally:
            JOB["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return True
