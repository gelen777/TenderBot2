"""Реквизиты закупающей организации: где их взять, если письма к тендеру нет или его не удалось прочитать.

Источники (по порядку надёжности):
  1. Письмо «Официальное информационное письмо по банковскому реквизиту» в тендере (scraper.fetch_detail_full).
  2. Другие приложения тендера с реквизитами в названии («реквизиты», «ГОКЗ», «банк», «счёт»).
  3. Текст карточки тендера (иногда счёт и БИК написаны прямо в условиях ГОКЗ).
  4. Карточка организации на портале (ссылка «Наименование организации» в объявлении).
  5. Реестр закупающих организаций на портале — поиск по названию или ИНН.
  6. Реквизиты, которые пользователь уже вводил для этой организации (server.F_ORGBANK).

Порталы zakupki.gov.kg и zakupki.okmot.kg — одна платформа (JSF/PrimeFaces): ссылки на карточки работают
через отправку формы, поэтому страницы открываются в браузере (Playwright), а не простыми запросами.
"""
from __future__ import annotations

import os
import re
import time
from difflib import SequenceMatcher
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import bankdoc

REGISTRY_PATH = "/popp/view/services/registry/procurementEntities.xhtml"
SITES = {"gov": "https://zakupki.gov.kg", "okmot": "https://zakupki.okmot.kg"}
ATTACH_RX = re.compile(r"реквизит|гокз|гопп|банк|сч[её]т|bank|account", re.I)

FIELD_RX = [  # (ключ, регулярка по подписи)
    ("inn", r"\bинн\b|tin|vat number|идентификационн"),
    ("okpo", r"окпо"),
    ("bik", r"\bбик\b|\bbik\b|bic"),
    ("account", r"р\s*/\s*с|расч[её]тн\w* сч|лицев\w* сч|номер сч|сч[её]т|account"),
    ("bank", r"наименование банка|\bбанк\b|bank"),
    ("address", r"юридическ\w* адрес|фактическ\w* адрес|^адрес|address"),
    ("phone", r"телефон|phone"),
    ("email", r"e-?mail|электронн\w* почт"),
    ("head", r"руководител|директор|head|глава"),
    ("name", r"наименование организации|полное наименование|name of (company|organization)"),
]


def _t(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el is not None else ""


def norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„()]", " ", s)
    for w in ("учреждение", "у-е", "государственное", "муниципальное", "предприятие", "гп", "мп", "оао", "осоо", "ао"):
        s = re.sub(rf"(?<![а-яa-z]){re.escape(w)}(?![а-яa-z])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def similar(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.9
    return SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------- разбор страницы
def label_pairs(soup) -> list[tuple[str, str]]:
    """Пары «подпись → значение» в любых привычных для портала видах разметки."""
    pairs = []
    for lab in soup.select("span.label, label, .label, th"):
        k = _t(lab).rstrip(":")
        if not k or len(k) > 90:
            continue
        val = ""
        sib = lab.find_next_sibling()
        if sib is not None and sib.name in ("span", "div", "td", "dd", "a", "input", "p"):
            val = sib.get("value", "") if sib.name == "input" else _t(sib)
        if not val and lab.parent is not None:
            full = _t(lab.parent)
            if full.startswith(_t(lab)):
                val = full[len(_t(lab)):].strip(" :")
        if not val and lab.get("for"):
            inp = soup.find(id=lab["for"])
            if inp is not None:
                val = inp.get("value", "") or _t(inp)
        if val and val != k:
            pairs.append((k, val[:300]))
    for tr in soup.select("tr"):
        tds = tr.find_all(["td", "th"], recursive=False)
        if len(tds) == 2:
            k, v = _t(tds[0]).rstrip(":"), _t(tds[1])
            if k and v and len(k) < 90:
                pairs.append((k, v[:300]))
    for dt in soup.select("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is not None:
            pairs.append((_t(dt).rstrip(":"), _t(dd)[:300]))
    return pairs


def parse_card(html: str, page_url: str = "") -> dict:
    """Карточка организации → {name, inn, okpo, address, phone, email, head, bank, bik, account, letters, found}."""
    soup = BeautifulSoup(html or "", "lxml")
    out = {k: "" for k, _ in FIELD_RX}
    for k, v in label_pairs(soup):
        kl = k.lower()
        for key, rx in FIELD_RX:
            if not out[key] and re.search(rx, kl):
                out[key] = v
                break
    # нормализуем цифры
    for key, n in (("inn", 14), ("okpo", 8), ("bik", 6), ("account", 16)):
        d = re.sub(r"\D", "", out[key])
        out[key] = d[:n] if len(d) >= n else ("" if key in ("bik", "account") else out[key])
    # всё, что не нашлось по подписям, — по тексту страницы
    text = soup.get_text("\n")
    req = bankdoc.parse_requisites(text, out["name"])
    for k in ("bik", "account", "bank", "inn"):
        if not out[k] and req.get(k):
            out[k] = req[k]
    if out["bik"][:3] in bankdoc.BANKS_BY_BIK and not out["bank"]:
        out["bank"] = bankdoc.BANKS_BY_BIK[out["bik"][:3]]
    # письма/файлы с реквизитами на карточке
    out["letters"] = []
    for a in soup.select("a[href]"):
        label = _t(a.find_parent(["div", "tr", "li"]) or a)
        if ("download" in a["href"] or re.search(r"\.(pdf|docx?|jpe?g|png|xlsx?)\b", _t(a), re.I)) and ATTACH_RX.search(label + " " + _t(a)):
            out["letters"].append({"name": _t(a) or "реквизиты", "url": urljoin(page_url, a["href"])})
    out["found"] = bool(out["account"] or out["bik"])
    return out


def from_tender_text(det: dict) -> dict:
    """Счёт/БИК прямо в тексте объявления (например, в условиях ГОКЗ)."""
    f = det.get("fields") or {}
    text = "\n".join(f"{k}: {v}" for k, v in f.items() if not k.startswith("_"))
    req = bankdoc.parse_requisites(text)
    if not (req.get("account") and req.get("bik")):  # одна цифра без подписей — слишком ненадёжно
        req["found"] = False
    return req


def tender_attachments(det: dict) -> list[dict]:
    """Приложения тендера, похожие на реквизиты (кроме уже найденного письма)."""
    seen = {(det.get("bank_letter") or {}).get("url")}
    out = []
    for a in det.get("attachments") or []:
        name = a.get("name", "") if isinstance(a, dict) else str(a)
        url = a.get("url", "") if isinstance(a, dict) else ""
        if url and url not in seen and ATTACH_RX.search(name):
            out.append({"name": name, "url": url})
    return out


# ---------------------------------------------------------------- браузер
def _wait(page, ms=15000):
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass


def _dump(debug_dir, name, html):
    if not debug_dir:
        return
    try:
        os.makedirs(debug_dir, exist_ok=True)
        with open(os.path.join(debug_dir, name), "w", encoding="utf-8") as f:
            f.write(html)
    except OSError:
        pass


def open_org_card_from_tender(page, debug_dir=None) -> str:
    """На открытой странице объявления нажимает на название организации и возвращает HTML карточки."""
    link = page.locator('div:has(> span.label:text-matches("Наименование организации|Name of (company|organization)", "i")) a').first
    if not link.count():
        link = page.locator('span.label:text-matches("Наименование организации", "i") ~ a').first
    if not link.count():
        return ""
    before = page.url  # noqa: F841
    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
            try:
                link.click(timeout=5000)
            except Exception:
                link.evaluate("e => e.click()")
    except Exception:
        pass
    _wait(page)
    html = page.content()
    _dump(debug_dir, "org_card_from_tender.html", html)
    return html


def registry_search(page, base: str, query: str, debug_dir=None) -> list[dict]:
    """Поиск в реестре закупающих организаций по ИНН (если цифры) или по названию. Возвращает найденные строки."""
    page.goto(base + REGISTRY_PATH, wait_until="domcontentloaded")
    _wait(page)
    by_inn = bool(re.fullmatch(r"\d{10,14}", query.strip()))
    # поле ищем по подписи рядом (ИНН / Наименование), иначе — первое/второе текстовое поле фильтра
    idx = page.evaluate("""(byInn) => {
        const ins = [...document.querySelectorAll('input[type=text], input:not([type])')].filter(i => i.offsetParent !== null);
        const lab = i => { let t = ''; const id = i.id && document.querySelector(`label[for="${CSS.escape(i.id)}"]`);
            if (id) t = id.innerText; let e = i; for (let k = 0; k < 4 && !t; k++) { e = e.parentElement; if (!e) break;
            const l = e.querySelector('label, .label, span'); if (l && l !== i) t = l.innerText; }
            return (t + ' ' + (i.placeholder || '') + ' ' + (i.getAttribute('aria-label') || '')).toLowerCase(); };
        const rx = byInn ? /инн|inn|vat|tin/ : /наимен|назван|name/;
        let k = ins.findIndex(i => rx.test(lab(i)));
        if (k < 0) k = byInn ? 0 : Math.min(1, ins.length - 1);
        ins.forEach((i, n) => i.setAttribute('data-tb-idx', n));
        return k; }""", by_inn)
    inp = page.locator(f'input[data-tb-idx="{idx}"]')
    if not inp.count():
        return []
    inp.fill(query.strip())
    inp.press("Enter")
    _wait(page, 8000)
    btn = page.locator('button:text-matches("Найти|Поиск|Искать|Search|Применить", "i"), a:text-matches("^(Найти|Поиск|Search)$", "i")').first
    if btn.count():
        try:
            btn.click(timeout=4000)
        except Exception:
            pass
        _wait(page, 10000)
    time.sleep(0.8)
    html = page.content()
    _dump(debug_dir, "registry_search.html", html)
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for i, tr in enumerate(soup.select("tbody tr")):
        tds = tr.find_all("td", recursive=False)
        a = tr.find("a")
        if not a or len(tds) < 2:
            continue
        inn = next((re.sub(r"\D", "", _t(td)) for td in tds if re.fullmatch(r"\d{10,14}", re.sub(r"\D", "", _t(td)) or "-")), "")
        rows.append({"i": i, "name": _t(a), "inn": inn, "type": _t(tds[2]) if len(tds) > 2 else "",
                     "status": _t(tds[3]) if len(tds) > 3 else ""})
    return rows


def open_registry_row(page, name: str, debug_dir=None) -> str:
    link = page.locator("tbody tr a", has_text=name).first
    if not link.count():
        return ""
    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
            try:
                link.click(timeout=5000)
            except Exception:
                link.evaluate("e => e.click()")
    except Exception:
        pass
    _wait(page)
    html = page.content()
    _dump(debug_dir, "org_card_from_registry.html", html)
    return html


def read_file_requisites(ctx, item: dict, save_dir: str, org: str = "") -> dict:
    """Скачать файл (в той же сессии браузера) и прочитать реквизиты."""
    from scraper import _save_letter
    r = ctx.request.get(item["url"], timeout=60000)
    if not r.ok:
        return {"found": False, "how": f"файл не скачался (код {r.status})"}
    ctype = (r.headers.get("content-type") or "").lower()
    if "text/html" in ctype:
        return {"found": False, "how": "вместо файла сайт вернул страницу (нужен вход или ссылка устарела)"}
    path = _save_letter(r.body(), r.headers, item["name"], save_dir)
    text, how = bankdoc.text_from_file(path)
    req = bankdoc.parse_requisites(text, org)
    req.update({"file": path, "how": how, "letter": item["name"]})
    if not text.strip():
        req["how"] = how + (f" — {bankdoc.LAST_OCR_NOTE}" if getattr(bankdoc, "LAST_OCR_NOTE", "") else "")
    return req


def find_by_name(query: str, site: str = "gov", save_dir: str | None = None, debug_dir: str | None = None,
                 progress=None, headless=True) -> dict:
    """Инструмент «напиши название — найди реквизиты»: реестр → карточка → письмо на карточке."""
    from playwright.sync_api import sync_playwright
    from scraper import HEADERS, launch_browser
    base = SITES.get(site, site if str(site).startswith("http") else SITES["gov"])

    def say(m):
        if progress:
            progress(m)
    res = {"query": query, "site": base, "matches": [], "card": None, "tried": []}
    with sync_playwright() as p:
        b = launch_browser(p, headless)
        try:
            ctx = b.new_context(locale="ru-RU", user_agent=HEADERS["User-Agent"])
            page = ctx.new_page()
            page.set_default_timeout(45000)
            say("Ищу в реестре закупающих организаций…")
            rows = registry_search(page, base, query, debug_dir)
            if not rows:
                res["tried"].append({"source": "Реестр закупающих организаций", "ok": False, "note": "по запросу ничего не найдено"})
                return res
            by_inn = re.fullmatch(r"\d{10,14}", query.strip())
            rows.sort(key=lambda r: -(1.0 if by_inn and r["inn"] == query.strip() else similar(r["name"], query)))
            res["matches"] = rows[:10]
            best = rows[0]
            res["tried"].append({"source": "Реестр закупающих организаций", "ok": True,
                                 "note": f"найдено: {len(rows)}; открываю «{best['name']}»"})
            say(f"Открываю карточку «{best['name'][:60]}»…")
            html = open_registry_row(page, best["name"], debug_dir)
            card = parse_card(html, page.url) if html else {"found": False, "letters": []}
            card["name"] = card.get("name") or best["name"]
            card["inn"] = card.get("inn") or best["inn"]
            res["tried"].append({"source": "Карточка организации", "ok": card["found"],
                                 "note": "есть счёт/БИК" if card["found"] else "счёта и БИК на карточке нет"})
            if not card["found"] and save_dir:
                for L in card.get("letters", [])[:3]:
                    say(f"Читаю «{L['name'][:50]}»…")
                    try:
                        r = read_file_requisites(ctx, L, save_dir, card["name"])
                    except Exception as e:  # noqa: BLE001
                        r = {"found": False, "how": str(e)[:120]}
                    res["tried"].append({"source": f"Файл на карточке: {L['name']}", "ok": r.get("found"), "note": r.get("how", "")})
                    if r.get("found"):
                        card.update({k: r[k] for k in ("bik", "account", "bank") if r.get(k)})
                        card["found"] = True
                        card["file"] = r.get("file")
                        break
            res["card"] = card
        finally:
            b.close()
    return res
