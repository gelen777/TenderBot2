"""Чтение документов объявления (Word, Excel, PDF, сканы): список товаров с количеством, срок подачи,
адрес доставки, почта и телефоны заказчика, суть запроса. Нужен прежде всего для tenders.kg,
где в карточке на сайте почти ничего нет, а всё главное лежит во вложенных файлах."""
import os
import re

MAX_FILES = 6
MAX_BYTES = 15 * 1024 * 1024

_H_NAME = re.compile(r"(?i)наименован|название|предмет|товар|услуг|работ")
_H_UNIT = re.compile(r"(?i)ед\.?\s*изм|единиц|ед\.$|^ед")
_H_QTY = re.compile(r"(?i)кол|объ[её]м|^к-во")
_H_NOTE = re.compile(r"(?i)примеч|характерист|описан|требован|спецификац|марка|гост")
_H_PRICE = re.compile(r"(?i)цена|сумма|стоимост")


def _c(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _num(s):
    s = _c(s).replace(" ", "").replace(" ", "").replace(",", ".")
    m = re.match(r"^\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else 0.0


def items_from_rows(rows):
    """rows — список строк таблицы (списки ячеек). Ищем шапку «Наименование … Ед. … Кол-во» и строки под ней."""
    out = []
    i = 0
    while i < len(rows):
        hdr = [_c(x) for x in rows[i]]
        cols = {}
        for j, h in enumerate(hdr):
            if not h or len(h) > 60:
                continue
            if "name" not in cols and _H_NAME.search(h) and not _H_UNIT.search(h):
                cols["name"] = j
            elif "unit" not in cols and _H_UNIT.search(h):
                cols["unit"] = j
            elif "qty" not in cols and _H_QTY.search(h):
                cols["qty"] = j
            elif "note" not in cols and _H_NOTE.search(h):
                cols["note"] = j
            elif "price" not in cols and _H_PRICE.search(h):
                cols["price"] = j
        if "name" in cols and ("qty" in cols or "unit" in cols):
            for r in rows[i + 1:]:
                cell = lambda k: _c(r[cols[k]]) if k in cols and cols[k] < len(r) else ""
                name = cell("name")
                if not name:
                    if not any(_c(x) for x in r):
                        continue
                    break
                if _H_NAME.search(name) and len(name) < 30:       # повтор шапки на новой странице
                    continue
                if re.match(r"(?i)^(итого|всего)", name):
                    break
                it = {"name": name[:300], "unit": cell("unit")[:30], "qty": _num(cell("qty")), "note": cell("note")[:200]}
                if it["name"] in ("1", "2", "3") and not it["unit"]:      # строка с номерами колонок
                    continue
                out.append(it)
            return out
        i += 1
    return out


def table_rows(path):
    """Все таблицы файла как списки строк (Word/Excel); для остального — пусто."""
    ext = os.path.splitext(path)[1].lower()
    tables = []
    try:
        if ext == ".docx":
            from docx import Document
            for tb in Document(path).tables:
                rows = []
                for row in tb.rows:
                    cells, prev = [], None
                    for c in row.cells:            # объединённые ячейки docx повторяет — убираем подряд идущие копии
                        if c._tc is prev:
                            continue
                        prev = c._tc
                        cells.append(c.text)
                    rows.append(cells)
                tables.append(rows)
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            for ws in wb:
                tables.append([["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)][:500])
    except Exception:
        pass
    return tables


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\d])(?:\+?996|8|0)[\s(-]*\d{3,4}[\s)-]*\d{2,3}[\s-]*\d{2}[\s-]*\d{2}(?![\d])|\(\d{4}\)\s*\d-?\d{2}-?\d{2}(?![\d])")
_DATE = r"(\d{1,2}[./․]\d{1,2}[./․]\d{2,4}(?:\s*г[.․]?)?(?:\s*(?:до|в)?\s*\d{1,2}[:.․]\d{2})?)"
_DOT = "\u2024"        # точка в сокращениях и датах — чтобы «г. Бишкек» и «22.12.2026» не обрывали фразу
_ABBR = re.compile(r"(?i)(?<![\w-])(г|ул|д|обл|р-н|пр|пр-т|мкр|кв|им|с|пгт|тел|ед|изм|сом|напр|ст|корп|стр)\.")


def facts(text):
    """Главное из текста: срок, адрес доставки, суть, почта, телефоны."""
    t = re.sub(r"[ \t ]+", " ", text or "")
    t = re.sub(r"(?<=\d)\.(?=\d)", _DOT, t)
    t = _ABBR.sub(lambda m: m.group(1) + _DOT, t)
    one = re.sub(r"\s+", " ", t)
    f = {}
    m = (re.search(r"(?i)(?:предложени\w*|заявк\w*|котировк\w*|документ\w*)[^.]{0,80}?\bдо\s+" + _DATE, one)
         or re.search(r"(?i)(?:срок\w*\s+(?:подачи|предоставления|приема)[^.]{0,60}?)" + _DATE, one))
    if m:
        f["deadline"] = _c(m.group(1))
    _place = re.compile(r"(?i)(?:\bг[.․ ]|\bс[.․]\s|ул[.․ ]|обл|район|р-н|бишкек|ош\b|кыргыз|мкр|пр-т|проспект)")
    for m in re.finditer(r"(?i)(?:до места назначения[^:\n]{0,30}|(?:адрес|мест)\w* (?:поставки|доставки)(?: или [^:\n]{0,40})?|место поставки)\s*:?\s*([^\n]{8,160}?)(?:\.\s|\n|$)", t):
        a = re.sub(r"(?i)^(?:услуг|работ)\s*:\s*", "", _c(m.group(1))).rstrip(" .")
        if _place.search(a) and "___" not in a:
            f["address"] = a
            break
    m = re.search(r"(?i)(просит[^.:]{10,260}[.:])", one) or re.search(r"(?i)(приглаша\w+[^.]{10,260}\.)", one)
    if m:
        w = _c(m.group(1)).rstrip(":").rstrip()
        f["what"] = w[:1].upper() + w[1:] + ("" if w.endswith(".") else ".")
    for m in re.finditer(r"(?i)(срок\w* (?:поставки|выполнения|оказания)[^.]{3,160})", one):
        if re.search(r"(?i)\d.{0,25}(?:дн|день|месяц|недел|год|час|календ|рабоч)|\d\d[.\u2024]\d\d", m.group(1)) and "___" not in m.group(1):
            f["delivery"] = _c(m.group(1))
            break
    for m in re.finditer(r"(?i)(гаранти\w+ (?:срок|период)[^.]{3,120})", one):
        if re.search(r"\d", m.group(1)) and "___" not in m.group(1):
            f["warranty"] = _c(m.group(1))
            break
    m = re.search(r"(?i)(оплат\w+[^.]{3,160})", one)
    if m and re.search(r"(?i)предоплат|после|по факту|в течени|аванс|безнал", m.group(1)):
        f["payment"] = _c(m.group(1))
    emails = []
    for e in _EMAIL.findall(t):
        e = e.strip(".").lower()
        if e not in emails:
            emails.append(e)
    phones = []
    for p in _PHONE.findall(t):
        p = _c(p)
        d = re.sub(r"\D", "", p)
        if len(d) >= 9 and not any(re.sub(r"\D", "", x)[-9:] == d[-9:] for x in phones):
            phones.append(p)
    if emails:
        f["emails"] = emails[:6]
    if phones:
        f["phones"] = phones[:6]
    for k, v in list(f.items()):
        f[k] = [x.replace(_DOT, ".") for x in v] if isinstance(v, list) else v.replace(_DOT, ".")
    return f


def read_file(path):
    import bankdoc
    try:
        text, how = bankdoc.text_from_file(path)
    except Exception as e:  # noqa: BLE001
        text, how = "", f"не прочитан: {e.__class__.__name__}"
    items = []
    for rows in table_rows(path):
        items += items_from_rows(rows)
    return {"text": text or "", "how": how, "items": items, "facts": facts(text)}


def enrich(det, tender, session, folder, download=None, max_files=MAX_FILES):
    """Скачивает файлы объявления в folder, читает их и дополняет карточку: det["docs"], det["doc_facts"],
    состав лота, требования, реквизиты. download(att, folder, session) -> путь."""
    if download is None:
        import scraper
        download = lambda a, fo, s: scraper.download_one(a, fo, s, referer=tender.get("url", ""))
    docs, allf, items = [], {}, []
    for a in (det.get("attachments") or [])[:max_files]:
        rec = {"name": a.get("name", ""), "url": a.get("url", "")}
        try:
            p = download(a, folder, session)
            rec["path"] = p
            if os.path.getsize(p) > MAX_BYTES:
                rec.update(how="файл большой — откройте его сами", text="", items=[])
            else:
                r = read_file(p)
                rec.update(how=r["how"], items=r["items"], text=r["text"][:6000], chars=len(r["text"]))
                for k, v in r["facts"].items():
                    if k in ("emails", "phones"):
                        allf[k] = list(dict.fromkeys((allf.get(k) or []) + v))[:6]
                    elif k not in allf:
                        allf[k] = v
                items += r["items"]
                if not (det.get("bank") or {}).get("found"):
                    try:
                        import bankdoc
                        req = bankdoc.parse_requisites(r["text"], tender.get("org", ""))
                        if req.get("found"):
                            det["bank"] = {**req, "file": p, "how": r["how"], "letter": rec["name"], "source": f"файл «{rec['name']}»"}
                    except Exception:
                        pass
        except Exception as e:  # noqa: BLE001
            rec.update(how="не скачался: " + str(e)[:120], text="", items=[])
        docs.append(rec)
    det["docs"] = docs
    det["doc_facts"] = allf
    det.pop("warning_files", None)
    fl = det.setdefault("fields", {})
    for k, ru in (("deadline", "Срок подачи (из файла)"), ("address", "Адрес доставки (из файла)"),
                  ("delivery", "Срок поставки (из файла)"), ("warranty", "Гарантия (из файла)"), ("payment", "Оплата (из файла)")):
        if allf.get(k):
            fl[ru] = allf[k]
    if allf.get("delivery") and not fl.get("_delivery"):
        fl["_delivery"] = re.sub(r"(?i)^срок\w* (?:поставки|выполнения|оказания)\w*\s*(?:товар\w*|услуг\w*|работ\w*)?\s*[:–-]?\s*", "", allf["delivery"])[:120]
    if allf.get("warranty") and not fl.get("_warranty"):
        fl["_warranty"] = allf["warranty"][:120]
    if items:
        lots = det.get("lots") or []
        if len(lots) == 1 and not lots[0].get("products"):
            lots[0]["products"] = [{"name": x["name"], "unit": x["unit"], "qty": x["qty"], "okgz": ""} for x in items[:200]]
            if len(items) == 1 and items[0]["qty"]:
                lots[0]["qty"], lots[0]["unit"] = items[0]["qty"], items[0]["unit"] or "шт"
    if allf.get("what") and allf["what"] not in (det.get("requirements") or []):
        det["requirements"] = [allf["what"]] + list(det.get("requirements") or [])
    return det
