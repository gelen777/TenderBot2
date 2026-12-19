"""Поиск тендеров на zakupki.gov.kg.

Список объявлений грузится через настоящий браузер (Playwright/Chromium),
потому что портал построен на JSF и листает страницы через AJAX.
Карточки тендеров и вложения скачиваются обычными HTTP-запросами.
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://zakupki.gov.kg"
LIST_URL = BASE + "/popp/view/order/list.xhtml"
VIEW_URL = BASE + "/popp/view/order/view.xhtml?id={id}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "ru-RU,ru;q=0.9",
}

RE_NUMBER = re.compile(r"\b\d{14,15}\b")
RE_DATE = re.compile(r"\b\d{2}\.\d{2}\.\d{4}(?:\s+\d{2}:\d{2})?\b")
RE_AMOUNT = re.compile(r"^\s*\d[\d\s ,]*(?:[.,]\d{1,2})?\s*$")
RE_METHOD = re.compile(r"^[A-Z][A-Z_]{3,}$")
TYPE_WORDS = {
    "goods": "Товары", "товары": "Товары", "товар": "Товары",
    "work": "Работы", "works": "Работы", "работы": "Работы",
    "services": "Услуги", "service": "Услуги", "услуги": "Услуги",
    "consulting": "Консультационные услуги",
}
METHODS_RU = {
    "REQUEST_FOR_QUOTATION": "Запрос котировок",
    "SIMPLIFIED": "Упрощённый метод",
    "SINGLE_SOURCE": "Прямое заключение",
    "ONE_STAGE": "Одноэтапный",
    "TWO_STAGE": "Двухэтапный",
    "UNLIMITED": "Неограниченный",
    "OPEN": "Открытый тендер",
}
# мобильные подписи колонок, которые портал вставляет прямо в ячейки
CELL_LABELS = [
    "number", "Name of company", "Type of procurement", "purchase Name",
    "procurement method", "Planned amount", "Date published",
    "Bids Submission Deadline", "openInNewTab", "Номер", "Наименование организации",
    "Вид закупки", "Наименование закупки", "Метод закупок", "Планируемая сумма",
    "Дата опубликования", "Срок подачи конкурсных заявок",
]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace(" ", " ")).strip()


def _strip_labels(text: str) -> str:
    t = _clean(text)
    for lab in sorted(CELL_LABELS, key=len, reverse=True):
        if t.lower().startswith(lab.lower()):
            t = t[len(lab):].strip(" :")
    return t


def parse_amount(text: str) -> float:
    t = (text or "").replace(" ", "").replace(" ", "")
    if re.search(r",\d{3}", t):           # 592,500  -> разделитель тысяч
        t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    try:
        return float(re.sub(r"[^\d.]", "", t) or 0)
    except ValueError:
        return 0.0


def parse_date(text: str):
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except (ValueError, AttributeError):
            pass
    return None


STATUS_RU = {
    "VERIFIED_PUBLISHED": "Приём заявок", "PUBLISHED": "Приём заявок",
    "PROTOCOL_OPENED": "Вскрытие проведено", "EVALUATION_COMPLATED": "Оценка завершена",
    "EVALUATION_COMPLETED": "Оценка завершена", "CONTRACT_SIGNED": "Договор подписан",
    "INCOMPLETE": "Не состоялся", "CANCELLED": "Отменён", "CANCELED": "Отменён",
}
COL_KEYS = [  # подпись колонки (рус/англ/кырг) -> поле
    (r"срок подачи|deadline|submission|сунуш.*мөөнөт", "deadline"),
    (r"дата опубл|date publ|жарыял", "published"),
    (r"наименование закупки|purchase name|сатып алуунун аталыш", "name"),
    (r"наименование организации|name of company|закупающ|уюмдун", "org"),
    (r"вид закуп|type of procurement|сатып алуунун түрү", "type"),
    (r"метод|method|ыкма", "method"),
    (r"сумм|amount|сумма", "amount"),
    (r"^№$|^number$|номер", "number"),
]


def _cell_label_value(td):
    lab_el = td.find("span", recursive=False)
    label = _clean(lab_el.get_text(" ")) if lab_el is not None else ""
    full = _clean(td.get_text(" "))
    value = full[len(label):].strip() if label and full.startswith(label) else _strip_labels(full)
    return label, value


def parse_list_html(html: str, view_tpl: str = VIEW_URL) -> list[dict]:
    """Достаёт строки таблицы объявлений. Ячейки на портале имеют вид
    <td><span>Подпись колонки</span>значение</td> — разбираем по подписи."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, dict] = {}
    for a in soup.select('a[href*="view.xhtml?id="]'):
        tr = a.find_parent("tr")
        if tr is None:
            tr = a
            for _ in range(5):
                tr = tr.parent
                if tr is None or RE_NUMBER.search(tr.get_text(" ")):
                    break
            if tr is None:
                continue
        m = re.search(r"id=(\d+)", a.get("href", ""))
        if not m:
            continue
        tid = m.group(1)
        if tid in found:
            continue
        rec = {"id": tid, "number": tid, "org": "", "type": "", "name": "", "method": "",
               "amount": 0.0, "published": "", "deadline": "", "status": "",
               "url": view_tpl.format(id=tid)}
        tds = tr.find_all("td") or list(tr.find_all(recursive=False))
        leftovers = []
        for td in tds:
            label, value = _cell_label_value(td)
            cls = " ".join(td.get("class") or [])
            for code, ru in STATUS_RU.items():
                if code in cls.split():
                    rec["status"] = ru
            key = None
            for pat, k in COL_KEYS:
                if label and re.search(pat, label.lower()):
                    key = k
                    break
            if key == "amount":
                rec["amount"] = parse_amount(value)
            elif key in ("deadline", "published"):
                d = RE_DATE.search(value)
                rec[key] = d.group(0) if d else value
            elif key == "type":
                rec["type"] = TYPE_WORDS.get(value.lower(), value)
            elif key == "number":
                n = RE_NUMBER.search(value)
                rec["number"] = n.group(0) if n else value
            elif key:
                rec[key] = value
            elif value:
                leftovers.append(value)
        nt = tr.select_one(".nameTender")
        if nt is not None:
            rec["name"] = _clean(nt.get_text(" "))
        # запасной путь для вёрстки без подписей
        if not rec["name"] or not rec["deadline"]:
            row_text = " ".join(_clean(td.get_text(" ")) for td in tds)
            num = RE_NUMBER.search(row_text)
            if num:
                rec["number"] = num.group(0)
            dates = RE_DATE.findall(row_text)
            if dates and not rec["published"]:
                rec["published"] = dates[0]
            if len(dates) > 1 and not rec["deadline"]:
                rec["deadline"] = dates[1]
            texts = []
            for v in leftovers:
                low = v.lower()
                if v == rec["number"] or RE_DATE.fullmatch(v) or low in ("openinnewtab", "открыть"):
                    continue
                if low in TYPE_WORDS and not rec["type"]:
                    rec["type"] = TYPE_WORDS[low]
                elif RE_METHOD.match(v) and not rec["method"]:
                    rec["method"] = v
                elif RE_AMOUNT.match(v) and not rec["amount"]:
                    rec["amount"] = parse_amount(v)
                else:
                    texts.append(v)
            if not rec["org"] and texts:
                rec["org"] = texts.pop(0)
            if not rec["name"] and texts:
                rec["name"] = texts.pop(0)
        if not RE_NUMBER.fullmatch(rec["number"] or ""):
            n = RE_NUMBER.search(" ".join(_clean(td.get_text(" ")) for td in tds))
            if n:
                rec["number"] = n.group(0)
        found[tid] = rec
    return list(found.values())


MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8,
          "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12, "january": 1, "february": 2, "march": 3,
          "april": 4, "may": 5, "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
          "november": 11, "december": 12}


def parse_any_date(text: str) -> str:
    """'26 ноября 2026 09:00' или '26.11.2026 09:00' -> '26.11.2026 09:00'."""
    m = RE_DATE.search(text or "")
    if m:
        return m.group(0)
    m = re.search(r"(\d{1,2})\s+([а-яa-z]+)\s+(\d{4})(?:\s+(\d{1,2}:\d{2}))?", (text or "").lower())
    if m:
        for k in sorted(MONTHS, key=len, reverse=True):
            if m.group(2).startswith(k):
                return f"{int(m.group(1)):02d}.{MONTHS[k]:02d}.{m.group(3)}" + (f" {m.group(4)}" if m.group(4) else "")
    return ""


# ---------------------------------------------------------------- браузер
def launch_browser(p, headless=True):
    """Сначала Edge (есть на любой Windows 10/11), потом Chrome, потом встроенный Chromium."""
    errors = []
    for channel in ("msedge", "chrome", None):
        try:
            if channel:
                return p.chromium.launch(channel=channel, headless=headless)
            return p.chromium.launch(headless=headless)
        except Exception as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise RuntimeError("Не найден браузер для поиска. Установите Microsoft Edge или Google Chrome. "
                       + " | ".join(errors))


SEARCH_BOX = re.compile(r"наименован|№ объявлен|по номеру|закупающ|аталыш|издөө|search", re.I)
SEARCH_BTN = re.compile(r"^\s*(поиск|найти|search|издөө|искать|применить)\s*$", re.I)


from urllib.parse import quote as _q, urlparse as _up

# ---------------------------------------------------------------- источники
KNOWN_SOURCES = [
    {"id": "gov", "name": "Госзакупки КР", "url": "https://zakupki.gov.kg/popp/", "kind": "popp"},
    {"id": "okmot", "name": "Муниципальные закупки", "url": "https://zakupki.okmot.kg/popp/", "kind": "popp"},
    {"id": "tenderskg", "name": "Tenders.kg", "url": "https://www.tenders.kg/", "kind": "tenderskg"},
    {"id": "egz", "name": "Портал ЭГЗ (goszakupki.okmot.kg)", "url": "https://goszakupki.okmot.kg/public/home", "kind": "egz"},
]


def detect_kind(url: str) -> str:
    u = (url or "").lower()
    host = _up(u).hostname or ""
    def on(domain):          # сам домен или его поддомен (www.), но не «goszakupki.okmot.kg» для «zakupki.okmot.kg»
        return host == domain or host.endswith("." + domain)
    if on("goszakupki.okmot.kg"):   # новый портал ЭГЗ: свой «канал данных»
        return "egz"
    if "/popp" in u or on("zakupki.gov.kg") or on("zakupki.okmot.kg"):
        return "popp"
    if on("tenders.kg"):
        return "tenderskg"
    if on("bicotender.ru"):        # российский агрегатор — берём только Кыргызстан
        return "bico"
    return "generic"


def _origin(url):
    pu = _up(url)
    return f"{pu.scheme or 'https'}://{pu.netloc}"


def popp_urls(url):
    base = _origin(url) + "/popp/"
    return base + "view/order/list.xhtml", base + "view/order/view.xhtml?id={id}"


def tag_source(rec, src):
    """Уникальный id с учётом сайта (госзакупки оставляем без префикса — совместимость)."""
    if src["id"] != "gov" and not str(rec["id"]).startswith(src["id"] + ":"):
        rec["id"] = f'{src["id"]}:{rec["id"]}'
    rec["source"] = src["id"]
    rec["source_name"] = src.get("name") or src["id"]
    rec["kind"] = src.get("kind") or detect_kind(src.get("url", ""))
    return rec


# ---------------------------------------------------------------- tenders.kg
def parse_tenderskg_html(html: str, base="https://www.tenders.kg/") -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for td in soup.select('td[data-field="Header"]'):
        tr = td.find_parent("tr")
        a = td.find("a", href=re.compile(r"Announcements_view\.php\?editid1="))
        if tr is None or a is None:
            continue
        tid = re.search(r"editid1=(\d+)", a["href"]).group(1)

        def fv(field):
            el = tr.select_one(f'span[id$="_{field}"]')
            return _clean(el.get_text(" ")) if el is not None else ""

        name = _clean(a.get_text(" "))
        name = re.sub(r"^№\s*\d+\.\s*", "", name)
        dl = fv("Deadline")
        st = fv("status")
        out.append({
            "id": tid, "number": tid, "name": name, "org": fv("Organization"),
            "type": fv("AnnouncementType") or "Объявление", "method": fv("AnnouncementType"),
            "category": fv("Category").strip(' "'), "region": fv("Location"),
            "amount": 0.0, "published": fv("PublishDate"),
            "deadline": (RE_DATE.search(dl).group(0) if RE_DATE.search(dl) else dl),
            "status": "Приём заявок" if (st.lower().startswith("приём") or st.lower().startswith("прием")) else (st or ""),
            "url": base + "Announcements_view.php?editid1=" + tid,
        })
    return out


class TendersKg:
    """tenders.kg: список открыт гостям. Вход как гость = переход на menu.php."""

    def __init__(self, base="https://www.tenders.kg/", cookies=None):
        self.base = base if base.endswith("/") else base + "/"
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        self.ready = False
        self.account = False
        for c in cookies or []:          # ваш вход на сайт (сохранён окном «Войти / открыть»)
            try:
                self.s.cookies.set(c["name"], c["value"], domain=c.get("domain", "").lstrip(".") or "www.tenders.kg",
                                   path=c.get("path", "/"))
                self.account = True
            except Exception:
                pass

    def _guest(self):
        self.s.get(self.base, timeout=30)
        self.s.get(self.base + "menu.php", timeout=30)
        self.ready = True

    def _get(self, url):
        if not self.ready and not self.account:
            self._guest()
        r = self.s.get(url, timeout=45)
        if 'name="password"' in r.text and "gridRow" not in r.text:
            self.account = False          # вход устарел — дальше как гость
            self._guest()
            r = self.s.get(url, timeout=45)
        r.raise_for_status()
        return r.text

    def search(self, term="", pages=1, pagesize=100):
        """Сначала новые (иначе сайт отдаёт поиск от старых к новым и свежие не попадают на 1-ю страницу).
        По слову ищем и в тексте объявления, и в категории сайта («Издательство, полиграфия…»)."""
        out, seen = [], set()
        queries = [""] if not term else ["&qs=" + _q(term), "&f=(Category~contains~" + _q(term) + ")"]
        html = ""
        for qpart in queries:
            for pg in range(1, pages + 1):
                url = f"{self.base}Announcements_list.php?pagesize={pagesize}&orderby=dPublishDate&goto={pg}{qpart}"
                html = self._get(url)
                rows = parse_tenderskg_html(html, self.base)
                new = [r for r in rows if r["id"] not in seen]
                seen |= {r["id"] for r in rows}
                out += new
                if len(rows) < pagesize or not new:
                    break
                # дальше пошли закрытые — глубже не листаем (вся страница без приёма заявок)
                if not any(row_open(r) for r in rows):
                    break
        if not out and 'name="password"' in html:
            raise RuntimeError("tenders.kg не пустил гостя")
        return out

    def detail(self, tender):
        html = self._get(tender["url"])
        return parse_tenderskg_detail(html, tender, self.base)

    def download(self, att, folder, referer=""):
        """Файл объявления. Сайт отдаёт его только «своим»: сначала гостевой заход (или ваш вход), иначе — на главную."""
        if not self.ready and not self.account:
            self._guest()
        try:
            return download_one(att, folder, self.s, referer=referer)
        except Exception:
            self.account = False
            self._guest()
            return download_one(att, folder, self.s, referer=referer)


def parse_tenderskg_detail(html, tender, base="https://www.tenders.kg/"):
    soup = BeautifulSoup(html, "html.parser")
    f = {}
    for el in soup.select("[data-field]"):
        k = el.get("data-field")
        v = _clean(el.get_text(" "))
        if k and v and k not in f:
            f[k] = v
    det = {"fields": {}, "lots": [], "requirements": [], "attachments": []}
    names = {"Text": "Описание", "Deadline": "Крайний срок", "PublishDate": "Опубликовано", "Location": "Город / область",
             "Category": "Категории", "adress": "Куда подавать"}
    for k, ru in names.items():
        if f.get(k):
            det["fields"][ru] = f[k]
    det["fields"]["_deadline"] = parse_any_date(f.get("Deadline", "")) or tender.get("deadline", "")
    seen = set()
    for a in soup.select('a[href*="mfhandler.php"]'):
        t = _clean(a.get_text(" "))
        if t and t not in seen:
            seen.add(t)
            det["attachments"].append({"name": t.lstrip("_"), "url": base + a["href"].lstrip("/")})
    desc = f.get("Text", "")
    if desc:
        det["requirements"] = [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[А-ЯA-Z0-9])", desc) if len(x.strip()) > 25][:15]
    det["lots"] = [{"number": "1", "name": tender.get("name", ""), "amount": tender.get("amount", 0), "place": f.get("Location", ""), "terms": ""}]
    return det


# ---------------------------------------------------------------- общий сбор
import threading as _th
STOP = _th.Event()   # «⏹ Остановить поиск»: сбор прерывается на ближайшем шаге, найденное к этому моменту сохраняется


class StopSearch(BaseException):
    """Остановка по кнопке (BaseException — чтобы её не проглотили обычные except Exception внутри сборщиков)."""


def fetch_all(sources, pages=10, keywords=None, progress=None, headless=True, kw_pages=3,
              debug_dir=None, latest=True):
    """Обходит все включённые сайты: свежие объявления + поиск по каждому слову на каждом сайте."""
    from playwright.sync_api import sync_playwright

    def say(msg):
        if STOP.is_set():
            raise StopSearch()
        if progress:
            progress(msg)

    results: dict[str, dict] = {}
    report: dict[str, dict] = {}

    def add(rec, src, tag=None):
        if STOP.is_set():
            raise StopSearch()
        rec = tag_source(rec, src)
        old = results.get(rec["id"])
        if old is None:
            results[rec["id"]] = rec
            report[src["id"]]["new"] += 1
            old = rec
        if tag:
            fb = old.setdefault("found_by", [])
            if tag not in fb:
                fb.append(tag)

    need_browser = any((s.get("kind") or detect_kind(s.get("url", ""))) in ("popp", "generic", "egz", "bico") for s in sources)
    with sync_playwright() as p:
        browser = launch_browser(p, headless) if need_browser else None
        page = None
        if browser:
            page = browser.new_page(locale="ru-RU", user_agent=HEADERS["User-Agent"])
            page.set_default_timeout(45000)

        stopped = False
        for src in sources:
            kind = src.get("kind") or detect_kind(src.get("url", ""))
            name = src.get("name") or src.get("url")
            report[src["id"]] = {"name": name, "new": 0, "error": ""}
            if stopped or STOP.is_set():
                report[src["id"]]["error"] = "поиск остановлен"
                stopped = True
                continue
            try:
                if kind == "popp":
                    _popp_collect(page, src, pages, keywords or [], kw_pages, latest, say, add, debug_dir)
                elif kind == "egz":
                    _egz_collect(page, src, keywords or [], latest, pages, kw_pages, say, add)
                elif kind == "bico":
                    _bico_collect(page, src, keywords or [], latest, kw_pages, say, add)
                elif kind == "tenderskg":
                    tk = TendersKg(src.get("url") or "https://www.tenders.kg/", src.get("cookies"))
                    if tk.account:
                        say(f"{name}: вхожу под вашим аккаунтом…")
                    try:
                        if latest:
                            say(f"{name}: свежие объявления…")
                            for r in tk.search("", pages=10):
                                add(r, src)
                        for kw in keywords or []:
                            say(f"{name}: поиск «{kw}»…")
                            for r in tk.search(kw, pages=5):
                                add(r, src, kw)
                    except Exception as e:
                        if page is None:
                            raise
                        say(f"{name}: вхожу через браузер ({e.__class__.__name__})…")
                        _tenderskg_browser(page, src, keywords or [], latest, say, add)
                else:
                    _universal_collect(page, src, keywords or [], latest, pages, say, add, report)
            except StopSearch:
                report[src["id"]]["error"] = "поиск остановлен"
                stopped = True
            except Exception as e:
                report[src["id"]]["error"] = f"{e.__class__.__name__}: {str(e).splitlines()[0][:200]}"
                say(f"{name}: ошибка — {report[src['id']]['error']}")
                if debug_dir and page is not None:
                    _snapshot(page, debug_dir, f"error_{src['id']}")
        if browser:
            browser.close()
    return list(results.values()), report


def row_open(r: dict) -> bool:
    """Объявление ещё принимает заявки: по статусу или по сроку подачи (если статуса нет)."""
    st = (r.get("status") or "").lower()
    if st:
        return bool(re.search(r"при[её]м|published|опубликован", st))
    m = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", r.get("deadline") or "")
    if not m:
        return True
    try:
        return datetime(int(m[3]), int(m[2]), int(m[1]), 23, 59) >= datetime.now()
    except ValueError:
        return True


def fetch_list(pages=10, keywords=None, progress=None, headless=True, kw_pages=4, debug_dir=None, latest=True):
    items, _ = fetch_all([KNOWN_SOURCES[0]], pages, keywords, progress, headless, kw_pages, debug_dir, latest)
    return items


def _tenderskg_browser(page, src, keywords, latest, say, add):
    base = (src.get("url") or "https://www.tenders.kg/").rstrip("/") + "/"
    page.goto(base, wait_until="domcontentloaded")
    g = page.get_by_text("Войти как гость")
    if g.count():
        g.first.click()
        page.wait_for_load_state("domcontentloaded")
    urls = ([("", base + "Announcements_list.php?pagesize=500&orderby=dPublishDate")] if latest else []) + \
           [(kw, base + "Announcements_list.php?pagesize=500&orderby=dPublishDate&qs=" + _q(kw)) for kw in keywords] + \
           [(kw, base + "Announcements_list.php?pagesize=500&orderby=dPublishDate&f=(Category~contains~" + _q(kw) + ")") for kw in keywords]
    for kw, u in urls:
        say(f"{src.get('name')}: {'поиск «' + kw + '»' if kw else 'свежие объявления'}…")
        page.goto(u, wait_until="domcontentloaded")
        for r in parse_tenderskg_html(page.content(), base):
            add(r, src, kw or None)


def _listen_json(page):
    """Запоминать JSON-ответы, которые получает страница (так узнаём «канал данных» сайта)."""
    if page is None or getattr(page, "_tb_json", None) is not None:
        return
    page._tb_json = []

    def on_resp(resp):
        try:
            if resp.request.resource_type not in ("xhr", "fetch"):
                return
            if "json" not in (resp.headers.get("content-type") or ""):
                return
            if len(page._tb_json) < 60:
                page._tb_json.append((resp.url, resp.json()))
        except Exception:
            pass
    page.on("response", on_resp)


def make_fetch(page=None, cookies=None):
    """fetch(url, browser) → (html, адрес): сначала обычным запросом, браузером — когда нужно.
    fetch.json(url) — ответ «канала данных»; fetch.captured() — что страница загружала сама."""
    sess = requests.Session()
    for c in cookies or []:
        try:
            sess.cookies.set(c["name"], c["value"], domain=c.get("domain", "").lstrip("."), path=c.get("path", "/"))
        except Exception:
            pass
    _listen_json(page)

    def fetch(url, browser=False):
        if browser and page is not None:
            page.goto(url, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            time.sleep(0.8)
            return page.content(), page.url
        r = sess.get(url, headers=HEADERS, timeout=25)
        r.raise_for_status()
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding
        return r.text, r.url

    def fetch_json(url):
        try:
            r = sess.get(url, headers={**HEADERS, "Accept": "application/json, text/plain, */*",
                                       "Referer": "{0.scheme}://{0.netloc}/".format(urlparse(url))}, timeout=45)
            r.raise_for_status()
            return r.json()
        except Exception:
            if page is None:
                raise
            return page.evaluate("async u => (await fetch(u, {credentials: 'include'})).json()", url)

    fetch.json = fetch_json
    fetch.captured = lambda: getattr(page, "_tb_json", None) or []
    return fetch


def _browser_search(page):
    """Поиск через поле на странице (для сайтов, где поиск отправляется скриптом/POST)."""
    def run(url, kw):
        page.goto(url, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        box = page.locator('input[type="search"]:visible, input[type="text"]:visible, input:not([type]):visible')
        target = None
        for i in range(min(box.count(), 20)):
            el = box.nth(i)
            d = " ".join(filter(None, [el.get_attribute("placeholder"), el.get_attribute("name"), el.get_attribute("id")])) or ""
            if re.search(r"поиск|search|найти|издөө|query|^q$|keyword|наимен", d, re.I):
                target = el
                break
            target = target or el
        if target is None:
            raise RuntimeError("на сайте не найдено поле поиска")
        n0 = len(getattr(page, "_tb_json", None) or [])
        u0 = page.url
        target.fill(kw)
        target.press("Enter")
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        time.sleep(1)
        if page.url == u0 and len(getattr(page, "_tb_json", None) or []) == n0:
            btn = page.locator('button:visible, input[type="submit"]:visible').filter(
                has_text=re.compile(r"поиск|найти|издөө|search|find", re.I))
            if btn.count():
                btn.first.click()
                try:
                    page.wait_for_load_state("networkidle", timeout=20000)
                except Exception:
                    pass
                time.sleep(1)
        return page.content(), page.url
    return run


def _egz_collect(page, src, keywords, latest, pages, kw_pages, say, add):
    """goszakupki.okmot.kg: /supplier требует входа, поэтому берём открытые данные портала напрямую."""
    import egz
    name = src.get("name") or "goszakupki.okmot.kg"
    e = egz.Egz(page)
    if latest:
        say(f"{name}: свежие объявления…")
        streak = 0
        for pg in range(100):  # открытые лежат в начале списка, но вперемешку с закрытыми — до 15-й страницы и глубже
            got = e.latest_page(pg, 100)
            for r in got:
                if row_open(r):
                    add(r, src)
            streak = 0 if any(row_open(r) for r in got) else streak + 1
            if len(got) < 100 or streak >= 3:
                break
    for kw in keywords:
        say(f"{name}: поиск «{kw}»…")
        for r in e.search(kw, pages=max(20, kw_pages)):
            add(r, src, kw)
    # поиск портала находит не всё (целые слова, только название); как на сайте — просматриваем все открытые объявления сами
    if keywords:
        say(f"{name}: просматриваю все открытые объявления (название и заказчик)…")
        qs = [(kw, _search.Query(kw)) for kw in keywords if kw.strip()]
        try:
            for r in e.latest(pages=150, rows=100):
                for kw, q in qs:
                    if _search.matches(r, q)[0] > 0:
                        add(r, src, kw)
                        break
        except Exception as ex:
            say(f"{name}: просмотр заказчиков прерван ({str(ex)[:80]})")


def _bico_collect(page, src, keywords, latest, kw_pages, say, add):
    import bicotender
    name = src.get("name") or "Бикотендер"
    b = bicotender.Bico(src.get("cookies"), page)
    if latest:
        say(f"{name}: свежие объявления Кыргызстана…")
        for r in b.latest():
            if r["status"] == "Приём заявок":
                add(r, src)
    for kw in keywords:
        say(f"{name}: поиск «{kw}» (только Кыргызстан)…")
        for r in b.search(kw, pages=max(2, kw_pages)):
            add(r, src, kw)


def _universal_collect(page, src, keywords, latest, pages, say, add, report):
    """Любой сайт: программа сама изучает его (раздел с тендерами, лента, поиск) и разбирает список."""
    import universal
    fetch = make_fetch(page, src.get("cookies"))
    prof = src.get("learn") or {}
    if prof.get("v") != universal.VERSION or not prof.get("list_urls") and not prof.get("feeds") and not prof.get("api"):
        say(f"{src.get('name')}: изучаю сайт…")
        prof = universal.learn(src.get("list_url") or src["url"], fetch, say=lambda m: say(f"{src.get('name')}: {m}"),
                               browser_search=_browser_search(page) if page is not None else None)
        report[src["id"]]["learn"] = prof
    got = universal.collect(src, prof, fetch, keywords, latest=latest, pages=max(1, min(5, pages // 4 or 1)),
                            say=say, browser_search=_browser_search(page) if page is not None else None)
    for rec, kw in got:
        add(rec, src, kw)
    if not got and prof.get("note"):
        report[src["id"]]["error"] = prof["note"]


def _popp_collect(page, src, pages, keywords, kw_pages, latest, say, add, debug_dir):
    list_url, view_tpl = popp_urls(src["url"])
    name = src.get("name") or list_url

    def collect(tag=None):
        for r in parse_list_html(page.content(), view_tpl):
            add(r, src, tag)

    def settle():
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        time.sleep(0.8)

    def wait_change(before, sec=15):
        for _ in range(sec * 2):
            time.sleep(0.5)
            try:
                if page.content() != before:
                    break
            except Exception:
                pass
        settle()

    def set_rows_50():
        try:
            for sel in page.locator("select").all():
                opts = sel.evaluate("el => [...el.options].map(o => o.text.trim())")
                if "50" in opts and "10" in opts:
                    before = page.content()
                    sel.select_option(label="50")
                    wait_change(before)
                    return
        except Exception:
            pass

    def go_next():
        loc = page.locator("a.ui-paginator-next:not(.ui-state-disabled)")
        try:
            if loc.count() and loc.first.is_visible():
                before = page.content()
                loc.first.click()
                wait_change(before)
                return page.content() != before
        except Exception:
            pass
        return False

    def browse(label, n_pages, tag=None, max_pages=150, quiet=4):
        """Листаем не меньше n_pages и дальше — пока попадаются объявления с приёмом заявок
        (на сайте лежит вся история, свежие сверху). Останавливаемся после quiet страниц подряд без открытых."""
        set_rows_50()
        streak = 0
        for i in range(max(n_pages, max_pages)):
            rows = parse_list_html(page.content(), view_tpl)
            say(f"{name} — {label}: страница {i + 1}")
            collect(tag)
            streak = 0 if any(row_open(r) for r in rows) else streak + 1
            if not rows or (i + 1 >= n_pages and streak >= quiet) or not go_next():
                break

    def site_search(term):
        page.goto(list_url, wait_until="domcontentloaded")
        settle()
        box = page.locator('[id="tv1:search-field"]')
        if not box.count():
            raise RuntimeError("поле поиска на сайте не найдено")
        box.first.fill(term)
        before = page.content()
        form = box.first.locator("xpath=ancestor::form[1]")
        btn = form.locator('button[type="submit"], input[type="submit"], a[onclick*="submit"]')
        if btn.count():
            btn.first.click()
        else:
            box.first.press("Enter")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=20000)
        except Exception:
            pass
        wait_change(before, 20)
        browse(f"поиск «{term}»", kw_pages, tag=term, max_pages=40, quiet=2)

    say(f"Открываю {name}…")
    page.goto(list_url, wait_until="domcontentloaded")
    settle()
    if latest:
        browse("свежие объявления", pages)
        if debug_dir and not parse_list_html(page.content(), view_tpl):
            _snapshot(page, debug_dir, "list_" + src["id"])
    for kw in keywords:
        try:
            site_search(kw)
        except Exception as e:
            say(f"{name}: поиск «{kw}» не сработал ({e.__class__.__name__})")
            if debug_dir:
                _snapshot(page, debug_dir, "search_" + src["id"])


def _snapshot(page, folder, name):
    try:
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{name}.html"), "w", encoding="utf-8") as f:
            f.write(page.content())
        page.screenshot(path=os.path.join(folder, f"{name}.png"), full_page=True)
    except Exception:
        pass


# ---------------------------------------------------------------- карточка
def fetch_detail(tender: dict, session: requests.Session | None = None) -> dict:
    """Скачивает карточку тендера: поля, лоты, требования, вложения."""
    url = tender.get("url", "")
    if tender.get("kind") == "egz" or "goszakupki.okmot.kg" in url:
        import egz
        return egz.Egz().detail(tender)
    if tender.get("kind") == "tenderskg" or "tenders.kg" in url:
        return TendersKg(_origin(url) + "/").detail(tender)
    if tender.get("kind") == "bico" or "bicotender.ru" in url:
        import bicotender
        return bicotender.Bico().detail(tender)
    if tender.get("kind") == "generic":
        return generic_detail(tender, session)
    s = session or requests.Session()
    r = s.get(url, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return parse_detail_html(r.text, tender)


def generic_detail(tender, session=None):
    """Карточка объявления с любого сайта: поля «подпись — значение», текст, вложения."""
    lot = {"number": "1", "name": tender.get("name", ""), "amount": tender.get("amount", 0), "place": "", "terms": ""}
    try:
        s = session or requests.Session()
        r = s.get(tender["url"], headers=HEADERS, timeout=45)
        r.raise_for_status()
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding
        html = r.text
    except Exception as e:
        return {"fields": {}, "requirements": [], "attachments": [], "lots": [lot],
                "warning": f"Карточка объявления не открылась ({e.__class__.__name__}) — откройте его по ссылке."}
    import universal
    vis_text = ""
    if universal._looks_js(html):                 # карточка рисуется скриптом — открываем браузером
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                br = launch_browser(pw, True)
                pg = br.new_page(locale="ru-RU", user_agent=HEADERS["User-Agent"])
                pg.goto(tender["url"], wait_until="domcontentloaded", timeout=45000)
                try:
                    pg.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    pass
                time.sleep(1)
                html, vis_text = pg.content(), pg.inner_text("body")
                br.close()
        except Exception:
            pass
    det = parse_detail_html(html, tender)
    for k, v in universal.text_fields(vis_text).items():
        det["fields"].setdefault(k, v)
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        t.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = _clean(main.get_text(" "))
    if text:
        det["fields"].setdefault("Описание", text[:3000])
        det["requirements"] = det.get("requirements") or [p for p in re.split(r"(?<=[.;])\s+", text)
                                                          if re.search(r"требован|документ|квалиф|гарант|срок|поставк|"
                                                                       r"requirement|document|deadline|deliver", p, re.I)][:30]
    seen = {a.get("url") for a in det.get("attachments", [])}
    for a in soup.find_all("a", href=True):
        if re.search(r"\.(pdf|docx?|xlsx?|zip|rar)(\?|$)", a["href"], re.I) or re.search(r"download|скачать|файл", a.get_text(" "), re.I):
            u = requests.compat.urljoin(tender["url"], a["href"])
            if u not in seen:
                det.setdefault("attachments", []).append({"name": _clean(a.get_text(" ")) or u.rsplit("/", 1)[-1], "url": u})
                seen.add(u)
    if not det.get("lots"):
        det["lots"] = [lot]
    return det


def parse_detail_html(html: str, tender: dict | None = None) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    page_url = (tender or {}).get("url") or (BASE + "/popp/view/order/view.xhtml")
    detail = {"fields": {}, "lots": [], "requirements": [], "attachments": []}

    # пары «подпись — значение» в таблицах и блоках
    for tr in soup.find_all("tr"):
        tds = tr.find_all(["td", "th"], recursive=False)
        if len(tds) == 2:
            k, v = _clean(tds[0].get_text(" ")), _clean(tds[1].get_text(" "))
            if k and v and len(k) < 120 and k not in detail["fields"]:
                detail["fields"][k] = v
    for lab in soup.select("span.label, label, .label, dt, span.title"):
        k = _clean(lab.get_text(" "))
        nxt = lab.find_next_sibling()
        if k and nxt is not None:
            v = _clean(nxt.get_text(" "))
            if v and len(k) < 120:
                detail["fields"].setdefault(k, v)

    # лоты: ячейки вида <td><span>№</span>L001-01</td><td><span>Наименование лота</span>...</td>
    for tr in soup.find_all("tr"):
        cells = [(_cell_label_value(td)) for td in tr.find_all("td", recursive=False)]
        labels = [c[0].lower() for c in cells]
        if any("наименование лота" in l or "lot name" in l for l in labels):
            lot = {"number": "", "name": "", "amount": 0.0, "place": "", "terms": ""}
            for lab, val in cells:
                l = lab.lower()
                if l in ("№", "number") and not lot["number"]:
                    lot["number"] = val
                elif "наименование лота" in l or "lot name" in l:
                    lot["name"] = val
                elif "сумм" in l or l == "sum":
                    lot["amount"] = parse_amount(val)
                elif "адрес" in l or "place" in l:
                    lot["place"] = val
                elif "срок" in l and val:
                    lot["delivery"] = val
                elif "услови" in l and val:
                    lot["terms"] = (lot["terms"] + " / " + val).strip(" /")
            # состав лота — в раскрывающейся строке сразу после строки лота
            nxt = tr.find_next_sibling("tr")
            prods = []
            if nxt is not None and "ui-expanded-row-content" in (nxt.get("class") or []):
                for ptab in nxt.find_all("table"):
                    heads = [_clean(th.get_text(" ")).lower() for th in ptab.find_all("th")]
                    if not any("оКгз".lower() in h or "количеств" in h for h in heads):
                        continue
                    for prow in ptab.select("tbody > tr"):
                        cells = [_clean(td.get_text(" ")) for td in prow.find_all("td", recursive=False)]
                        if len(cells) < 4:
                            continue
                        okgz, unit, qty, spec = cells[0], cells[1], cells[2], cells[3]
                        name = spec
                        m1 = re.match(r"(.{8,110}?)[.;](\s|$)", spec)
                        if m1:
                            name = m1.group(1)
                        if not name:
                            name = okgz.split(":", 1)[-1].strip()
                        prods.append({"name": name[:160], "spec": spec, "okgz": okgz, "unit": unit,
                                      "qty": parse_amount(qty)})
            lot["products"] = prods
            if prods:
                units = {p["unit"] for p in prods}
                if len(prods) == 1:
                    lot["unit"], lot["qty"] = prods[0]["unit"], prods[0]["qty"]
                else:
                    lot["unit"], lot["qty"] = "лот", 1
            detail["lots"].append(lot)
    _lots_found = bool(detail["lots"])

    # таблицы лотов и требований
    for table in soup.find_all("table"):
        thead = table.find("thead", recursive=False)
        heads = [_clean(th.get_text(" ")).lower() for th in (thead.find_all("th") if thead else [])]
        if table.find_parent("tr", class_="ui-expanded-row-content") is not None:
            continue
        htxt = " ".join(heads)
        rows = []
        body = table.find("tbody", recursive=False) or table
        for tr in body.find_all("tr", recursive=False):
            cells = [_clean(td.get_text(" ")) for td in tr.find_all("td", recursive=False)]
            if cells and any(cells):
                rows.append(cells)
        if not rows:
            continue
        if not _lots_found and ("лот" in htxt or "lot" in htxt) and ("сумм" in htxt or "sum" in htxt):
            for c in rows:
                if len(c) >= 3:
                    detail["lots"].append({
                        "number": c[0], "name": c[1],
                        "amount": parse_amount(next((x for x in c[2:] if RE_AMOUNT.match(x)), "0")),
                        "place": c[3] if len(c) > 3 else "",
                        "terms": " / ".join(c[4:]) if len(c) > 4 else "",
                    })
        elif any(w in htxt for w in ("квалификац", "требование", "requirement", "qualification")) and "лот" not in htxt:
            for c in rows:
                txt = " — ".join(x for x in c if x and not x.isdigit())
                if txt:
                    detail["requirements"].append(txt)

    _seen_att = set()
    for a in soup.select('a[href*="download"]'):
        href = a.get("href", "")
        if href.rstrip("=").endswith("key"):
            continue
        name = _clean(a.get_text(" ")) or "файл"
        if name in _seen_att:
            continue
        _seen_att.add(name)
        detail["attachments"].append({"name": name, "url": urljoin(page_url, href)})

    f = detail["fields"]
    g = next((v for k, v in f.items() if k.strip().lower() in ("гарантия", "warranty")), "")
    m = re.search(r"(?:Гарантийный период|Warranty period)\s*:?\s*([^\n<]+?)(?:Обеспечить|To ensure|$)", g)
    f["_warranty"] = (m.group(1).strip() if m else f.get("Warranty period", "") or f.get("Гарантийный период", ""))
    _dl = sorted((l.get("delivery") for l in detail["lots"] if l.get("delivery")), key=len)
    f["_delivery"] = (_dl[0] if _dl and len(_dl[0]) <= 60 else "") or f.get("Terms of delivery of goods", "")
    f["_deadline"] = parse_any_date(next((v for k, v in f.items() if re.search(r"срок подачи|deadline", k, re.I)), ""))
    f["_validity"] = next((v for k, v in f.items() if re.search(r"срок действия предложени|срок действия конкурсн|bidvalidness", k, re.I)), "")
    f["_gopp"] = next((v for k, v in f.items()
                       if re.search(r"гарантийное обеспечение (предложения|конкурсной)|ГОКЗ|ГОПП|GOKZ", k, re.I)), "")
    detail["org_info"] = {
        "address": next((v for k, v in f.items() if re.search(r"фактический адрес|actual address", k, re.I)), ""),
        "phone": next((v for k, v in f.items() if re.search(r"рабочий телефон|work phone", k, re.I)), ""),
    }
    for lab in soup.select("span.label"):
        if re.search(r"банковскому реквизиту|bank details", lab.get_text(" "), re.I):
            a = lab.parent.find("a", href=True)
            if a and not a["href"].rstrip("=").endswith("key"):
                detail["bank_letter"] = {"name": _clean(a.get_text(" ")) or "реквизиты", "url": urljoin(page_url, a["href"])}
            break
    if tender is not None and not detail["lots"]:
        detail["lots"].append({"number": "1", "name": tender.get("name", ""),
                               "amount": tender.get("amount", 0), "place": "", "terms": ""})
    return detail


def download_one(att: dict, folder: str, session: requests.Session | None = None, prefix: str = "",
                 referer: str = "") -> str:
    """Скачивает один файл документации в folder, возвращает путь. Имя — из Content-Disposition."""
    s = session or requests.Session()
    os.makedirs(folder, exist_ok=True)
    h = dict(HEADERS)
    if referer:
        h["Referer"] = referer
    r = s.get(att["url"], headers=h, timeout=120)
    if r.status_code in (401, 403):
        raise RuntimeError("сайт не отдал файл: ссылка выдана для другой сессии")
    r.raise_for_status()
    ct = (r.headers.get("Content-Type") or "").lower()
    cd = r.headers.get("Content-Disposition", "")
    if "text/html" in ct and not cd:
        raise RuntimeError("сайт вернул страницу вместо файла (ссылка устарела — откройте объявление ещё раз)")
    name = att.get("name") or ""
    m = re.search(r"filename\*=(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(r'filename="?([^";]+)', cd)
    if m:
        raw = requests.utils.unquote(m.group(1).strip())
        try:
            raw = raw.encode("latin-1").decode("utf-8")
        except Exception:
            pass
        name = raw or name
    name = re.sub(r'[\\/:*?"<>|\r\n]', "_", name).strip(" .")[:120] or "файл"
    path = os.path.join(folder, prefix + name)
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(path):
        try:
            with open(path, "rb") as f:
                if f.read() == r.content:
                    return path
        except Exception:
            pass
        path = f"{base} ({i}){ext}"
        i += 1
    with open(path, "wb") as f:
        f.write(r.content)
    return path


def download_attachments(detail: dict, folder: str, session: requests.Session | None = None) -> list[str]:
    s = session or requests.Session()
    os.makedirs(folder, exist_ok=True)
    saved = []
    for i, att in enumerate(detail.get("attachments", []), 1):
        try:
            r = s.get(att["url"], headers=HEADERS, timeout=120)
            r.raise_for_status()
            name = att["name"]
            cd = r.headers.get("Content-Disposition", "")
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
            if m:
                try:
                    name = requests.utils.unquote(m.group(1)).encode("latin-1").decode("utf-8")
                except Exception:
                    name = requests.utils.unquote(m.group(1))
            name = re.sub(r'[\\/:*?"<>|]', "_", name)[:120] or f"файл_{i}"
            path = os.path.join(folder, f"{i:02d}_{name}")
            with open(path, "wb") as f:
                f.write(r.content)
            saved.append(path)
        except Exception:
            continue
    return saved


# ---------------------------------------------------------------- фильтр
import search as _search  # noqa: E402


def match_tender(t: dict, keywords: list[str], exclude: list[str]) -> list[str]:
    """Возвращает список ключевых слов/фраз, которые подошли (любая форма слова, опечатки)."""
    if exclude:
        for x in exclude:
            if x.strip() and _search.matches(t, _search.Query(x))[0] > 0:
                return []
    hits = []
    for kw in keywords:
        if kw.strip() and _search.matches(t, _search.Query(kw))[0] > 0:
            hits.append(kw.strip())
    return hits


def filter_and_sort(tenders, keywords, exclude=(), min_amount=0, max_amount=0,
                    types=(), only_open=True, sort="relevance", query="", match_all=False):
    now = datetime.now()
    q = _search.Query(query or "")
    out = []
    for t in tenders:
        sc, words = 0.0, []
        if q:
            sc, words = _search.matches(t, q, "all")
        if exclude and any(_search.matches(t, _search.Query(x))[0] for x in exclude if x.strip()):
            continue
        hits = match_tender(t, keywords, []) if keywords else []
        if q and not sc:          # есть запрос — показываем только то, что ему соответствует
            continue
        if not q and not hits and not match_all:    # запроса нет — работаем по категориям
            continue
        if min_amount and t.get("amount", 0) < min_amount:
            continue
        if max_amount and t.get("amount", 0) > max_amount:
            continue
        if types and t.get("type") and t["type"] not in types:
            continue
        dl = parse_date(t.get("deadline", ""))
        if only_open and dl and dl < now:
            continue
        t = dict(t)
        t["matched"] = hits
        t["score"] = round(sc + 1.5 * len(hits), 2)
        t["hl"] = _search.highlight_terms(q) if q else []
        t["why"] = []
        if q:
            t["why"], extra = _search.explain(t, q)
            t["hl"] = t["hl"] + [w for w in extra if w not in t["hl"]]
        t["method_ru"] = METHODS_RU.get(t.get("method", ""), t.get("method", ""))
        t["days_left"] = round((dl - now).total_seconds() / 86400, 1) if dl else None
        out.append(t)
    key = {
        "relevance": lambda x: (-x.get("score", 0), parse_date(x.get("deadline", "")) or datetime.max),
        "deadline": lambda x: parse_date(x.get("deadline", "")) or datetime.max,
        "amount_desc": lambda x: -x.get("amount", 0),
        "amount_asc": lambda x: x.get("amount", 0),
        "published": lambda x: -((parse_date(x.get("published", "")) or datetime(2000, 1, 1)) - datetime(2000, 1, 1)).total_seconds(),
        "matches": lambda x: -x.get("score", 0),
    }.get(sort, lambda x: 0)
    out.sort(key=key)
    return out


# ---------------------------------------------------------------- полная карточка (раскрыть лоты + письмо с реквизитами)
def _save_letter(body: bytes, headers: dict, fallback_name: str, folder: str) -> str:
    os.makedirs(folder, exist_ok=True)
    name = fallback_name or "реквизиты.pdf"
    cd = headers.get("content-disposition", "") or headers.get("Content-Disposition", "")
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
    ext = os.path.splitext(m.group(1))[1] if m else ""
    if not os.path.splitext(name)[1] and ext:
        name += ext
    name = re.sub(r'[\\/:*?"<>|]', "_", name)[:120]
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(body)
    return path


def _read_letter(det, path, org):
    import bankdoc
    text, how = bankdoc.text_from_file(path)
    req = bankdoc.parse_requisites(text, org)
    det["bank"] = {**req, "file": path, "how": how, "letter": det["bank_letter"]["name"]}


def find_requisites_live(det, tender, page, ctx, save_dir, say):
    """Ищет реквизиты заказчика по всем источникам, пока не найдёт. Пишет журнал в det["bank_tried"]."""
    import orgreq
    org = tender.get("org", "")
    tried = det["bank_tried"] = []
    debug_dir = os.path.join(os.path.dirname(save_dir), "debug") if save_dir else None

    def done(req, source):
        det["bank"] = {**req, "source": source, "found": True}
        return True

    # 1. письмо «по банковскому реквизиту»
    bl = det.get("bank_letter")
    if bl and save_dir:
        say("Читаю письмо с банковскими реквизитами…")
        try:
            r = orgreq.read_file_requisites(ctx, bl, save_dir, org)
        except Exception as e:  # noqa: BLE001
            r = {"found": False, "how": f"ошибка: {str(e)[:120]}"}
        tried.append({"source": f"Письмо заказчика «{bl['name']}»", "ok": r.get("found"), "note": r.get("how", "")})
        det["bank"] = r
        if r.get("found") and done(r, "письмо заказчика к тендеру"):
            return
    elif not bl:
        tried.append({"source": "Письмо с реквизитами в тендере", "ok": False, "note": "заказчик не приложил"})
    # 2. другие приложения тендера
    for item in orgreq.tender_attachments(det)[:3]:
        if not save_dir:
            break
        say(f"Проверяю приложение «{item['name'][:50]}»…")
        try:
            r = orgreq.read_file_requisites(ctx, item, save_dir, org)
        except Exception as e:  # noqa: BLE001
            r = {"found": False, "how": str(e)[:120]}
        tried.append({"source": f"Приложение «{item['name']}»", "ok": r.get("found"), "note": r.get("how", "")})
        if r.get("found") and done(r, f"приложение тендера «{item['name']}»"):
            return
    # 3. текст объявления
    r = orgreq.from_tender_text(det)
    tried.append({"source": "Текст объявления", "ok": r.get("found"), "note": "" if r.get("found") else "счёта и БИК в тексте нет"})
    if r.get("found") and done(r, "текст объявления"):
        return
    # 4. карточка организации (ссылка с названием заказчика)
    card = None
    try:
        say("Открываю карточку организации заказчика…")
        html = orgreq.open_org_card_from_tender(page, debug_dir)
        if html:
            card = orgreq.parse_card(html, page.url)
    except Exception as e:  # noqa: BLE001
        tried.append({"source": "Карточка организации", "ok": False, "note": f"не открылась: {str(e)[:100]}"})
    # 5. реестр закупающих организаций (по названию)
    if (card is None or not card.get("found")) and org:
        try:
            m = re.match(r"(https?://[^/]+)", tender.get("url", ""))
            say("Ищу организацию в реестре закупающих организаций…")
            rows = orgreq.registry_search(page, m.group(1) if m else orgreq.SITES["gov"], org, debug_dir)
            rows.sort(key=lambda x: -orgreq.similar(x["name"], org))
            if rows and orgreq.similar(rows[0]["name"], org) >= 0.75:
                html = orgreq.open_registry_row(page, rows[0]["name"], debug_dir)
                c2 = orgreq.parse_card(html, page.url) if html else None
                if c2:
                    c2["inn"] = c2.get("inn") or rows[0]["inn"]
                    card = c2 if (card is None or c2.get("found")) else {**c2, **{k: v for k, v in card.items() if v}}
                tried.append({"source": "Реестр закупающих организаций", "ok": bool(c2), "note": f"найдено: «{rows[0]['name']}»"})
            else:
                tried.append({"source": "Реестр закупающих организаций", "ok": False, "note": "организация не найдена"})
        except Exception as e:  # noqa: BLE001
            tried.append({"source": "Реестр закупающих организаций", "ok": False, "note": f"ошибка: {str(e)[:100]}"})
    if card is not None:
        det["org_card"] = {k: card.get(k, "") for k in ("name", "inn", "okpo", "address", "phone", "email", "head")}
        tried.append({"source": "Карточка организации", "ok": card.get("found"),
                      "note": "есть счёт/БИК" if card.get("found") else "счёта и БИК нет" + (f"; ИНН {card['inn']}" if card.get("inn") else "")})
        if card.get("found") and done({k: card.get(k, "") for k in ("bik", "account", "bank", "inn")}, "карточка организации на портале"):
            return
        for L in card.get("letters", [])[:2]:
            try:
                r = orgreq.read_file_requisites(ctx, L, save_dir, org) if save_dir else {"found": False}
            except Exception as e:  # noqa: BLE001
                r = {"found": False, "how": str(e)[:120]}
            tried.append({"source": f"Файл на карточке «{L['name']}»", "ok": r.get("found"), "note": r.get("how", "")})
            if r.get("found") and done(r, "файл на карточке организации"):
                return


def _egz_detail_full(tender, say, save_dir):
    """Карточка портала ЭГЗ + реквизиты заказчика: письмо с карточки организации, иначе счёт из карточки."""
    import egz, bankdoc
    e = egz.Egz()
    say("Читаю объявление на goszakupki.okmot.kg…")
    det = e.detail(tender)
    tried = det["bank_tried"] = []
    L = det.get("bank_letter")
    if L and save_dir:
        try:
            r = e.s.get(L["url"], timeout=60)
            if r.ok and "text/html" not in r.headers.get("content-type", "").lower():
                path = _save_letter(r.content, r.headers, L["name"], save_dir)
                text, how = bankdoc.text_from_file(path)
                req = bankdoc.parse_requisites(text, tender.get("org", ""))
                tried.append({"source": f"Письмо «{L['name']}»", "ok": req["found"], "note": how})
                if req["found"]:
                    det["bank"] = {**req, "file": path, "how": how, "letter": L["name"], "source": f"письмо «{L['name']}»"}
                    return det
            else:
                tried.append({"source": f"Письмо «{L['name']}»", "ok": False, "note": "не скачалось"})
        except Exception as ex:  # noqa: BLE001
            tried.append({"source": f"Письмо «{L['name']}»", "ok": False, "note": str(ex)[:120]})
    c = det.get("org_card") or {}
    if c.get("account") and len(re.sub(r"\D", "", c["account"])) == 16:
        det["bank"] = {"bik": c.get("bik", ""), "account": c["account"], "bank": c.get("bank", ""), "inn": c.get("inn", ""),
                       "recipient": tender.get("org", ""), "found": True,
                       "source": "карточка организации на портале (сверьте с письмом о реквизитах — счёт для ГОКЗ может быть другим)"}
        tried.append({"source": "Карточка организации", "ok": True, "note": "счёт из карточки"})
    return det


def fetch_detail_full(tender: dict, progress=None, headless=True, save_dir=None) -> dict:
    url = tender.get("url", "")
    if tender.get("kind") == "egz" or "goszakupki.okmot.kg" in url:
        return _egz_detail_full(tender, progress or (lambda m: None), save_dir)
    if tender.get("kind") in ("tenderskg", "generic", "bico") or "tenders.kg" in url or "bicotender.ru" in url:
        return fetch_detail(tender)

    def say(m):
        if progress:
            progress(m)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = launch_browser(p, headless)
            ctx = b.new_context(locale="ru-RU", user_agent=HEADERS["User-Agent"])
            page = ctx.new_page()
            page.set_default_timeout(45000)
            say("Открываю объявление…")
            page.goto(url, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            tg = page.locator('tr:has(span:text-is("Наименование лота")) .ui-row-toggler')
            n = tg.count()
            for i in range(n):
                say(f"Раскрываю лот {i + 1} из {n}…")
                el = tg.nth(i)
                try:
                    if el.get_attribute("aria-expanded", timeout=5000) != "true":
                        try:
                            el.click(timeout=3000)
                        except Exception:
                            el.evaluate("e => e.click()")
                        for _ in range(40):
                            if page.locator("tr.ui-expanded-row-content").count() >= i + 1:
                                break
                            time.sleep(0.25)
                except Exception:
                    continue
            det = parse_detail_html(page.content(), tender)
            find_requisites_live(det, tender, page, ctx, save_dir, say)
            b.close()
            return det
    except Exception as e:
        say(f"Браузер недоступен ({e.__class__.__name__}), читаю страницу напрямую…")
    det = fetch_detail(tender)
    import orgreq
    tried = det["bank_tried"] = [{"source": "Браузер", "ok": False, "note": "не запустился — карточка организации и реестр недоступны"}]
    sess = requests.Session()
    sess.headers.update(HEADERS)
    try:  # сначала открыть объявление: ссылки на файлы работают только в «сеансе» сайта
        sess.get(url, timeout=40)
    except Exception:
        pass
    items = ([det["bank_letter"]] if det.get("bank_letter") else []) + orgreq.tender_attachments(det)[:3]
    for item in items:
        if not save_dir:
            break
        try:
            r = sess.get(item["url"], timeout=60)
            if not r.ok or "text/html" in r.headers.get("content-type", "").lower():
                tried.append({"source": f"Файл «{item['name']}»", "ok": False, "note": "не скачался (сайт вернул страницу вместо файла)"})
                continue
            path = _save_letter(r.content, r.headers, item["name"], save_dir)
            import bankdoc
            text, how = bankdoc.text_from_file(path)
            req = bankdoc.parse_requisites(text, tender.get("org", ""))
            tried.append({"source": f"Файл «{item['name']}»", "ok": req["found"], "note": how})
            if req["found"]:
                det["bank"] = {**req, "file": path, "how": how, "letter": item["name"], "source": f"файл «{item['name']}»"}
                return det
        except Exception as e:  # noqa: BLE001
            tried.append({"source": f"Файл «{item['name']}»", "ok": False, "note": str(e)[:120]})
    r = orgreq.from_tender_text(det)
    if r.get("found"):
        det["bank"] = {**r, "source": "текст объявления"}
    return det
