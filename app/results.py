"""Итоги тендера: протокол вскрытия (кто участвовал, какие цены) и оценка (кто победил).

Порталы zakupki.gov.kg и zakupki.okmot.kg (одна платформа):
  • в карточке объявления ссылка «Протокол вскрытия» → таблица участников с ценами по лотам;
  • ссылка «Просмотр оценки предложения» → по каждому лоту список победителей:
    «(Подтверждено)» — победитель, «(присвоено 2 место)» — резерв.
Ссылки работают через форму JSF, поэтому страницы открываются в браузере (Playwright).
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from difflib import SequenceMatcher

from bs4 import BeautifulSoup

LEGAL = [
    "общество с ограниченной ответственностью", "открытое акционерное общество", "закрытое акционерное общество",
    "акционерное общество", "индивидуальный предприниматель", "частный предприниматель", "государственное предприятие",
    "жоопкерчилиги чектелген коом", "осоо", "оао", "зао", "ао", "ип", "чп", "тоо", "ооо", "llc", "ltd",
]


def _txt(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def norm_name(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[«»\"'“”„.,;:()№]", " ", s)
    for lf in sorted(LEGAL, key=len, reverse=True):
        s = re.sub(rf"(?<![а-яa-z]){re.escape(lf)}(?![а-яa-z])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def my_names(profile: dict) -> list[str]:
    out = []
    for k in ("company_name", "director_name"):
        if profile.get(k):
            out.append(profile[k])
    if profile.get("legal_form") and profile.get("company_name"):
        out.append(f'{profile["legal_form"]} {profile["company_name"]}')
    for x in re.split(r"[;\n]", profile.get("site_names") or ""):
        if x.strip():
            out.append(x.strip())
    return [n for n in {norm_name(x) for x in out} if len(n) >= 3]


def is_me(name: str, mine: list[str]) -> bool:
    n = norm_name(name)
    if not n or not mine:
        return False
    nt = set(n.split())
    for m in mine:
        if n == m:
            return True
        if len(m) >= 5 and (m in n or (len(n) >= 5 and n in m)):
            return True
        mt = set(m.split())
        if len(mt) >= 2 and len(mt & nt) >= min(len(mt), 3) and len(mt & nt) >= 2:
            return True  # ФИО в другом порядке / без отчества
        if SequenceMatcher(None, n, m).ratio() >= 0.9:
            return True
    return False


def _num(s):
    s = (s or "").replace("\xa0", "").replace(" ", "")
    m = re.search(r"\d+(?:[.,]\d+)?", s)
    return float(m.group(0).replace(",", ".")) if m else 0.0


def _kv(soup):
    """Пары «подпись — значение» из шапки (таблицы public-table)."""
    out = {}
    for tr in soup.select("table.public-table tr, table.display-table tr"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) == 2:
            k = _txt(tds[0]).rstrip(":").strip()
            if k and len(k) < 80 and k not in out:
                out[k] = _txt(tds[1])
    return out


def parse_opening(html: str) -> dict:
    """Протокол вскрытия → участники и их цены по лотам."""
    soup = BeautifulSoup(html, "lxml")
    kv = _kv(soup)
    parts = []
    body = soup.select_one("#submissions_data") or soup
    for tr in body.select("tr[data-ri]"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 3:
            continue
        lots = []
        for ltr in tds[2].select("tr"):
            c = ltr.find_all("td")
            if not c:
                continue
            lot_txt = _txt(c[0])
            price = _num(_txt(c[-1])) if len(c) > 1 else 0.0
            m = re.match(r"([A-Za-zА-Яа-я]?\d+[\w-]*)\s*:\s*(.*)", lot_txt)
            lots.append({"lot": m.group(1) if m else lot_txt, "lot_name": m.group(2) if m else "", "price": price})
        tax = social = ""
        if len(tds) >= 10:
            tax = _txt(tds[7]).split("Задолженность :")[-1].strip() if "Задолженность" in _txt(tds[7]) else ""
            social = _txt(tds[9]).split("Задолженность :")[-1].strip() if "Задолженность" in _txt(tds[9]) else ""
        parts.append({"n": len(parts) + 1, "name": _txt(tds[1]), "lots": lots,
                      "currency": _txt(tds[3]) if len(tds) > 3 else "",
                      "guarantee": " ".join(x for x in (_txt(tds[4]), _txt(tds[5])) if x and x != "-") if len(tds) > 5 else "",
                      "tax_debt": tax, "social_debt": social})
    date = ""
    m = re.search(r"Дата вскрытия предложений\s*(\d{1,2} \S+ \d{4} [\d:]+)", soup.get_text(" "))
    if m:
        date = m.group(1)
    return {"date": date or kv.get("Дата вскрытия предложений", ""), "participants": parts}


def parse_evaluation(html: str) -> dict:
    """Итоги оценки → по каждому лоту победитель и места."""
    soup = BeautifulSoup(html, "lxml")
    kv = _kv(soup)
    lots = []
    body = soup.select_one("#table_data")
    rows = body.select("tr[data-ri]") if body else [
        tr for tr in soup.select("tr[data-ri]") if tr.select(".ui-datalist-item") or len(tr.find_all("td", recursive=False)) == 7]
    for tr in rows:
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 5:
            continue
        winners = []
        items = tds[3].select("li") or ([tds[3]] if _txt(tds[3]) else [])
        for li in items:
            nm_el = li.select_one("span[id$=name]")
            mark_el = li.select_one(".text-results")
            if nm_el:
                name, mark = _txt(nm_el), _txt(mark_el).strip("() ")
            else:
                full = _txt(li)
                m = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", full)
                name, mark = (m.group(1), m.group(2)) if m else (full, "")
            low = mark.lower()
            pm = re.search(r"(\d+)\s*мест", low)
            place = int(pm.group(1)) if pm else (1 if re.search(r"подтвержд|победител|1 мест", low) else 0)
            win = bool(re.search(r"подтвержд|победител", low)) or place == 1
            winners.append({"name": name, "mark": mark, "place": place, "win": win})
        if winners and not any(w["win"] for w in winners) and len(winners) == 1 and not winners[0]["mark"]:
            winners[0]["win"] = True
            winners[0]["place"] = 1
        lots.append({"lot": _txt(tds[1]), "name": _txt(tds[2]), "winners": winners, "price": _num(_txt(tds[4])),
                     "cancel": _txt(tds[5]) if len(tds) > 5 else "", "plan": _num(_txt(tds[6])) if len(tds) > 6 else 0.0})
    return {"published": kv.get("Дата публикации итогов оценки", ""), "lots": lots}


def summarize(opening: dict | None, evaluation: dict | None, mine: list[str]) -> dict:
    """Что это значит для нас: участвовали ли, место по цене, выиграли ли."""
    res = {"participated": False, "my_lots": [], "win": False, "won_lots": [], "lost_lots": [], "reserve_lots": [],
           "stage": "evaluated" if evaluation and evaluation.get("lots") else ("opened" if opening and opening.get("participants") else "none")}
    by_lot = {}
    for p in (opening or {}).get("participants", []):
        p["me"] = is_me(p["name"], mine)
        for l in p["lots"]:
            by_lot.setdefault(l["lot"], []).append((l["price"], p["name"], p["me"]))
    for lot, arr in by_lot.items():
        arr.sort(key=lambda x: (x[0] or 1e18))
        for i, (price, name, me) in enumerate(arr, 1):
            if me:
                res["participated"] = True
                res["my_lots"].append({"lot": lot, "price": price, "rank": i, "of": len(arr), "best": arr[0][0]})
    for l in (evaluation or {}).get("lots", []):
        mine_here = [w for w in l["winners"] if is_me(w["name"], mine)]
        for w in l["winners"]:
            w["me"] = is_me(w["name"], mine)
        if mine_here:
            res["participated"] = True
            w = mine_here[0]
            if w["win"]:
                res["won_lots"].append({"lot": l["lot"], "name": l["name"], "price": l["price"]})
            elif w["place"]:
                res["reserve_lots"].append({"lot": l["lot"], "name": l["name"], "place": w["place"]})
        elif any(m["lot"] == l["lot"] for m in res["my_lots"]):
            res["lost_lots"].append({"lot": l["lot"], "name": l["name"],
                                     "winner": next((w["name"] for w in l["winners"] if w["win"]), "") or l.get("cancel", "")})
    res["win"] = bool(res["won_lots"])
    return res


# ---------------------------------------------------------------- загрузка с сайта
def _click_link(page, text):
    loc = page.locator(f'a:text-is("{text}")')
    if not loc.count():
        loc = page.locator(f'a:has-text("{text}")')
    if not loc.count():
        return False
    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=45000):
            try:
                loc.first.click(timeout=5000)
            except Exception:
                loc.first.evaluate("e => e.click()")
    except Exception:
        pass
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    return True


def fetch_results(tender: dict, progress=None, headless=True) -> dict:
    """Открывает объявление и забирает протокол вскрытия и итоги оценки (если уже есть)."""
    from scraper import HEADERS, launch_browser
    url = tender.get("url", "")
    out = {"checked": datetime.now().strftime("%d.%m.%Y %H:%M"), "opening": None, "evaluation": None,
           "status": "", "error": "", "supported": True}
    if tender.get("kind") == "egz" or "goszakupki.okmot.kg" in url:   # портал ЭГЗ: открытые данные, без браузера
        import egz
        r = egz.fetch_results(tender)
        out.update(opening=r["opening"], evaluation=r["evaluation"], status=r["status"], error=r["error"])
        if not r["opening"] and not r["evaluation"] and not r["error"]:
            out["error"] = "Протокола вскрытия на портале пока нет."
        return out
    if tender.get("kind") in ("tenderskg", "generic") or "tenders.kg" in url or "/popp/" not in url:
        out["supported"] = False
        out["error"] = "На этом сайте итоги публикуются не в стандартном виде — смотрите их на сайте."
        return out

    def say(m):
        if progress:
            progress(m)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = launch_browser(p, headless)
        try:
            page = b.new_context(locale="ru-RU", user_agent=HEADERS["User-Agent"]).new_page()
            page.set_default_timeout(45000)
            say("Открываю объявление…")
            page.goto(url, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            html = page.content()
            for code in ("EVALUATION_COMPLATED", "EVALUATION_COMPLETED", "CONTRACT_SIGNED", "PROTOCOL_OPENED", "INCOMPLETE",
                         "CANCELLED", "CANCELED", "VERIFIED_PUBLISHED"):
                if code in html:
                    out["status"] = code
                    break
            has_eval = page.locator('a:has-text("Просмотр оценки предложения")').count() > 0
            if _click_link(page, "Протокол вскрытия"):
                say("Читаю протокол вскрытия…")
                page.wait_for_timeout(800)
                out["opening"] = parse_opening(page.content())
                if not has_eval:
                    has_eval = page.locator('a:has-text("Просмотр оценки предложения"), span:text-is("Просмотр оценки предложения")').count() > 0
                    if has_eval:
                        _click_link(page, "Просмотр оценки предложения")
                        say("Читаю итоги оценки…")
                        page.wait_for_timeout(800)
                        out["evaluation"] = parse_evaluation(page.content())
                        has_eval = False
            if has_eval:
                page.goto(url, wait_until="domcontentloaded")
                try:
                    page.wait_for_load_state("networkidle", timeout=20000)
                except Exception:
                    pass
                if _click_link(page, "Просмотр оценки предложения"):
                    say("Читаю итоги оценки…")
                    page.wait_for_timeout(800)
                    out["evaluation"] = parse_evaluation(page.content())
        finally:
            b.close()
    return out


def deadline_passed(t: dict) -> bool:
    from scraper import parse_any_date
    d = parse_any_date(t.get("deadline", "") or "")
    if not d:
        return True
    for fmt, n in (("%d.%m.%Y %H:%M", 16), ("%d.%m.%Y", 10)):
        try:
            return datetime.strptime(d[:n], fmt) <= datetime.now()
        except ValueError:
            pass
    return True


def _ts():
    return time.time()
