"""Универсальный сбор тендеров с любого сайта.

Программа сама «изучает» новый сайт:
  1) ищет RSS/Atom-ленту объявлений;
  2) ищет страницу со списком объявлений — по ссылкам «Тендеры», «Закупки», «Конкурсы»,
     «Объявления», «Tenders», «Procurement», «Bids», «RFQ»… и проверяет, есть ли там список;
  3) находит форму поиска (если GET — запоминает адрес поиска со словом);
  4) понимает, как устроен список — таблица или карточки — и достаёт из каждой строки:
     название, ссылку, номер, заказчика, сумму, дату публикации и срок подачи.
Если сайт рисует страницу скриптами — тот же разбор делается через браузер.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

TENDER_WORDS = re.compile(
    r"тендер|закуп|конкурс|объявлен|торг|аукцион|котировк|запрос\s+(цен|предлож)|госзакуп|сатып\s*алу|тендер|"
    r"tender|procure|bid|rfq|rfp|rfi|auction|solicitation|opportunit|notice|contract\s+notice|invitation|eoi|"
    r"ausschreibung|appel\s+d|licitac|zakup|przetarg|ihale|xarid|харид", re.I)
LIST_WORDS = re.compile(r"все\s+(тендеры|закупки|объявления)|список|реестр|актуальн|текущ|открыт|активн|"
                        r"all\s+(tenders|bids|notices)|current|open|active|browse|list|search", re.I)
NEXT_WORDS = re.compile(r"^(›|»|>|→|>>|след(ующая)?\.?|далее|вперёд|next|следующая\s+страница|наступна)$", re.I)
SKIP_HREF = re.compile(r"^(javascript:|mailto:|tel:|#)|\.(jpg|jpeg|png|gif|svg|css|js|ico|zip|rar)(\?|$)", re.I)
NAV_TEXT = re.compile(r"^(главная|о нас|контакты|новости|вход|войти|регистрация|выход|home|about|contacts?|login|"
                      r"sign\s*in|register|faq|помощь|help|ещё|more|подробнее|читать далее|read more)$", re.I)

COL = {
    "name": re.compile(r"наимен|название|предмет|описан|title|name|subject|description|тема|лот", re.I),
    "org": re.compile(r"заказчик|организатор|организац|покупател|закупающ|customer|buyer|purchaser|agency|entity|"
                      r"authority|organi[sz]ation|ministry", re.I),
    "amount": re.compile(r"сумм|стоимост|бюджет|цена|budget|amount|value|price|estimated|сом", re.I),
    "deadline": re.compile(r"срок|окончан|подач|дедлайн|до\s|deadline|closing|due|submission|end\s*date|вскрыт", re.I),
    "published": re.compile(r"публик|размещ|начал|дата\s+объяв|publish|posted|issue|start\s*date|date", re.I),
    "number": re.compile(r"номер|№|^id$|reference|ref\.?|notice\s*no|code|код", re.I),
    "type": re.compile(r"вид|тип|категор|type|category", re.I),
}

MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8, "сентябр": 9,
    "октябр": 10, "ноябр": 11, "декабр": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
    "nov": 11, "dec": 12,
}
_MRX = r"(январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|" \
       r"jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)"
DATE_RXS = [
    (re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})(?:[ ,T]+(\d{1,2}):(\d{2}))?"), "dmy"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?"), "ymd"),
    (re.compile(r"\b(\d{1,2})\s+" + _MRX + r"\.?\s+(\d{4})(?:\s*(?:г\.?|года)?\s*,?\s*(?:в\s+)?(\d{1,2}):(\d{2}))?", re.I), "dMy"),
    (re.compile(_MRX + r"\.?\s+(\d{1,2}),?\s+(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", re.I), "Mdy"),
]
CUR = r"(?:сом(?:ов|а)?|kgs|kgz|с\.|тенге|₸|kzt|сум|uzs|руб(?:лей|\.)?|₽|rub|usd|us\$|\$|долл\w*|eur|€|евро|сомони|tjs|gbp|£)"
AMOUNT_RXS = [
    re.compile(r"(\d{1,3}(?:[   .,]\d{3})+(?:[.,]\d{1,2})?|\d{3,}(?:[.,]\d{1,2})?)\s*" + CUR, re.I),
    re.compile(CUR + r"\s*(\d{1,3}(?:[   .,]\d{3})+(?:[.,]\d{1,2})?|\d{3,}(?:[.,]\d{1,2})?)", re.I),
    re.compile(r"(?:сумм\w*|стоимост\w*|бюджет\w*|budget|amount|value|цена)\s*[:\-–]?\s*(\d[\d   .,]{2,})", re.I),
]
NUM_RX = re.compile(r"(?:№|\bNo\.?\s|\bN\s|#|\bID[:\s]|\bRef\.?[:\s]*)\s*([A-Za-zА-Яа-я0-9\-/.]*\d[\w\-/.]{1,30})")


def clean(t):
    return re.sub(r"\s+", " ", (t or "").replace(" ", " ")).strip()


def stable_id(url):
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:14]


# ------------------------------------------------------------------ даты и суммы
def find_dates(text):
    """Все даты в тексте → [(позиция, datetime)]."""
    out = []
    for rx, kind in DATE_RXS:
        for m in rx.finditer(text or ""):
            try:
                g = m.groups()
                if kind == "dmy":
                    d, mo, y = int(g[0]), int(g[1]), int(g[2])
                    hh, mm = (int(g[3]), int(g[4])) if g[3] else (0, 0)
                elif kind == "ymd":
                    y, mo, d = int(g[0]), int(g[1]), int(g[2])
                    hh, mm = (int(g[3]), int(g[4])) if g[3] else (0, 0)
                elif kind == "dMy":
                    d, mo, y = int(g[0]), _month(g[1]), int(g[2])
                    hh, mm = (int(g[3]), int(g[4])) if g[3] else (0, 0)
                else:
                    mo, d, y = _month(g[0]), int(g[1]), int(g[2])
                    hh, mm = (int(g[3]), int(g[4])) if g[3] else (0, 0)
                if not (2000 <= y <= 2100 and mo):
                    continue
                out.append((m.start(), datetime(y, mo, d, hh, mm)))
            except (ValueError, TypeError):
                continue
    out.sort()
    return out


def _month(word):
    w = (word or "").lower()
    for k, v in MONTHS.items():
        if w.startswith(k):
            return v
    return 0


def fmt_date(dt):
    if not dt:
        return ""
    return dt.strftime("%d.%m.%Y %H:%M") if (dt.hour or dt.minute) else dt.strftime("%d.%m.%Y")


def find_amount(text):
    for rx in AMOUNT_RXS:
        m = rx.search(text or "")
        if m:
            raw = m.group(1)
            t = raw.replace(" ", "").replace(" ", "").replace(" ", "")
            if re.search(r"[.,]\d{3}([.,]|$)", t):        # 1.250.000 или 1,250,000.50
                last = max(t.rfind("."), t.rfind(","))
                tail = t[last + 1:]
                t = re.sub(r"[.,]", "", t[:last]) + ("." + tail if len(tail) <= 2 else tail)
            else:
                t = t.replace(",", ".")
            try:
                v = float(t)
                if v >= 100:
                    return v
            except ValueError:
                continue
    return 0.0


def _deadline_published(text):
    """Срок подачи и дату публикации по подписям рядом с датами; иначе — поздняя/ранняя дата."""
    ds = find_dates(text)
    if not ds:
        return "", ""
    dl = pub = None
    low = (text or "").lower()
    for pos, dt in ds:
        before = low[max(0, pos - 60):pos]
        if re.search(r"срок|окончан|подач|до\s*$|до\s+\d|дедлайн|deadline|closing|due|until|submission|вскрыт|по\s*$", before):
            dl = dl or dt
        elif re.search(r"опублик|размещ|дата\s+объяв|publish|posted|issued|от\s*$|created", before):
            pub = pub or dt
    if not dl and len(ds) > 1:
        dl = max(d for _, d in ds)
    if not pub:
        pub = min(d for _, d in ds) if (len(ds) > 1 or not dl) else None
    if dl and pub and dl == pub and len(ds) == 1:
        pub = None
    return fmt_date(dl), fmt_date(pub)


# ------------------------------------------------------------------ разбор страницы
def _prune(soup):
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "iframe", "select"]):
        t.decompose()
    for t in soup.select("[role=navigation], .menu, .navbar, .breadcrumb, .breadcrumbs, .pagination, .footer, .header, #footer, #header"):
        t.decompose()


def _good_link(a, base):
    href = (a.get("href") or "").strip()
    if not href or SKIP_HREF.search(href):
        return None
    text = clean(a.get_text(" "))
    if NAV_TEXT.match(text or "x"):
        return None
    return urljoin(base, href)


def _rec(name, url, box_text, org="", amount=0.0, deadline="", published="", number="", typ=""):
    if not deadline and not published:
        deadline, published = _deadline_published(box_text)
    if not amount:
        amount = find_amount(box_text)
    if not number:
        m = NUM_RX.search(box_text)
        number = m.group(1) if m else ""
    low = (name + " " + box_text).lower()
    if not typ:
        typ = "Работы" if re.search(r"\bработ|строител|ремонт|works?\b|construction", low) else \
              "Услуги" if re.search(r"\bуслуг|services?\b|консалт|обслуживан", low) else ""
    return {"id": stable_id(url), "number": number[:40], "name": clean(name)[:400], "org": clean(org)[:200],
            "type": typ, "method": "", "amount": float(amount or 0), "published": published, "deadline": deadline,
            "status": "", "url": url}


def _tables(soup, base):
    items = []
    for tb in soup.find_all("table"):
        rows = tb.find_all("tr")
        if len(rows) < 2:
            continue
        header = rows[0].find_all(["th", "td"])
        cols = {}
        for i, h in enumerate(header):
            ht = clean(h.get_text(" "))
            if len(ht) > 60:
                continue
            for k, rx in COL.items():
                if k not in cols and rx.search(ht):
                    cols[k] = i
                    break
        body = rows[1:] if cols else rows
        for tr in body:
            tds = tr.find_all(["td", "th"], recursive=False) or tr.find_all(["td", "th"])
            links = [(a, _good_link(a, base)) for a in tr.find_all("a", href=True)]
            links = [(a, u) for a, u in links if u]
            if len(tds) < 2 or not links:
                continue
            cell = lambda k: clean(tds[cols[k]].get_text(" ")) if k in cols and cols[k] < len(tds) else ""
            # название: столбец «наименование» или самая длинная ссылка в строке
            name = cell("name")
            a, url = max(links, key=lambda x: len(clean(x[0].get_text(" "))))
            if "name" in cols and cols["name"] < len(tds):
                la = tds[cols["name"]].find("a", href=True)
                if la is not None and _good_link(la, base):
                    a, url = la, _good_link(la, base)
            if len(name) < 8:
                name = clean(a.get_text(" "))
            if len(name) < 8:
                name = max((clean(td.get_text(" ")) for td in tds), key=len)
            row_text = clean(tr.get_text(" | "))
            dl = cell("deadline")
            pb = cell("published")
            dl_d = find_dates(dl)
            pb_d = find_dates(pb)
            items.append(_rec(name, url, row_text, org=cell("org"),
                              amount=find_amount(cell("amount") + " сом") if cell("amount") else 0,
                              deadline=fmt_date(dl_d[-1][1]) if dl_d else "",
                              published=fmt_date(pb_d[0][1]) if pb_d else "",
                              number=cell("number"), typ=cell("type")))
    return items


def _sig(el):
    return (el.name, " ".join(sorted(el.get("class") or [])))


def _cards(soup, base):
    """Повторяющиеся блоки (карточки, пункты списка) с ссылкой и текстом."""
    items = []
    seen_parents = set()
    for parent in soup.find_all(True):
        kids = [k for k in parent.find_all(recursive=False) if k.name in ("div", "li", "article", "section", "a", "dl")]
        if len(kids) < 3 or id(parent) in seen_parents:
            continue
        groups = {}
        for k in kids:
            groups.setdefault(_sig(k), []).append(k)
        for sig, els in groups.items():
            if len(els) < 3:
                continue
            good = []
            for el in els:
                links = [(a, _good_link(a, base)) for a in ([el] if el.name == "a" else el.find_all("a", href=True))]
                links = [(a, u) for a, u in links if u and len(clean(a.get_text(" "))) >= 6]
                txt = clean(el.get_text(" | "))
                if not links or len(txt) < 25 or len(txt) > 3000:
                    continue
                h = el.find(["h1", "h2", "h3", "h4", "h5", "strong", "b"])
                title = clean(h.get_text(" ")) if h is not None and len(clean(h.get_text(" "))) >= 10 else ""
                a, url = max(links, key=lambda x: len(clean(x[0].get_text(" "))))
                if h is not None and h.find("a", href=True) is not None and _good_link(h.find("a", href=True), base):
                    url = _good_link(h.find("a", href=True), base)
                title = title or clean(a.get_text(" "))
                if len(title) < 10:
                    continue
                org = ""
                m = re.search(r"(?:заказчик|организатор|покупатель|организация|customer|buyer|organi[sz]ation|agency)\s*[:\-–]\s*([^|]{3,120})", txt, re.I)
                if m:
                    org = m.group(1)
                good.append(_rec(title, url, txt, org=org))
            if len(good) >= max(3, len(els) // 2):
                items += good
                seen_parents.add(id(parent))
    return items


def _score(it):
    s = 0
    if it["deadline"] or it["published"]:
        s += 2
    if it["amount"]:
        s += 2
    if TENDER_WORDS.search(it["name"]) or it["number"]:
        s += 1
    if 15 <= len(it["name"]) <= 400:
        s += 1
    return s


def extract_items(html, base):
    """Объявления со страницы списка (таблица / карточки)."""
    soup = BeautifulSoup(html or "", "html.parser")
    _prune(soup)
    found = {}
    for it in _tables(soup, base) + _cards(soup, base):
        if urlparse(it["url"]).path in ("", "/") and not urlparse(it["url"]).query:
            continue
        old = found.get(it["id"])
        if old is None or _score(it) > _score(old):
            found[it["id"]] = it
    items = [it for it in found.values() if _score(it) >= 3]
    return items


def parse_feed(xml, base):
    soup = BeautifulSoup(xml or "", "xml") if "<rss" in (xml or "")[:500] or "<feed" in (xml or "")[:500] else None
    if soup is None:
        return []
    out = []
    for it in soup.find_all(["item", "entry"]):
        title = clean((it.find("title") or {}).get_text(" ") if it.find("title") else "")
        link_el = it.find("link")
        link = (link_el.get("href") or link_el.get_text(" ")).strip() if link_el is not None else ""
        if not title or not link:
            continue
        desc = clean(BeautifulSoup((it.find("description") or it.find("summary") or it.find("content") or
                                    BeautifulSoup("", "html.parser")).get_text(" "), "html.parser").get_text(" "))
        pubs = ""
        for tag in ("pubDate", "published", "updated", "dc:date"):
            el = it.find(tag)
            if el is not None:
                try:
                    from email.utils import parsedate_to_datetime
                    pubs = fmt_date(parsedate_to_datetime(el.get_text().strip()).replace(tzinfo=None))
                except Exception:
                    d = find_dates(el.get_text())
                    pubs = fmt_date(d[0][1]) if d else ""
                break
        r = _rec(title, urljoin(base, link), title + " | " + desc, published=pubs)
        if pubs and not r["deadline"]:
            dl, _ = _deadline_published(desc)
            r["deadline"] = dl
        out.append(r)
    return out


# ------------------------------------------------------------------ изучение сайта
def _same_site(a, b):
    ha, hb = (urlparse(a).hostname or "").replace("www.", ""), (urlparse(b).hostname or "").replace("www.", "")
    return bool(ha) and (ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha))


def _feeds(soup, base):
    out = []
    for l in soup.find_all("link", type=re.compile(r"rss|atom", re.I)):
        if l.get("href"):
            out.append(urljoin(base, l["href"]))
    for a in soup.find_all("a", href=True):
        if re.search(r"(rss|atom|feed)(\.xml)?(/|$|\?)", a["href"], re.I):
            out.append(urljoin(base, a["href"]))
    return list(dict.fromkeys(out))[:4]


def _candidates(soup, base):
    """Ссылки, похожие на раздел с тендерами."""
    cands = []
    for a in soup.find_all("a", href=True):
        u = _good_link(a, base)
        if not u or not _same_site(u, base):
            continue
        t = clean(a.get_text(" "))
        s = 0
        if TENDER_WORDS.search(t):
            s += 3
        if TENDER_WORDS.search(urlparse(u).path + "?" + urlparse(u).query):
            s += 2
        if LIST_WORDS.search(t):
            s += 1
        if len(t) > 60:
            s -= 2                                     # длинная ссылка — это само объявление, а не раздел
        if s >= 2:
            cands.append((s, u))
    cands.sort(key=lambda x: -x[0])
    return list(dict.fromkeys(u for _, u in cands))[:8]


def _search_form(soup, base):
    """GET-форма поиска → шаблон адреса с {q}; POST → отметка, что искать через браузер."""
    best = None
    for f in soup.find_all("form"):
        inputs = [i for i in f.find_all("input") if (i.get("type") or "text").lower() in ("text", "search", "")]
        if not inputs:
            continue
        txt = " ".join(filter(None, [f.get("action"), f.get("id"), " ".join(f.get("class") or [])] +
                       [" ".join(filter(None, [i.get("name"), i.get("placeholder"), i.get("id")])) for i in inputs]))
        score = 2 if re.search(r"search|поиск|найти|query|keyword|издөө|^q$|\bq\b|kw", txt, re.I) else 0
        if TENDER_WORDS.search(txt):
            score += 1
        if f.find("input", {"type": "password"}) is not None:
            continue
        if best is None or score > best[0]:
            best = (score, f, inputs)
    if not best:
        return None
    _, f, inputs = best
    q = next((i for i in inputs if re.search(r"search|поиск|query|keyword|^q$|text|name|kw|наимен", " ".join(
        filter(None, [i.get("name"), i.get("placeholder"), i.get("id")])), re.I)), inputs[0])
    if (f.get("method") or "get").lower() != "get" or not q.get("name"):
        return {"type": "browser"}
    action = urljoin(base, f.get("action") or base)
    params = [(i.get("name"), i.get("value") or "") for i in f.find_all("input")
              if i.get("name") and (i.get("type") or "").lower() in ("hidden",)]
    params.append((q.get("name"), "__Q__"))
    pu = urlparse(action)
    query = parse_qsl(pu.query) + params
    return {"type": "get", "url": urlunparse(pu._replace(query=urlencode(query))).replace("__Q__", "{q}")}


def next_page(html, url):
    soup = BeautifulSoup(html or "", "html.parser")
    l = soup.find(["a", "link"], rel=lambda v: v and "next" in (v if isinstance(v, list) else [v]))
    if l is not None and l.get("href"):
        return urljoin(url, l["href"])
    for a in soup.find_all("a", href=True):
        t = clean(a.get_text(" "))
        if NEXT_WORDS.match(t) or (a.get("aria-label") and re.search(r"next|след", a["aria-label"], re.I)):
            u = urljoin(url, a["href"])
            if u != url and not SKIP_HREF.search(a["href"]):
                return u
    return ""


def _looks_js(html):
    soup = BeautifulSoup(html or "", "html.parser")
    body = soup.body
    text = clean(body.get_text(" ")) if body else ""
    return len(text) < 400 or len(soup.find_all("a")) < 8 or bool(soup.select("#root:empty, #app:empty, app-root"))


def learn(url, fetch, say=lambda m: None):
    """Изучить сайт. fetch(url, browser=False) → (html, final_url).
    Возвращает профиль: где список, есть ли лента и поиск, сколько объявлений нашлось и примеры."""
    prof = {"url": url, "list_urls": [], "feeds": [], "search": None, "browser": False, "found": 0, "sample": [],
            "learned": time.strftime("%d.%m.%Y %H:%M"), "note": ""}
    say("Открываю сайт…")
    html, final = fetch(url, False)
    if _looks_js(html):
        say("Сайт рисует страницу скриптами — открываю браузером…")
        h2, f2 = fetch(url, True)
        if h2:
            html, final, prof["browser"] = h2, f2, True
    if not html:
        prof["note"] = "Сайт не открылся"
        return prof
    soup = BeautifulSoup(html, "html.parser")
    if soup.find("input", {"type": "password"}) is not None and len(extract_items(html, final)) < 3:
        prof["note"] = "Сайт показывает форму входа — войдите через кнопку «Войти / открыть», и программа будет искать под вашим входом."
    best = []
    # 1) лента
    for fu in _feeds(soup, final):
        say("Нашёл ленту новостей сайта — проверяю…")
        try:
            fx, _ = fetch(fu, False)
            its = parse_feed(fx, final)
            if len(its) >= 3 and sum(1 for i in its if TENDER_WORDS.search(i["name"]) or i["deadline"]) >= 2:
                prof["feeds"].append(fu)
                best += its
        except Exception:
            continue
    # 2) сама страница и разделы
    pages = [(final, extract_items(html, final), html)]
    for cu in _candidates(soup, final):
        say(f"Проверяю раздел: {cu}")
        try:
            h, f = fetch(cu, prof["browser"])
            its = extract_items(h, f)
            if len(its) < 3 and not prof["browser"] and _looks_js(h):
                h, f = fetch(cu, True)
                its = extract_items(h, f)
                if len(its) >= 3:
                    prof["browser"] = True
            pages.append((f, its, h))
        except Exception:
            continue
    pages.sort(key=lambda x: -(len(x[1]) + sum(_score(i) for i in x[1]) / 5))
    for f, its, h in pages[:2]:
        if len(its) >= 3:
            prof["list_urls"].append(f)
            best += its
    # 3) поиск
    for f, its, h in pages[:3]:
        sf = _search_form(BeautifulSoup(h, "html.parser"), f)
        if sf:
            prof["search"] = sf
            break
    uniq = {i["id"]: i for i in best}
    prof["found"] = len(uniq)
    prof["sample"] = [{k: i[k] for k in ("name", "url", "org", "amount", "deadline", "published")} for i in list(uniq.values())[:8]]
    if not prof["found"] and not prof["note"]:
        prof["note"] = ("Не нашёл на сайте список объявлений. Укажите в настройках сайта адрес страницы, где видны тендеры "
                        "(«Страница со списком тендеров») — дальше программа разберёт её сама.")
    return prof


def collect(src, prof, fetch, keywords, latest=True, pages=3, say=lambda m: None, browser_search=None):
    """Собрать объявления по изученному профилю. Возвращает [(запись, слово-или-None)]."""
    import search as _s
    out = []
    lists = ([src["list_url"]] if src.get("list_url") else []) + [u for u in prof.get("list_urls", []) if u != src.get("list_url")]
    if latest or not prof.get("search"):
        for fu in prof.get("feeds", []):
            try:
                fx, _ = fetch(fu, False)
                out += [(r, None) for r in parse_feed(fx, src["url"])]
            except Exception as e:
                say(f"лента не открылась: {e}")
        for lu in lists[:2]:
            u = lu
            for n in range(max(1, pages)):
                say(f"{src.get('name')}: список объявлений, стр. {n + 1}…")
                h, f = fetch(u, prof.get("browser", False))
                its = extract_items(h, f)
                out += [(r, None) for r in its]
                nu = next_page(h, f)
                if not nu or nu == u or not its:
                    break
                u = nu
    sf = prof.get("search") or {}
    for kw in keywords or []:
        if sf.get("type") == "get":
            say(f"{src.get('name')}: поиск «{kw}»…")
            try:
                h, f = fetch(sf["url"].replace("{q}", urlencode({"x": kw})[2:]), prof.get("browser", False))
                out += [(r, kw) for r in extract_items(h, f)]
                continue
            except Exception as e:
                say(f"поиск не сработал: {e}")
        elif sf.get("type") == "browser" and browser_search:
            try:
                h, f = browser_search(lists[0] if lists else src["url"], kw)
                out += [(r, kw) for r in extract_items(h, f)]
                continue
            except Exception as e:
                say(f"поиск не сработал: {e}")
        # поиска на сайте нет — отмечаем подходящие из списка
        q = _s.Query(kw)
        for r, tag in list(out):
            if tag is None and _s.matches({"name": r["name"], "org": r["org"]}, q)[0]:
                out.append((r, kw))
    return out
