"""Мастер документов: программа сама разбирает документ клиента (Word / Excel) и предлагает,
что и где заполнить или поменять. Пользователь смотрит список, правит, отмечает галочками — и получает
готовый документ с сохранённым оформлением. Из заполненного документа можно сделать образец (шаблон с метками).

Два режима:
  • правила (по умолчанию, бесплатно, без интернета): пропуски ____, подписи «ИНН / Банк / Директор…»,
    таблица товаров, суммы и суммы прописью, даты;
  • ИИ Claude (если в настройках есть ключ Anthropic API): понимает любые документы, предлагает правки сам.
Оба режима только ПРЕДЛАГАЮТ — применяется то, что отметил пользователь.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime

import documents as D
import tpledit

BLANK = re.compile(r"_{3,}|…{2,}|\.{6,}|\[\s*(?:указать|укажите|вписать|заполнить)?[^\]]{0,40}\]|<\s*(?:указать|укажите)[^>]{0,40}>|"
                   r"\((?:указать|укажите|вписать)[^)]{0,60}\)", re.I)
DATE_BLANK = re.compile(r"«\s*_*\s*»\s*_{2,}\s*(?:20_*|20\d\d)?\s*(?:г\.?|года)?|_{1,2}\.\s*_{1,2}\.\s*(?:20)?_{2,4}(?:\s*г\.?)?")

# подпись рядом с пропуском → какую метку подставить (порядок важен: точные раньше общих)
LABELS = [
    (r"\bИНН\b", "ИНН"), (r"\bОКПО\b", "ОКПО"), (r"\bБИК\b", "БИК"),
    (r"(?:р/с|р\.\s*с\.|расч[её]тн\w*\s+сч[её]т\w*|лицев\w*\s+сч[её]т\w*|сч[её]т\s*№|IBAN|номер\s+сч[её]та)", "Счет"),
    (r"(?:наименование\s+банка|в\s+банке|\bбанк\w*)", "Банк"),
    (r"(?:рег(?:истрационн\w*)?\.?\s*(?:номер|№)|свидетельств\w+\s+о\s+(?:гос\w*\s+)?регистрац\w+)", "РегНомер"),
    (r"(?:фактическ\w+|почтов\w+)\s+адрес\w*", "ФактАдрес"),
    (r"(?:юридическ\w+\s+адрес\w*|юр\.\s*адрес|адрес\s+регистрац\w+|местонахожден\w+|\bадрес\w*)", "ЮрАдрес"),
    (r"(?:e-?mail|эл\.?\s*почт\w+|электронн\w+\s+почт\w+|электронн\w+\s+адрес\w*)", "Email"),
    (r"(?:\bтел\w*|контактн\w+\s+номер\w*|моб\w*\.?)", "Телефон"),
    (r"(?:должность)", "Должность"),
    (r"(?:Ф\.?И\.?О\.?\s+(?:руководител\w+|директор\w+)|руководител\w+|директор\w*|в\s+лице)", "Руководитель"),
    (r"(?:на\s+основании|действующ\w+\s+на\s+основании)", "Основание"),
    (r"(?:номер\s+(?:тендер\w*|закупк\w*|конкурс\w*|объявлени\w*)|(?:тендер|конкурс|закупк\w*)\s*№)", "НомерТендера"),
    (r"(?:наименование\s+(?:закупк\w*|тендер\w*|конкурс\w*)|предмет\s+(?:закупк\w*|договор\w*|конкурс\w*))", "НазваниеТендера"),
    (r"(?:закупающ\w+\s+организац\w*|заказчик\w*|покупател\w*)", "Заказчик"),
    (r"(?:наименование\s+(?:участник\w*|поставщик\w*|исполнител\w*|подрядчик\w*|организац\w*|компани\w*|юридическ\w+\s+лиц\w*)|"
     r"полное\s+наименование|\bпоставщик\w*|\bисполнител\w*|\bподрядчик\w*|\bучастник\w*|\bпродав\w*)", "УчастникПолностью"),
    (r"(?:прописью)", "СуммаПрописью"),
    (r"(?:(?:общ\w+|итогов\w+|полн\w+)\s+(?:сумм\w*|стоимост\w*|цен\w*)|сумм\w+\s+(?:договор\w*|предложени\w*|контракт\w*)|\bсумм\w*|\bстоимост\w*|\bцена\b)", "Сумма"),
    (r"(?:срок\w*\s+поставк\w*|срок\w*\s+исполнени\w*)", "СрокПоставки"),
    (r"(?:гарант\w+\s+срок\w*|срок\w*\s+гарант\w*)", "Гарантия"),
    (r"(?:\bдата\b|\bот\b\s*$)", "ДатаПисьма"),
]
LABELS = [(re.compile(rx, re.I), key) for rx, key in LABELS]
FIELD_RU = {"ИНН": "ИНН", "ОКПО": "ОКПО", "БИК": "БИК", "Счет": "Расчётный счёт", "Банк": "Банк", "РегНомер": "Рег. номер",
            "ФактАдрес": "Фактический адрес", "ЮрАдрес": "Юридический адрес", "Email": "E-mail", "Телефон": "Телефон",
            "Должность": "Должность", "Руководитель": "Руководитель", "Основание": "Основание", "НомерТендера": "Номер тендера",
            "НазваниеТендера": "Название закупки", "Заказчик": "Заказчик", "УчастникПолностью": "Наименование организации",
            "СуммаПрописью": "Сумма прописью", "Сумма": "Сумма", "СрокПоставки": "Срок поставки", "Гарантия": "Гарантия",
            "ДатаПисьма": "Дата", "Дата": "Дата"}

COLS = {
    "n": re.compile(r"^(№|n|#|п/п|№\s*п/п)$", re.I),
    "name": re.compile(r"наимен|товар|предмет|описан|работ|услуг|позици", re.I),
    "unit": re.compile(r"ед\.?\s*изм|единиц|ед\.|^ед$", re.I),
    "qty": re.compile(r"кол-?во|количеств|объ[её]м|кол\.", re.I),
    "price": re.compile(r"цена|стоимость\s+(?:за\s+)?ед|за\s+единиц", re.I),
    "sum": re.compile(r"сумм|стоимост|итого|всего", re.I),
}
TOTAL_ROW = re.compile(r"^\s*(итого|всего|общ\w*\s+сумм\w*)", re.I)
SUM_IN_TEXT = re.compile(r"(\d{1,3}(?:[  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(\s*\()([^()]{6,200}?)(\)\s*(?:сом|KGS|kgs|\(?сом))", re.I)


def fmt_money(x):
    x = round(float(x), 2)
    s = f"{x:,.2f}".replace(",", " ").replace(".", ",")
    return s[:-3] if s.endswith(",00") else s


def _num(s):
    s = str(s or "").replace(" ", " ").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def context(t, det, company, items, total=None):
    """Значения для подстановки: метки программы + суммы по товарам."""
    t = t or {}
    items = [i for i in (items or []) if (i.get("name") or "").strip()]
    tot = sum((_num(i.get("qty")) or 0) * (_num(i.get("price")) or 0) for i in items) if items else (_num(total) or 0)
    offer = {"total": tot or float(t.get("amount") or 0), "lots": [], "delivery": "", "warranty": "", "gopp": {}}
    m = D.placeholders(t, det or {}, company or {}, offer)
    m["Сумма"] = fmt_money(offer["total"]) if offer["total"] else ""
    m["СуммаПрописью"] = D.money_words(offer["total"]) if offer["total"] else ""
    if not t.get("number"):
        for k in ("НомерТендера", "НазваниеТендера", "Заказчик", "ПланСумма", "СрокПодачи", "Метод"):
            m[k] = ""
    return {k: ("" if v is None else str(v)) for k, v in m.items()}, items, offer["total"]


def _label_key(label):
    best = None
    for rx, key in LABELS:
        for mm in rx.finditer(label):
            if best is None or mm.end() > best[0]:
                best = (mm.end(), key)
    return best[1] if best else None


# ------------------------------------------------------------------ правила
def _fill_blanks(text, prev, ctx):
    """Пропуски в одном абзаце → (новый текст, [поля])."""
    fields, out, last = [], [], 0

    def dsub(mm):
        fields.append("ДатаПисьма" if "«" in mm.group(0) else "Дата")
        return ctx["ДатаПисьма"] if "«" in mm.group(0) else ctx["Дата"]
    t2 = DATE_BLANK.sub(dsub, text)
    # подпись «Директор ______ / ______ /»: первое — место для подписи, во второе — фамилия с инициалами
    SIG = "\x00SIG\x00"
    def ssub(m):
        if ctx.get("РуководительКратко"):
            fields.append("Руководитель")
            return SIG + m.group(1) + ctx["РуководительКратко"] + m.group(3)
        return m.group(0)
    sig_keep = {}
    def keep(m):
        sig_keep[len(sig_keep)] = m.group(0)
        return f"\x00K{len(sig_keep) - 1}\x00"
    t2 = re.sub(r"(_{4,})(\s*/\s*)(?:_{4,})(\s*/)", lambda m: keep(m) if not ctx.get("РуководительКратко") else
                (lambda k: k + m.group(2) + ctx["РуководительКратко"] + m.group(3))(keep(re.match(r"_+", m.group(1)))), t2)
    for mm in BLANK.finditer(t2):
        label = t2[max(0, mm.start() - 80):mm.start()]
        label = re.split(r"[.;]\s|_{3,}", label)[-1] if label.strip() else ""
        if not label.strip(" :–-\t"):
            label = prev
        key = _label_key(label)
        val = ctx.get(key, "") if key else ""
        if key == "Руководитель" and re.search(r"/\s*$", t2[:mm.start()]):
            val = ctx.get("РуководительКратко", val)
        out.append(t2[last:mm.start()])
        if val:
            out.append(val)
            fields.append(key)
        else:
            out.append(mm.group(0))
        last = mm.end()
    out.append(t2[last:])
    new = "".join(out)
    new = re.sub(r"\x00K(\d+)\x00", lambda m: sig_keep[int(m.group(1))], new)
    if sig_keep and ctx.get("РуководительКратко") and "Руководитель" not in fields:
        fields.append("Руководитель")
    return new, fields


def _sums_in_text(text, ctx):
    if not ctx.get("Сумма"):
        return text, []
    def sub(mm):
        words = ctx["СуммаПрописью"].rsplit(" сом", 1)[0]
        if mm.group(3)[:1].isupper():
            words = words[:1].upper() + words[1:]
        return ctx["Сумма"] + mm.group(2) + words + mm.group(4)
    new = SUM_IN_TEXT.sub(sub, text)
    return new, (["Сумма"] if new != text else [])


def _table_map(cells):
    m = {}
    for i, c in enumerate(cells):
        c = c.strip()
        if len(c) > 60:
            continue
        for k, rx in COLS.items():
            if k not in m and rx.search(c):
                if k == "sum" and "price" not in m and re.search(r"за\s+ед|единиц", c, re.I):
                    m["price"] = i
                else:
                    m[k] = i
                break
    return m if ("name" in m and ("qty" in m or "price" in m or "sum" in m)) else None


def _docx_tables(doc):
    from docx.table import Table
    for bi, el in enumerate(doc.element.body.iterchildren()):
        if el.tag.split("}")[-1] == "tbl":
            yield bi, Table(el, doc)


def _row_texts(row):
    seen, out = set(), []
    for c in row.cells:
        if id(c._tc) in seen:
            out.append(None)
            continue
        seen.add(id(c._tc))
        out.append(c.text)
    return out


def analyze_docx(path, ctx, items, total):
    import docx
    doc = docx.Document(path)
    blocks = tpledit._blocks(doc)
    sugg, used = [], set()
    goods = None
    # таблица товаров
    if items:
        for bi, tb in _docx_tables(doc):
            for hr, row in enumerate(tb.rows[:3]):
                cm = _table_map([x or "" for x in _row_texts(row)])
                if cm:
                    data = []
                    for ri in range(hr + 1, len(tb.rows)):
                        tx = [x or "" for x in _row_texts(tb.rows[ri])]
                        if re.fullmatch(r"\s*1?\s*", " ".join(tx)) and ri == hr + 1 and all(re.fullmatch(r"\s*\d*\s*", x) for x in tx):
                            continue          # строка нумерации столбцов 1 2 3 4
                        if any(TOTAL_ROW.search(x) for x in tx):
                            break
                        data.append(ri)
                    goods = {"t": bi, "header": hr, "cols": cm, "rows": data}
                    break
            if goods:
                break
    if goods:
        rows = []
        for i, it in enumerate(items, 1):
            q, p = _num(it.get("qty")) or 0, _num(it.get("price")) or 0
            rows.append({"n": str(i), "name": it.get("name", ""), "unit": it.get("unit", ""),
                         "qty": fmt_money(q) if q else "", "price": fmt_money(p) if p else "", "sum": fmt_money(q * p) if q and p else ""})
        sugg.append({"id": f"goods{goods['t']}", "type": "goods", "field": "Таблица товаров", "t": goods["t"],
                     "header": goods["header"], "cols": goods["cols"], "data_rows": goods["rows"], "rows": rows,
                     "total": fmt_money(total), "old": f"{len(goods['rows'])} строк(и) в таблице",
                     "new": f"{len(rows)} строк(и), итого {fmt_money(total)}", "why": "Правило: таблица товаров", "on": True})
        used |= {bid for bid, p, w in blocks if w and w["t"] == goods["t"]}
    # пропуски, суммы
    prev = ""
    by_cell = {}
    for bid, p, w in blocks:
        if w:
            by_cell[(w["t"], w["r"], w["c"])] = p.text
    for bid, p, w in blocks:
        text = p.text
        if bid in used or not text.strip():
            if w and not text.strip():
                left = by_cell.get((w["t"], w["r"], w["c"] - 1), "")
                key = _label_key(left) if left and len(left) < 80 else None
                if key and ctx.get(key) and w["first"]:
                    sugg.append({"id": bid, "type": "text", "field": FIELD_RU.get(key, key), "old": "", "new": ctx[key],
                                 "where": left.strip()[:80], "why": "Правило: пустая ячейка рядом с «" + left.strip()[:40] + "»", "on": True})
            prev = text or prev
            continue
        label_prev = prev
        if w and w["c"] > 0:
            label_prev = by_cell.get((w["t"], w["r"], w["c"] - 1), prev)
        new, f1 = _fill_blanks(text, label_prev, ctx)
        new, f2 = _sums_in_text(new, ctx)
        if new != text:
            fs = [FIELD_RU.get(x, x) for x in dict.fromkeys(f1 + f2)]
            sugg.append({"id": bid, "type": "text", "field": ", ".join(fs), "old": text, "new": new,
                         "where": "", "why": "Правило: " + ("пропуск" if f1 else "сумма в тексте"), "on": True})
        elif w and re.fullmatch(r"\s*(_{3,}|…+|\.{5,})\s*", text):
            left = by_cell.get((w["t"], w["r"], w["c"] - 1), "")
            key = _label_key(left) if left else None
            if key and ctx.get(key):
                sugg.append({"id": bid, "type": "text", "field": FIELD_RU.get(key, key), "old": text, "new": ctx[key],
                             "where": left.strip()[:80], "why": "Правило: пустая ячейка", "on": True})
        prev = text
    return sugg


def analyze_xlsx(path, ctx, items, total):
    data = tpledit.xlsx_read(path)
    sugg = []
    for sh in data["sheets"]:
        rows = sh["rows"]
        goods = None
        if items:
            for r, row in enumerate(rows[:40]):
                cm = _table_map([x or "" for x in row])
                if cm:
                    data_rows = []
                    for rr in range(r + 1, len(rows)):
                        tx = [x or "" for x in rows[rr]]
                        if any(TOTAL_ROW.search(x) for x in tx):
                            goods_total = rr
                            break
                        data_rows.append(rr)
                    else:
                        goods_total = None
                    goods = (r, cm, data_rows, goods_total)
                    break
        cells, gset = [], set()
        if goods:
            r, cm, data_rows, trow = goods
            for i, it in enumerate(items):
                rr = (data_rows[i] if i < len(data_rows) else (data_rows[-1] + 1 + i - len(data_rows) if data_rows else r + 1 + i))
                q, p = _num(it.get("qty")) or 0, _num(it.get("price")) or 0
                vals = {"n": str(i + 1), "name": it.get("name", ""), "unit": it.get("unit", ""), "qty": q, "price": p, "sum": round(q * p, 2)}
                for k, ci in cm.items():
                    if k in vals and vals[k] not in ("", 0):
                        cells.append({"sheet": sh["name"], "r": rr + 1, "c": ci + 1, "v": str(vals[k])})
                        gset.add((rr, ci))
            if trow is not None and "sum" in cm:
                cells.append({"sheet": sh["name"], "r": trow + 1, "c": cm["sum"] + 1, "v": str(round(total, 2))})
            if cells:
                sugg.append({"id": f"goods_{sh['name']}", "type": "cells", "field": "Таблица товаров", "cells": cells,
                             "old": f"лист «{sh['name']}»", "new": f"{len(items)} строк(и), итого {fmt_money(total)}",
                             "why": "Правило: таблица товаров", "on": True})
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                if v is None or (r, c) in gset:
                    continue
                if v and BLANK.search(v) or DATE_BLANK.search(v or ""):
                    new, f = _fill_blanks(v, row[c - 1] if c else "", ctx)
                    if new != v:
                        sugg.append({"id": f"{sh['name']}!{r + 1}:{c + 1}", "type": "cells", "field": ", ".join(FIELD_RU.get(x, x) for x in f),
                                     "cells": [{"sheet": sh["name"], "r": r + 1, "c": c + 1, "v": new}], "old": v, "new": new,
                                     "why": "Правило: пропуск", "on": True})
                    continue
                if not (v or "").strip() and c > 0 and (row[c - 1] or "").strip() and len(row[c - 1]) < 60:
                    key = _label_key(row[c - 1])
                    if key and ctx.get(key) and not (key in ("Сумма", "СуммаПрописью") and goods):
                        sugg.append({"id": f"{sh['name']}!{r + 1}:{c + 1}", "type": "cells", "field": FIELD_RU.get(key, key),
                                     "cells": [{"sheet": sh["name"], "r": r + 1, "c": c + 1, "v": ctx[key]}], "old": "", "new": ctx[key],
                                     "where": row[c - 1][:60], "why": "Правило: пустая ячейка рядом с подписью", "on": True})
    return sugg


# ------------------------------------------------------------------ ИИ
AI_PROMPT = """Ты помогаешь поставщику в Кыргызстане заполнить документ для тендера или договора.
Ниже — документ, разбитый на абзацы с id, и данные компании/закупки/товаров.
Предложи правки: заполни пропуски, замени данные чужой организации на данные компании, обнови суммы
(цифрами и прописью), даты, названия товаров. Правь только то, что нужно. Не придумывай данных, которых нет
в разделе ДАННЫЕ — если значения нет, оставь место пустым. Сохраняй язык и стиль документа.
Ответь ТОЛЬКО JSON без пояснений: {"changes":[{"id":"<id абзаца>","new":"<полный новый текст абзаца>","why":"<коротко по-русски>"}]}"""


def ai_suggest(key, model, blocks, ctx, items, total, already=()):
    import requests
    lines = [f"[{b['id']}] {b['text']}" for b in blocks if (b.get("text") or "").strip() and b["id"] not in already][:700]
    doc_text = "\n".join(lines)[:60000]
    data = {k: v for k, v in ctx.items() if v}
    payload = {"model": model or "claude-sonnet-5-5", "max_tokens": 8000,
               "messages": [{"role": "user", "content":
                             AI_PROMPT + "\n\nДАННЫЕ:\n" + json.dumps({"значения": data, "товары": items, "итого": total},
                                                                    ensure_ascii=False) + "\n\nДОКУМЕНТ:\n" + doc_text}]}
    r = requests.post("https://api.anthropic.com/v1/messages", json=payload, timeout=180,
                      headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if r.status_code == 401:
        raise RuntimeError("Ключ Anthropic API не подходит — проверьте его в Настройки → Умный режим")
    if r.status_code >= 400:
        raise RuntimeError(f"ИИ ответил ошибкой {r.status_code}: {r.text[:200]}")
    txt = "".join(c.get("text", "") for c in r.json().get("content", []) if c.get("type") == "text")
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        return []
    try:
        ch = json.loads(m.group(0)).get("changes", [])
    except ValueError:
        return []
    by = {b["id"]: b["text"] for b in blocks}
    out = []
    for c in ch:
        bid, new = str(c.get("id", "")), str(c.get("new", ""))
        if bid in by and new and new != by[bid]:
            out.append({"id": bid, "type": "text", "field": "ИИ", "old": by[bid], "new": new,
                        "why": "ИИ: " + str(c.get("why", ""))[:200], "on": True, "ai": True})
    return out


def ai_test(key, model):
    import requests
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=40,
                      json={"model": model or "claude-sonnet-5-5", "max_tokens": 10,
                            "messages": [{"role": "user", "content": "Ответь одним словом: готов"}]},
                      headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if r.status_code == 401:
        return False, "Ключ не подходит"
    if r.status_code >= 400:
        return False, f"Ошибка {r.status_code}: {r.text[:150]}"
    return True, "Ключ работает"


# ------------------------------------------------------------------ общий вход
def analyze(path, ctx, items, total, ai=None):
    kind = "xlsx" if path.lower().endswith((".xlsx", ".xlsm")) else "docx"
    sugg = analyze_xlsx(path, ctx, items, total) if kind == "xlsx" else analyze_docx(path, ctx, items, total)
    note = ""
    if ai and kind == "docx":
        try:
            blocks = tpledit.docx_read(path)["blocks"]
            taken = {s["id"] for s in sugg if s["type"] == "text"} | \
                    {b["id"] for b in blocks for s in sugg if s["type"] == "goods" and b["id"].startswith(f"t{s['t']}_")}
            extra = ai_suggest(ai["key"], ai.get("model"), blocks, ctx, items, total, already={b for b in taken if not b.startswith("p")})
            by = {s["id"]: s for s in sugg}
            for s in extra:
                if s["id"] in by and by[s["id"]]["type"] == "text":
                    by[s["id"]].update(new=s["new"], why=s["why"] + " (вместо правила)", ai=True)
                elif s["id"] not in by:
                    sugg.append(s)
        except Exception as e:
            note = f"Умный режим не сработал: {e}. Показаны правки по правилам."
    elif ai and kind == "xlsx":
        note = "Для Excel умный режим пока не используется — показаны правки по правилам."
    return {"kind": kind, "suggestions": sugg, "note": note}


def _set_cell_text(cell, text):
    ps = cell.paragraphs
    tpledit._edit_text(ps[0], str(text))
    for p in ps[1:]:
        if p.text.strip():
            tpledit._set_text(p, "")


def _apply_goods_docx(doc, s):
    from docx.table import Table
    tb = None
    for bi, el in enumerate(doc.element.body.iterchildren()):
        if bi == s["t"]:
            tb = Table(el, doc)
    if tb is None:
        return
    rows_idx = list(s.get("data_rows") or [])
    need = len(s["rows"])
    # не хватает строк — копируем последнюю строку данных (или шапку, если данных нет)
    tmpl_i = rows_idx[-1] if rows_idx else s["header"]
    from docx.table import _Row
    while len(rows_idx) < need:
        at = rows_idx[-1] if rows_idx else tmpl_i
        src = tb.rows[at]._tr
        new = copy.deepcopy(src)
        src.addnext(new)
        for c in _Row(new, tb).cells:          # новая строка — пустая, без старых значений
            for p in c.paragraphs:
                tpledit._set_text(p, "")
        rows_idx.append(at + 1)
    # лишние старые строки — убираем
    for ri in sorted(rows_idx[need:], reverse=True):
        tr = tb.rows[ri]._tr
        tr.getparent().remove(tr)
    rows_idx = rows_idx[:need]
    for k, ri in enumerate(rows_idx):
        row = tb.rows[ri]
        cells = row.cells
        for col, ci in s["cols"].items():
            if ci < len(cells) and col in s["rows"][k]:
                _set_cell_text(cells[ci], s["rows"][k][col])
    # строка «Итого»
    for row in tb.rows:
        tx = [c.text for c in row.cells]
        if any(TOTAL_ROW.search(x) for x in tx) and "sum" in s["cols"] and s["cols"]["sum"] < len(row.cells):
            _set_cell_text(row.cells[s["cols"]["sum"]], s["total"])


def apply(src, dst, accepted):
    """accepted — список предложений (с правками пользователя в new / rows)."""
    import shutil
    shutil.copyfile(src, dst)
    if dst.lower().endswith((".xlsx", ".xlsm")):
        cells = []
        for s in accepted:
            if s.get("type") == "cells":
                cs = s["cells"]
                if len(cs) == 1 and s.get("new") is not None:
                    cs = [dict(cs[0], v=s["new"])]
                cells += cs
        return tpledit.xlsx_save(dst, cells)
    import docx
    doc = docx.Document(dst)
    by = {bid: p for bid, p, w in tpledit._blocks(doc)}
    n = 0
    for s in accepted:                    # сначала текст (id абзацев ещё старые), потом строки таблицы
        if s.get("type") == "text" and s["id"] in by:
            tpledit._edit_text(by[s["id"]], str(s.get("new", "")))
            n += 1
    for s in accepted:
        if s.get("type") == "goods":
            _apply_goods_docx(doc, s)
            n += 1
    doc.save(dst)
    return n


# ------------------------------------------------------------------ образец (шаблон с метками)
SKIP_MARKS = {"Дата", "Год", "ДатаПисьма", "ДатаПрописью", "СрокПоставки", "Основание", "ПодписантДолжность", "Должность",
              "Сумма", "СуммаПрописью", "ЦенаПредложения", "ЦенаПрописью", "ЦенаЧислом", "ПланСумма", "Гарантия"}


def make_template(src, dst, ctx):
    """Свои данные в заполненном документе → метки {{…}}: такой документ программа потом заполнит сама."""
    import shutil
    shutil.copyfile(src, dst)
    pairs = []
    for k, v in ctx.items():
        v = (v or "").strip()
        if k in SKIP_MARKS or len(v) < 4 or v.isdigit() and len(v) < 6:
            continue
        pairs.append((v, "{{" + k + "}}"))
    seen, uniq = set(), []
    for v, mk in sorted(pairs, key=lambda x: -len(x[0])):
        if v not in seen:
            seen.add(v)
            uniq.append((v, mk))
    if not uniq:
        return 0, []
    rx = re.compile("|".join(re.escape(v) for v, _ in uniq))
    rep0 = dict(uniq)
    hit = []

    class _Rep(dict):
        def __getitem__(self, k):
            mk = rep0[k]
            if mk not in hit:
                hit.append(mk)
            return mk
    rep = _Rep()
    if dst.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(dst)
        n = 0
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and rx.search(c.value):
                        c.value = rx.sub(lambda m: rep[m.group(0)], c.value)
                        n += 1
        wb.save(dst)
    else:
        import docx
        doc = docx.Document(dst)
        n = 0
        for bid, p, w in tpledit._blocks(doc):
            t = p.text
            if rx.search(t):
                tpledit._edit_text(p, rx.sub(lambda m: rep[m.group(0)], t))
                n += 1
        for sec in doc.sections:
            for part in (sec.header, sec.footer):
                for p in part.paragraphs:
                    if rx.search(p.text):
                        tpledit._edit_text(p, rx.sub(lambda m: rep[m.group(0)], p.text))
                        n += 1
        doc.save(dst)
    return n, hit
