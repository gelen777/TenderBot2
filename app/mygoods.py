"""Мои товары: прайсы, счета, накладные, КП (Excel, Word, PDF, сканы, фото) и ручной ввод → база товаров с ценой закупки.
Подбор товара к позициям тендера по названию и характеристикам; цена без ухода в минус и маржа считаются на странице.
Всё хранится на компьютере: data/mygoods.json (товары, файлы, настройки) и data/mygoods_picks.json (выбор по тендерам)."""
import csv
import hashlib
import io
import json
import os
import shutil
import re
import threading
import time

import goodsgroups
import marketdb

PATH = ""            # задаёт server.py
PICKS = ""
_lock = threading.RLock()
DEF_SET = {"mm": 10.0, "ex": 6.0, "dl": 0.0}     # мин. наценка %, налоги и расходы % от суммы, доставка сом на тендер
EXTS = (".xlsx", ".xlsm", ".csv", ".txt", ".docx", ".doc", ".pdf", ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")
_idx = {"t": 0, "words": {}, "n": -1}


# ---------- хранение ----------
def load():
    with _lock:
        try:
            with open(PATH, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:  # noqa: BLE001
            d = {}
        d.setdefault("items", [])
        d.setdefault("files", {})
        d["settings"] = {**DEF_SET, **(d.get("settings") or {})}
        return d


def save(d):
    with _lock:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(PATH + ".tmp", PATH)
        _idx["t"] = 0


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w%.,/\"]+", " ", (s or "").lower().replace("ё", "е"))).strip()


def _key(it):
    return hashlib.md5(f"{_norm(it.get('name'))}|{_norm(it.get('brand'))}|{_norm(it.get('supplier'))}".encode()).hexdigest()[:12]


UNITS = [("шт", r"шт|штук|ед\b|единиц|pcs"), ("пачка", r"пач|пчк"), ("упаковка", r"упак|уп\b"), ("коробка", r"кор"),
         ("кг", r"кг|килогр"), ("г", r"^г$|^гр|грамм"), ("л", r"^л$|литр"), ("м", r"^м$|^м\.|метр"), ("м²", r"м2|м²|кв\.?\s*м"),
         ("комплект", r"компл|набор|к-т"), ("рулон", r"рул"), ("пара", r"пар"), ("лист", r"лист"), ("бутылка", r"бут"),
         ("рейс", r"рейс"), ("услуга", r"услуг")]


def unit_norm(u):
    u = (u or "").strip().lower()
    for n, rx in UNITS:
        if re.search(rx, u):
            return n
    return u[:20]


def _num(s):
    s = str(s or "").replace("\u00a0", " ").strip()
    m = re.search(r"-?\d{1,3}(?:[ ]\d{3})+(?:[.,]\d+)?|-?\d+(?:[.,]\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


# ---------- чтение файлов ----------
_H = {"name": r"наимен|назван|товар|продукц|номенклат|позици|product|item|name|описание товара",
      "brand": r"марк|модел|бренд|производит|артикул|brand|model|изготов",
      "spec": r"характер|специфик|параметр|техн|описани|spec",
      "unit": r"^ед|ед\.?\s*изм|единиц|unit|изм\.?$",
      "cost": r"закуп|опт|вход|себест|цена|стоимость за|стоим|price|сом|тариф",
      "sale": r"розн|продаж|моя цена|реализ",
      "sum": r"сумма|итого|всего|total",
      "qty": r"кол|остат|налич|склад|qty|объем|объём",
      "country": r"стран|country|происхожд",
      "supplier": r"поставщ|supplier|продавец"}


def _hdr(row):
    cols = {}
    for j, h in enumerate(row):
        h = _norm(h)
        if not h or len(h) > 70:
            continue
        for k in ("sale", "sum", "supplier", "country", "unit", "qty", "brand", "spec", "name", "cost"):
            if k in cols:
                continue
            if re.search(_H[k], h):
                if k == "sum" and re.search(r"за\s*ед|цена", h):
                    continue
                if k == "spec" and "name" not in cols and re.search(_H["name"], h):
                    continue
                cols[k] = j
                break
    return cols if "name" in cols and ({"cost", "sale", "sum"} & set(cols)) else None


def _rows_items(rows, supplier):
    out = []
    for i, r in enumerate(rows[:40]):
        cols = _hdr(r)
        if not cols:
            continue
        for row in rows[i + 1:]:
            cell = lambda k: str(row[cols[k]]).strip() if k in cols and cols[k] < len(row) and row[cols[k]] is not None else ""
            name = re.sub(r"\s+", " ", cell("name"))
            if not name or not re.search(r"[A-Za-zА-Яа-яЁё]{2}", name):
                continue
            if re.match(r"(?i)^(итого|всего|ндс|сумма)", name) or _hdr(row):
                continue
            qty = _num(cell("qty"))
            cost, sale, sm = _num(cell("cost")), _num(cell("sale")), _num(cell("sum"))
            if not cost and sm and qty:
                cost = round(sm / qty, 2)
            if not cost:
                cost = sale
            if not cost or cost <= 0:
                continue
            out.append({"name": name[:250], "brand": cell("brand")[:120], "spec": cell("spec")[:500], "unit": unit_norm(cell("unit")),
                        "cost": cost, "sale": sale if sale and sale != cost else None, "stock": qty if "qty" in cols else None,
                        "country": cell("country")[:60], "supplier": cell("supplier")[:120] or supplier})
        if out:
            return out
    return out


_LNUM = re.compile(r"(\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)")
_SKIP = re.compile(r"(?i)итого|всего|ндс|прописью|телефон|тел\.|инн|окпо|бик|р/с|расч|банк|счет\s*№|счёт\s*№|дата|подпись|м\.п\.|директор|бухгалтер|адрес|e-?mail")
_UNIT_RX = r"(шт|штук|пач\w*|пчк|уп\w*|кор\w*|кг|л|м2|м|компл\w*|набор|рул\w*|пар\w*|лист\w*|бут\w*|ед)\.?"


def _groupings(toks):
    """«10 375,00 3 750,00» — пробел и разделяет числа, и отделяет тысячи. Все варианты склейки (тысячи — по 3 цифры)."""
    if len(toks) > 9:
        toks = toks[-9:]
    out = []

    def go(i, acc):
        if i == len(toks):
            out.append([float(x.replace(",", ".")) for x in acc])
            return
        go(i + 1, acc + [toks[i]])
        if acc and re.fullmatch(r"\d{1,3}(?:\d{3})*", acc[-1]) and re.fullmatch(r"\d{3}(?:[.,]\d{1,2})?", toks[i]):
            go(i + 1, acc[:-1] + [acc[-1] + toks[i]])
    go(0, [])
    return out or [[]]


def _lines_items(text, supplier):
    """Строки без таблицы (PDF, скан, фото): «Название … ед. кол-во цена сумма» — берём цену по последним числам."""
    out = []
    for ln in (text or "").splitlines():
        ln = re.sub(r"\s+", " ", ln).strip(" .;|")
        if len(ln) < 6 or _SKIP.search(ln):
            continue
        ln = re.sub(r"^\d{1,4}[.)]?\s+", "", ln)
        m = re.match(r"(.*?[A-Za-zА-Яа-яЁё)\]\"»].*?)\s+((?:" + _UNIT_RX + r"\s+)?(?:" + _LNUM.pattern + r"\s*(?:сом|с\.|kgs)?\s*){1,4})$", ln, re.I)
        if not m:
            continue
        name, tail = m.group(1).strip(" -–—:"), m.group(2)
        um = re.match(_UNIT_RX + r"\s+", tail, re.I)
        unit = unit_norm(um.group(1)) if um else ""
        toks = re.findall(r"\d+(?:[.,]\d{1,2})?", tail[um.end():] if um else tail)
        if not toks or not re.search(r"[A-Za-zА-Яа-яЁё]{3}", name):
            continue
        ways = _groupings(toks)
        trip = next((w for w in ways if len(w) >= 3 and w[-3] > 0 and abs(w[-3] * w[-2] - w[-1]) <= max(1, w[-1] * 0.01)), None)
        nums = [x for x in (trip or min(ways, key=len)) if x > 0]
        if not nums:
            continue
        qty, price, check = None, nums[-1], False
        if trip:
            qty, price = nums[-3], nums[-2]
        elif len(nums) == 2:
            if abs(nums[0] * nums[1]) and nums[1] > nums[0] and nums[0] == int(nums[0]) and nums[0] <= 10000:
                qty, price, check = nums[0], nums[1], True
            else:
                price, check = nums[0], True
        if price < 0.5:
            continue
        out.append({"name": name[:250], "brand": "", "spec": "", "unit": unit, "cost": price, "sale": None, "stock": qty,
                    "country": "", "supplier": supplier, "check": check})
    return out


def _xlsx_rows(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    for ws in wb:
        yield [["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)][:20000]


def _csv_rows(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dia = csv.Sniffer().sniff(txt[:4000], delimiters=";,\t")
    except csv.Error:
        dia = csv.excel
        dia.delimiter = ";" if txt.count(";") > txt.count(",") else ","
    return [list(r) for r in csv.reader(io.StringIO(txt), dia)][:20000]


def _text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            t = "\n".join((p.extract_text() or "") for p in PdfReader(path).pages[:80])
            if len(t.strip()) > 80:
                return t, "PDF"
        except Exception:  # noqa: BLE001
            pass
    if ext == ".txt":
        return open(path, encoding="utf-8", errors="ignore").read(), "текст"
    import bankdoc
    return bankdoc.text_from_file(path)


_KIND = [("накладная", r"накладн"), ("счёт", r"сч[её]т(?!чик)|invoice"), ("коммерческое предложение", r"коммерческ|\bкп\b"),
         ("прайс", r"прайс|price|цены"), ("спецификация", r"специфик")]


def _supplier(text, fname):
    m = re.search(r"(?:поставщик|продавец|исполнитель)\s*[:\-]?\s*((?:ОсОО|ООО|ИП|ОАО|ЗАО|ОДО)\s*[«\"]?[^\n,«»\"]{2,50}[»\"]?)", text or "", re.I)
    if not m:
        m = re.search(r"((?:ОсОО|ООО|ОАО|ЗАО|ОДО)\s*[«\"][^\n«»\"]{2,50}[»\"])", text or "")
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    stem = os.path.splitext(os.path.basename(fname))[0]
    stem = re.sub(r"(?i)прайс|price|лист|_|-|\d{1,2}[.]\d{1,2}([.]\d{2,4})?|20\d\d|декабр\w*|январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*", " ", stem)
    return re.sub(r"\s+", " ", stem).strip()[:60] or "из файла"


_XLS_PS = r"""
$ErrorActionPreference = 'Stop'
$x = New-Object -ComObject Excel.Application; $x.Visible = $false; $x.DisplayAlerts = $false
try { $wb = $x.Workbooks.Open($args[0], 0, $true); $wb.SaveAs($args[1], 51); $wb.Close($false) }
finally { try { $x.Quit() } catch {}; [void][Runtime.InteropServices.Marshal]::ReleaseComObject($x) }
"""


def _to_xlsx(path):
    """Старый .xls/.ods → временный .xlsx (через Excel, иначе LibreOffice). Путь или ''."""
    import subprocess
    import tempfile
    try:
        import pdfconv
        eng = pdfconv.engines()
    except Exception:  # noqa: BLE001
        return ""
    tmp = tempfile.mkdtemp(prefix="tb_xls_")
    out = os.path.join(tmp, "f.xlsx")
    src = os.path.join(tmp, "src" + os.path.splitext(path)[1].lower())
    shutil.copyfile(path, src)
    nw = 0x08000000 if os.name == "nt" else 0
    try:
        if eng.get("excel"):
            ps = os.path.join(tmp, "c.ps1")
            with open(ps, "w", encoding="utf-8-sig") as f:
                f.write(_XLS_PS)
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps, src, out],
                           capture_output=True, timeout=120, creationflags=nw)
        if not os.path.isfile(out) and eng.get("soffice"):
            subprocess.run([eng["soffice"], "--headless", "--convert-to", "xlsx", "--outdir", tmp, src],
                           capture_output=True, timeout=120, creationflags=nw)
            alt = os.path.join(tmp, "src.xlsx")
            if os.path.isfile(alt):
                os.replace(alt, out)
    except Exception:  # noqa: BLE001
        pass
    if os.path.isfile(out):
        return out
    shutil.rmtree(tmp, ignore_errors=True)
    return ""


def read(path, fname=None):
    """Товары из одного файла и что это за файл. Ничего не сохраняет."""
    fname = fname or os.path.basename(path)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xls", ".ods"):
        conv = _to_xlsx(path)
        if not conv:
            return {"kind": "", "items": [], "how": "старый формат .xls: не нашёл Excel или LibreOffice — откройте файл в Excel и сохраните как .xlsx"}
        try:
            r = read(conv, fname)
            r["how"] = (r.get("how") or "Excel").replace("Excel", "Excel (.xls)", 1)
            return r
        finally:
            shutil.rmtree(os.path.dirname(conv), ignore_errors=True)
    if ext not in EXTS:
        return {"kind": "", "items": [], "how": "такой файл программа не читает"}
    head, how, items = "", "", []
    try:
        tables = []
        if ext in (".xlsx", ".xlsm"):
            tables = list(_xlsx_rows(path))
            how = "Excel"
            head = "\n".join(" ".join(r) for t in tables[:1] for r in t[:15])
        elif ext == ".csv":
            tables = [_csv_rows(path)]
            how = "CSV"
        elif ext == ".docx":
            import docread
            tables = docread.table_rows(path)
            how = "Word"
        sup = _supplier(head, fname)
        for t in tables:
            items += _rows_items(t, sup)
        if not items and ext not in (".xlsx", ".xlsm", ".csv"):
            text, how = _text(path)
            head = text[:3000]
            sup = _supplier(head, fname)
            if ext == ".docx":    # шапка есть только в тексте — пробуем ещё раз с поставщиком из текста
                for t in tables:
                    items += _rows_items(t, sup)
            if not items:
                items = _lines_items(text, sup)
        elif items and ext == ".docx":
            text, _ = _text(path)
            sup2 = _supplier(text[:3000], fname)
            for it in items:
                if it["supplier"] == _supplier("", fname):
                    it["supplier"] = sup2
    except Exception as e:  # noqa: BLE001
        return {"kind": "", "items": [], "how": f"не прочитан: {e.__class__.__name__}"}
    low = (fname + " " + head[:600]).lower()
    kind = next((k for k, rx in _KIND if re.search(rx, low)), "файл с товарами")
    return {"kind": kind, "items": items, "how": how}


def _merge(d, items, fname):
    """Добавить товары файла: новые — добавить, знакомые — обновить цену, исчезнувшие из нового файла — убрать."""
    now = time.time()
    by = {x["id"]: x for x in d["items"]}
    seen, added, updated = set(), 0, 0
    for it in items:
        it = {k: v for k, v in it.items() if v not in (None, "")}
        it["id"] = _key(it)
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        old = by.get(it["id"])
        if old and old.get("manual"):
            continue                      # что пользователь поправил руками — файл не перезаписывает
        if old:
            if abs((old.get("cost") or 0) - it["cost"]) > 0.005:
                it["prev"] = old.get("cost")
                updated += 1
            else:
                it.pop("prev", None)
            by[it["id"]] = {**old, **it, "file": fname, "at": now}
        else:
            by[it["id"]] = {**it, "file": fname, "at": now, "new": True}
            added += 1
    removed = [k for k, x in by.items() if x.get("file") == fname and k not in seen and not x.get("manual")]
    for k in removed:
        by.pop(k)
    d["items"] = list(by.values())
    return added, updated, len(removed)


def import_file(path, fname=None, sig=""):
    fname = fname or os.path.basename(path)
    r = read(path, fname)
    with _lock:
        d = load()
        for x in d["items"]:            # «новое» — только с последней загрузки
            if x.get("file") == fname:
                x.pop("new", None)
        a, u, rm = _merge(d, r["items"], fname) if r["items"] else (0, 0, 0)
        rep = {"file": fname, "kind": r["kind"], "how": r["how"], "n": len(r["items"]), "added": a, "updated": u, "removed": rm,
               "check": sum(1 for x in r["items"] if x.get("check")), "at": time.time(), "time": time.strftime("%d.%m.%Y %H:%M"),
               "sig": sig, "supplier": (r["items"][0]["supplier"] if r["items"] else "")}
        d["files"][fname] = rep
        save(d)
    return rep


def scan_folder(folder):
    """Папка «Мои прайсы»: новые и изменённые файлы забираем сами."""
    if not folder or not os.path.isdir(folder):
        return []
    d = load()
    out = []
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if fn.startswith(("~$", ".")) or not os.path.isfile(p) or os.path.splitext(fn)[1].lower() not in EXTS + (".xls", ".ods"):
            continue
        st = os.stat(p)
        sig = f"{int(st.st_mtime)}-{st.st_size}"
        f = d["files"].get(fn) or {}
        if f.get("sig") == sig or (f.get("ignored") and f.get("ignored_sig") == sig):
            continue
        out.append(import_file(p, fn, sig))
    return out


def forget_file(fname):
    """Убрать товары файла (сам файл не трогаем; пока его не заменят новым — не читаем)."""
    with _lock:
        d = load()
        d["items"] = [x for x in d["items"] if x.get("file") != fname or x.get("manual")]
        f = d["files"].get(fname) or {}
        d["files"][fname] = {"file": fname, "ignored": True, "ignored_sig": f.get("sig", ""), "n": 0, "time": time.strftime("%d.%m.%Y %H:%M")}
        save(d)


def put_item(it):
    """Ручной ввод и правка. Поправленный руками товар файл больше не перезаписывает."""
    with _lock:
        d = load()
        clean = {"name": str(it.get("name") or "").strip()[:250], "brand": str(it.get("brand") or "").strip()[:120],
                 "spec": str(it.get("spec") or "").strip()[:500], "unit": unit_norm(it.get("unit") or "шт"),
                 "cost": _num(it.get("cost")) or 0, "sale": _num(it.get("sale")), "stock": _num(it.get("stock")),
                 "supplier": str(it.get("supplier") or "").strip()[:120], "country": str(it.get("country") or "").strip()[:60]}
        if not clean["name"] or clean["cost"] <= 0:
            return None
        old = next((x for x in d["items"] if x["id"] == it.get("id")), None) if it.get("id") else None
        if old:
            if abs((old.get("cost") or 0) - clean["cost"]) > 0.005:
                clean["prev"] = old.get("cost")
            old.update({k: v for k, v in clean.items()}, manual=True, at=time.time())
            res = old
        else:
            clean.update(id="m" + _key(clean)[:10] + hex(int(time.time()))[-4:], manual=True, file="", at=time.time(), new=True)
            d["items"].append(clean)
            res = clean
        save(d)
        return res


def delete(ids):
    with _lock:
        d = load()
        ids = set(ids)
        d["items"] = [x for x in d["items"] if x["id"] not in ids]
        save(d)


def set_settings(s):
    with _lock:
        d = load()
        for k in DEF_SET:
            if k in s:
                d["settings"][k] = max(0.0, min(95.0 if k != "dl" else 1e9, float(_num(s[k]) or 0)))
        save(d)
        return d["settings"]


def grp(it):
    return goodsgroups.group_of("", it.get("name", "") + " " + it.get("spec", ""))


def listing(q="", g="", limit=400):
    d = load()
    words = marketdb.stems(q) if q else []
    out, groups = [], {}
    for it in d["items"]:
        gi = grp(it)
        groups[gi] = groups.get(gi, 0) + 1
        if g and gi != g:
            continue
        if words:
            st = set(marketdb.stems(" ".join([it.get("name", ""), it.get("brand", ""), it.get("spec", ""), it.get("supplier", "")])))
            if not all(w in st or any(s.startswith(w) for s in st) for w in words):
                continue
        out.append({**it, "grp": gi, "grp_name": goodsgroups.NAMES.get(gi, "")})
    out.sort(key=lambda x: (not x.get("new"), x.get("name", "").lower()))
    files = sorted(d["files"].values(), key=lambda f: -(f.get("at") or 0))
    return {"items": out[:limit], "total": len(d["items"]), "found": len(out), "files": files, "settings": d["settings"],
            "groups": [{"id": k, "name": goodsgroups.NAMES.get(k, k), "n": n} for k, n in sorted(groups.items(), key=lambda x: -x[1])]}


def csv_text():
    d = load()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Товар", "Марка/модель", "Характеристики", "Ед.", "Закупка, сом", "Моя цена", "Остаток", "Поставщик", "Страна", "Файл"])
    for it in sorted(d["items"], key=lambda x: x.get("name", "")):
        w.writerow([it.get("name", ""), it.get("brand", ""), it.get("spec", ""), it.get("unit", ""), it.get("cost", ""), it.get("sale") or "",
                    "" if it.get("stock") is None else it["stock"], it.get("supplier", ""), it.get("country", ""), it.get("file") or "вручную"])
    return "\ufeff" + buf.getvalue()


# ---------- подбор к позиции тендера ----------
_COLORS = {"син": "синий", "черн": "чёрный", "красн": "красный", "зелен": "зелёный", "бел": "белый", "желт": "жёлтый",
           "сер": "серый", "коричн": "коричневый", "оранж": "оранжевый", "фиолет": "фиолетовый", "голуб": "голубой", "розов": "розовый"}
_MATS = {"картон": "картон", "пластик": "пластик", "пвх": "пластик", "полипроп": "пластик", "металл": "металл", "сталь": "металл",
         "дерев": "дерево", "стекл": "стекло", "кожа": "кожа", "ткан": "ткань", "алюмин": "алюминий", "хлопок": "хлопок", "бумаж": "бумага"}
_NUMF = [("формат", r"(?<![\w])([аa][0-6])(?![\w])", None), ("плотность", r"(\d{2,3})\s*(?:г\s*/\s*м\s*[2²]|гр?/м|gsm)", "г/м²"),
         ("листов", r"(\d{2,4})\s*(?:лист|л\.?(?=[\s,;)]|$))", "л"), ("мм", r"(\d+(?:[.,]\d+)?)\s*мм", "мм"),
         ("мл", r"(\d+(?:[.,]\d+)?)\s*мл", "мл"), ("литров", r"(\d+(?:[.,]\d+)?)\s*(?:литр|л\b)(?!ист)", "л"),
         ("кг", r"(\d+(?:[.,]\d+)?)\s*кг", "кг"), ("грамм", r"(\d+(?:[.,]\d+)?)\s*(?:гр?\.?|грамм)(?![/\w])", "г"),
         ("мощность", r"(\d+(?:[.,]\d+)?)\s*(?:вт|w)\b", "Вт"), ("память", r"(\d+)\s*(?:гб|gb)\b", "ГБ"),
         ("диагональ", r"(\d+(?:[.,]\d+)?)\s*(?:\"|”|дюйм)", "\""), ("напряжение", r"(\d+)\s*(?:в|v)\b(?!т)", "В"),
         ("размер", r"(\d+\s*[xх×*]\s*\d+(?:\s*[xх×*]\s*\d+)?)\s*(?:мм|см|м)?", ""), ("№", r"№\s*(\d+(?:/\d+)?)", ""),
         ("процент", r"(\d+(?:[.,]\d+)?)\s*%", "%")]


def feats(text):
    t = (text or "").lower().replace("ё", "е")
    f = {}
    for k, rx, u in _NUMF:
        m = re.search(rx, t)
        if m:
            v = m.group(1).replace(",", ".").replace(" ", "").replace("х", "x").replace("×", "x").replace("*", "x")
            f[k] = (v.upper().replace("А", "A") if k == "формат" else v, u)
    for st, c in _COLORS.items():
        if re.search(r"(?<![а-я])" + st + r"[а-я]*", t):
            f["цвет"] = (c, "")
            break
    for st, c in _MATS.items():
        if st in t:
            f["материал"] = (c, "")
            break
    return f


def _same(k, a, b):
    if k in ("формат", "цвет", "материал", "размер", "№"):
        return a == b
    try:
        x, y = float(a), float(b)
    except ValueError:
        return a == b
    if k == "процент":            # «белизна не менее 146 %» — у товара не меньше
        return y >= x - 0.01
    return abs(x - y) <= max(0.01, x * 0.02)


def checks(pos_text, item):
    pf = feats(pos_text)
    itf = feats(" ".join([item.get("name", ""), item.get("brand", ""), item.get("spec", "")]))
    out = []
    for k, (v, u) in pf.items():
        vv = v.replace(".", ",") if re.fullmatch(r"\d+\.\d+", v) else v
        lab = (f"№ {vv}" if k == "№" else f"{vv} {u}".strip() if u else f"{k} {vv}" if k == "размер" else vv)
        if k not in itf:
            out.append([lab, "q"])
        else:
            out.append([lab, "y" if _same(k, v, itf[k][0]) else "n"])
    return out


_STOP = {"для", "из", "с", "в", "на", "и", "или", "не", "менее", "более", "тип", "вид", "цвет", "размер", "формат", "товар", "шт", "мм",
         "см", "г", "кг", "л", "мл", "м", "до", "от", "по", "без", "под", "со", "лист", "листов", "плотность", "толщина", "линии"}


def _core(text):
    return [w for w in marketdb.stems(text) if w not in _STOP and not re.match(r"^\d", w) and len(w) > 1]


def _index(items):
    if _idx["t"] and _idx["n"] == len(items) and time.time() - _idx["t"] < 300:
        return _idx["words"]
    words = {}
    for i, it in enumerate(items):
        for w in set(_core(" ".join([it.get("name", ""), it.get("brand", "")]))):
            words.setdefault(w, set()).add(i)
    _idx.update(t=time.time(), words=words, n=len(items))
    return words


def score(pos_text, item, core=None):
    core = core or _core(pos_text)
    if not core:
        return 0, []
    st = set(_core(" ".join([item.get("name", ""), item.get("brand", ""), item.get("spec", "")])))
    head = core[0]
    name_part = sum(1 for w in core[:8] if w in st) / min(len(core), 8)
    if head not in st:
        name_part *= 0.5
    ch = checks(pos_text, item)
    feat_part = (sum(1 if s == "y" else 0.5 if s == "q" else 0 for _, s in ch) / len(ch)) if ch else name_part
    return round(100 * (0.6 * name_part + 0.4 * feat_part)), ch


def match(positions, mc=None, limit=6):
    """positions: [{name, unit, qty, plan, okgz}] → кандидаты из моих товаров (по совпадению) и цена рынка за единицу."""
    d = load()
    items = d["items"]
    words = _index(items)
    out = []
    for p in positions:
        text = " ".join([p.get("name") or "", p.get("spec") or ""])
        core = _core(text)
        cand = set()
        for w in core[:6]:
            cand |= words.get(w, set())
            if len(w) >= 5:      # «ручк» ↔ «ручки»: основа короче — ищем и по началу
                for k, v in words.items():
                    if k.startswith(w[:5]):
                        cand |= v
        res = []
        pu = unit_norm(p.get("unit"))
        for i in cand:
            it = items[i]
            sc, ch = score(text, it, core)
            if sc < 30:
                continue
            if pu and it.get("unit") and unit_norm(it["unit"]) != pu:
                ch = ch + [[f"ед. изм.: у вас {it['unit']}, просят {pu}", "q"]]
            res.append({"id": it["id"], "name": it.get("name", ""), "brand": it.get("brand", ""), "spec": it.get("spec", ""),
                        "unit": it.get("unit", ""), "cost": it.get("cost"), "stock": it.get("stock"), "supplier": it.get("supplier", ""),
                        "country": it.get("country", ""), "score": sc, "checks": ch})
        res.sort(key=lambda x: (-x["score"], x["cost"] or 0))
        mk = None
        if mc is not None:
            try:
                key = marketdb._prod_key(p) if p.get("okgz") else marketdb.match_name(mc, p.get("name") or "")
                s = marketdb._by_key(mc, key) if key else None
                if s:
                    mk = {"win": s.get("win"), "advice": s.get("advice"), "plan": s.get("plan"), "tenders": s.get("tenders")}
            except Exception:  # noqa: BLE001
                mk = None
        out.append({"cands": res[:limit], "market": mk})
    return {"positions": out, "settings": d["settings"], "total": len(items)}


def picks_get(tid):
    try:
        with open(PICKS, encoding="utf-8") as f:
            return json.load(f).get(tid) or {}
    except Exception:  # noqa: BLE001
        return {}


def picks_put(tid, pk):
    with _lock:
        try:
            with open(PICKS, encoding="utf-8") as f:
                allp = json.load(f)
        except Exception:  # noqa: BLE001
            allp = {}
        allp[tid] = pk
        if len(allp) > 500:
            for k in list(allp)[:len(allp) - 500]:
                allp.pop(k)
        with open(PICKS + ".tmp", "w", encoding="utf-8") as f:
            json.dump(allp, f, ensure_ascii=False)
        os.replace(PICKS + ".tmp", PICKS)
