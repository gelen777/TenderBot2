"""Контакты участников тендеров (поставщиков) из открытых реестров:

  1. Портал ЭГЗ (goszakupki.okmot.kg): поиск поставщика по ИНН → карточка: рабочий телефон, адрес, сайт. Быстро, простыми запросами.
  2. Реестр поставщиков zakupki.gov.kg (popp): та же компания по ИНН → карточка: электронная почта, телефон, адрес.
     Сайт на JSF, поэтому в невидимом браузере (Playwright), по одному на всех.

Кэш — data/contacts.json (зашифрован, как остальные данные), обновляется раз в 30 дней.
"""
from __future__ import annotations

import re
import time

TTL = 30 * 86400
POPP_REG = "https://zakupki.gov.kg/popp/view/services/registry/suppliers.xhtml"


def phones(s: str) -> list:
    """«0552472524, (0312) 62-53-13» → ['0552472524', '0312625313'] — каждый номер отдельно."""
    out = []
    for part in re.split(r"[,;/]|\s{2,}|\bи\b", s or ""):
        d = re.sub(r"\D", "", part)
        if len(d) >= 9 and d not in out:
            out.append(d)
    return out


def wa(num: str) -> str:
    """Номер для WhatsApp (wa.me) — только мобильные Кыргызстана: 0 5xx/7xx/9xx/2xx … или +996 …; городские — пусто."""
    d = re.sub(r"\D", "", num or "")
    if d.startswith("996") and len(d) == 12:
        d = d[3:]
    elif d.startswith("0") and len(d) == 10:
        d = d[1:]
    if len(d) == 9 and d[0] in "2579":
        return "996" + d
    return ""


def nice(num: str) -> str:
    """0552472524 → 0552 47 25 24 (для чтения)."""
    d = re.sub(r"\D", "", num or "")
    if d.startswith("996") and len(d) == 12:
        d = "0" + d[3:]
    if len(d) == 10:
        return f"{d[:4]} {d[4:6]} {d[6:8]} {d[8:]}"
    return num


def _clean(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return "" if s.lower() in ("none", "null", "-", "—") else s


def egz_card(e, inn: str) -> dict:
    """Карточка поставщика на Портале ЭГЗ по ИНН."""
    r = e.s.post(e.base + "/api/main/public/company/suppliers?first=0&rows=5", json={"inn": inn}, timeout=30)
    r.raise_for_status()
    found = [c for c in (r.json().get("content") or []) if str(c.get("inn")) == inn]
    if not found:
        return {}
    c = e.s.get(e.base + f"/api/main/public/company/get/{found[0]['id']}", timeout=30).json()
    return {"name": _clean(c.get("title")), "phone": _clean(c.get("workPhone")),
            "address": _clean(c.get("factAddress")) or _clean(c.get("legalAddress")), "site": _clean(c.get("website"))}


def egz_company(e, inn: str) -> dict:
    """Открытые сведения о компании с Портала ЭГЗ по ИНН: форма, дата регистрации, адреса, город, телефон, банк, сайт.
    Номер счёта не берём."""
    r = e.s.post(e.base + "/api/main/public/company/suppliers?first=0&rows=5", json={"inn": inn}, timeout=20)
    r.raise_for_status()
    found = [c for c in (r.json().get("content") or []) if str(c.get("inn")) == inn]
    if not found:
        return {"none": True}
    c = e.s.get(e.base + f"/api/main/public/company/get/{found[0]['id']}", timeout=20).json()
    return {k: v for k, v in {"title": _clean(c.get("title")), "form": _clean(c.get("legalFormName")), "since": _clean(c.get("dateCreated")),
                              "status": {"ACTIVE": "действует", "BLOCKED": "заблокирован"}.get(c.get("status"), _clean(c.get("status"))),
                              "legal": _clean(c.get("legalAddress")), "fact": _clean(c.get("factAddress")),
                              "city": _clean((c.get("ate") or {}).get("hierarchyTree")), "phone": _clean(c.get("workPhone")),
                              "site": _clean(c.get("website")), "bank": _clean((c.get("bank") or {}).get("name")),
                              "country": _clean((c.get("country") or {}).get("title"))}.items() if v}


def egz_find_inn(e, name: str, norm=lambda s: s.lower()) -> str:
    """ИНН поставщика по названию (реестр Портала ЭГЗ). Только если название совпало однозначно."""
    core = re.sub(r'^(ОсОО|ОАО|ЗАО|ИП|ОДО|ГП|МП|ОФ|ОО)\s*', "", name.strip()).strip(' "«»')
    if len(core) < 3:
        return ""
    r = e.s.post(e.base + "/api/main/public/company/suppliers?first=0&rows=20", json={"title": core}, timeout=30)
    r.raise_for_status()
    want = norm(name)
    hits = {str(c.get("inn")) for c in (r.json().get("content") or []) if norm(c.get("title") or "") == want and c.get("inn")}
    return hits.pop() if len(hits) == 1 else ""


POPP_FIELDS = {"email": r"электронная почта|e-?mail", "phone": r"рабочий телефон|телефон", "address": r"фактический адрес|юридический адрес",
               "site": r"веб-?сайт|сайт"}


def parse_popp_card(text: str) -> dict:
    """Текст карточки поставщика («Подпись<TAB>значение» по строкам) → поля."""
    out = {}
    for line in (text or "").splitlines():
        if "\t" not in line:
            continue
        k, v = line.split("\t", 1)
        k, v = k.strip().lower(), _clean(v)
        if not v:
            continue
        for f, rx in POPP_FIELDS.items():
            if f not in out and re.fullmatch(rx, k):
                out[f] = v
    if out.get("email") and not re.search(r"\S+@\S+\.\S+", out["email"]):
        out.pop("email")
    return out


def popp_cards(inns: list, say=lambda m: None) -> dict:
    """Карточки нескольких поставщиков из реестра zakupki.gov.kg (один невидимый браузер на всех)."""
    from playwright.sync_api import sync_playwright
    import scraper
    res = {}
    with sync_playwright() as pw:
        br = scraper.launch_browser(pw, True)
        try:
            pg = br.new_page(locale="ru-RU", user_agent=scraper.HEADERS["User-Agent"])
            pg.set_default_timeout(45000)
            for k, inn in enumerate(inns):
                say(f"Контакты из реестра поставщиков: {k + 1} из {len(inns)}")
                try:
                    pg.goto(POPP_REG, wait_until="load")
                    box = pg.query_selector_all("input[type=text]")[0]
                    box.fill(inn)
                    pg.click('button:has-text("Найти"), input[value="Найти"]')
                    link = None
                    for _ in range(30):
                        pg.wait_for_timeout(500)
                        rows = [r for r in pg.query_selector_all("tbody tr") if inn in (r.inner_text() or "")]
                        if rows:
                            link = rows[0].query_selector("a")
                            break
                    if not link:
                        res[inn] = {}
                        continue
                    link.click()
                    for _ in range(30):
                        pg.wait_for_timeout(500)
                        if re.search(r"Электронная почта|Рабочий телефон", pg.inner_text("body")):
                            break
                    res[inn] = parse_popp_card(pg.inner_text("body"))
                except Exception:  # noqa: BLE001 — одна компания не открылась, остальные читаем дальше
                    res[inn] = None
        finally:
            br.close()
    return res


def merge(a: dict, b: dict) -> dict:
    """ЭГЗ + реестр popp: почта — из реестра, телефоны — все разные из обоих."""
    out = {"name": a.get("name") or b.get("name") or "", "email": b.get("email") or a.get("email") or "",
           "address": a.get("address") or b.get("address") or "", "site": a.get("site") or b.get("site") or ""}
    nums = []
    for s in (a.get("phone"), b.get("phone")):
        for n in phones(s or ""):
            if n[-9:] not in [x[-9:] for x in nums]:
                nums.append(n)
    out["phones"] = [{"n": nice(n), "tel": n, "wa": wa(n)} for n in nums]
    return out


def fresh(rec) -> bool:
    return bool(rec) and time.time() - rec.get("ts", 0) < TTL and rec.get("full")
