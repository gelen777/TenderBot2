"""Бикотендер (bicotender.ru) — российский агрегатор тендеров. Берём ТОЛЬКО закупки Кыргызстана.

Открыто без входа (проверено 30.11.2026 в браузере пользователя):
  поиск:   /tender/search/?keywords=<слово>&region_id[]=11&status_id[]=3&submit=1&page=<N>   (11 — «Киргизия», 3 — «Активный»)
  свежие:  /catalog/by-region/kirgiziya/ и разделы областей /catalog/by-region/kirgiziya_<область>/
  карточка: /…-tender<номер>.html — описание, сумма, сроки, позиции; заказчик и источник видны только после входа.
По 20 строк на страницу. Если вы вошли на сайт через «Войти / открыть», поиск идёт под вашим входом (куки).
"""
import re
from datetime import datetime
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.bicotender.ru"
KG_REGION = "11"
REGIONS = ["", "_bishkek", "_osh", "_chuyskaya-oblast", "_oshskaya-oblast", "_dzhalalabadskaya-oblast",
           "_issykkulskaya-oblast", "_narynskaya-oblast", "_talasskaya-oblast", "_batkenskaya-oblast"]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "ru-RU,ru;q=0.9"}


def _num(s):
    s = re.sub(r"[^\d,.]", "", (s or "").replace("\xa0", " ").split("KGS")[0].replace(" ", ""))
    try:
        return float(s.replace(",", ".")) if s else 0.0
    except ValueError:
        return 0.0


def _sl(t):
    return re.sub(r"(\s*/\s*)+", " / ", t or "").strip(" /")


def parse_list(html: str, base: str = BASE) -> list:
    """Таблица результатов → записи TenderBot (только строки с регионом «Киргизия»)."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tr in soup.find_all("tr"):
        a = tr.select_one("a.mark-link") or tr.find("a", href=re.compile(r"tender\d+\.html"))
        if not a:
            continue
        txt = tr.get_text(" ", strip=True)
        m = re.search(r"tender(\d{6,})\.html", a.get("href", "")) or re.search(r"#(\d{6,})", txt)
        if not m:
            continue
        cell = lambda t: tr.find("td", attrs={"data-title": re.compile(t)})
        region = cell("Регион")
        region_t = region.get_text(" / ", strip=True) if region else ""
        if region and not re.search(r"Кирги|Кыргыз", region_t):
            continue                      # только Кыргызстан
        per = cell("Период")
        dates = re.findall(r"\d\d\.\d\d\.\d{4}", per.get_text(" ", strip=True) if per else txt)
        price = cell("цена|Цена")
        ptxt = price.get_text(" ", strip=True) if price else ""
        typ = cell("Тип")
        typ_t = re.sub(r"#\d+", "", typ.get_text(" ", strip=True)).strip() if typ else ""
        ind = cell("Отрасл")
        name = a.get_text(" ", strip=True) or re.sub(r"^Тендер на\s+", "", (a.get("title") or "").strip(), flags=re.I)
        dl = dates[-1] if dates else ""
        status = "Приём заявок"
        try:
            if dl and datetime.strptime(dl, "%d.%m.%Y").date() < datetime.now().date() or "срок истек" in (per.get_text() if per else ""):
                status = "Срок истёк"
        except ValueError:
            pass
        out.append({
            "id": m.group(1), "number": m.group(1), "name": name, "org": "",
            "type": "", "method": typ_t, "method_ru": typ_t,
            "category": _sl(ind.get_text(" / ", strip=True)) if ind else "",
            "region": _sl(re.sub(r"^Закупки\s*/?\s*", "", region_t)),
            "amount": _num(ptxt) if "KGS" in ptxt or re.search(r"\d", ptxt) else 0.0,
            "currency": "KGS" if "KGS" in ptxt else ("RUB" if ptxt else ""),
            "published": dates[0] if len(dates) > 1 else "", "deadline": dl, "status": status,
            "url": urljoin(base + "/", a.get("href", "")), "via": "Бикотендер",
        })
    return out


def total(html: str) -> int:
    m = re.search(r"Найдено тендеров:\s*([\d\s\xa0]+)", html)
    return int(re.sub(r"\D", "", m.group(1))) if m else 0


class Bico:
    def __init__(self, cookies=None, page=None, base=BASE):
        self.base = base.rstrip("/")
        self.page = page
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        for c in cookies or []:
            try:
                self.s.cookies.set(c["name"], c["value"], domain=c.get("domain") or "bicotender.ru", path=c.get("path") or "/")
            except Exception:
                pass

    def html(self, path: str) -> str:
        url = path if path.startswith("http") else self.base + path
        try:
            r = self.s.get(url, timeout=45)
            r.raise_for_status()
            if "tender" not in r.text[:200000]:
                raise RuntimeError("пустая страница")
            return r.text
        except Exception:
            if self.page is None:
                raise
            if not (self.page.url or "").startswith(self.base):
                self.page.goto(self.base + "/", wait_until="domcontentloaded")
            return self.page.evaluate("async u => { const r = await fetch(u); if (!r.ok) throw new Error('HTTP ' + r.status); return r.text() }", url)

    def search(self, kw: str = "", pages: int = 3, active=True):
        out, seen = [], set()
        for p in range(1, max(1, pages) + 1):
            q = f"/tender/search/?keywords={quote(kw)}&region_id[]={KG_REGION}" + ("&status_id[]=3" if active else "") + f"&submit=1&page={p}"
            h = self.html(q)
            rows = parse_list(h, self.base)
            new = [r for r in rows if r["id"] not in seen]
            for r in new:
                seen.add(r["id"])
            out += new
            if len(rows) < 20 or not new or len(out) >= total(h):
                break
        return out

    def latest(self):
        """Свежие объявления: раздел «Киргизия» и разделы областей (по 20 последних)."""
        out, seen = [], set()
        for reg in REGIONS:
            try:
                for r in parse_list(self.html(f"/catalog/by-region/kirgiziya{reg}/"), self.base):
                    if r["id"] not in seen:
                        seen.add(r["id"])
                        out.append(r)
            except Exception:
                continue
        return out

    def detail(self, tender: dict) -> dict:
        h = self.html(tender["url"])
        soup = BeautifulSoup(h, "html.parser")
        fields, lots = {}, []
        for tr in soup.find_all("tr"):
            tds = tr.find_all(["td", "th"])
            if len(tds) == 2:
                k = tds[0].get_text(" ", strip=True).rstrip(":")
                v = tds[1].get_text(" ", strip=True)
                if k and len(k) < 40 and v and "▒" not in v and k != "Теги":
                    fields[k] = v.replace("Получить финансовую помощь", "").replace("Тендерная аналитика", "").strip()
        for tbl in soup.find_all("table"):
            head = [th.get_text(" ", strip=True) for th in tbl.find_all("th")]
            if any("Количество" in x for x in head) and any("Название" in x for x in head):
                for tr in tbl.find_all("tr")[1:]:
                    c = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                    if len(c) >= 5 and c[1]:
                        lots.append({"number": c[0], "name": c[1], "amount": _num(c[2]), "qty": _num(c[4]) or 1,
                                     "unit": c[5] if len(c) > 5 else ""})
        files = [{"name": a.get_text(" ", strip=True), "url": urljoin(self.base, a["href"])}
                 for a in soup.select("a[href*='/file'], a[href*='download']") if a.get_text(strip=True)]
        if not lots:
            lots = [{"number": "1", "name": tender.get("name", ""), "amount": tender.get("amount", 0)}]
        fields["_note"] = "Бикотендер показывает заказчика и ссылку на площадку только после входа — откройте объявление на сайте."
        return {"fields": fields, "lots": lots, "requirements": [], "attachments": files[:30]}
