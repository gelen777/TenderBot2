"""Точечная замена текста в Word/Excel без потери оформления.

Word: замена работает поверх «кусочков» текста (runs) — жирность, шрифт, отступы,
печати и подписи (плавающие картинки) остаются как были.
Excel: правим XML ячеек напрямую — картинки, объединённые ячейки и масштаб печати
не трогаются (обычное пересохранение через библиотеку их портит).
"""
from __future__ import annotations

import re
import shutil
import zipfile
from xml.sax.saxutils import escape

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

PH = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


# ---------------------------------------------------------------- Word
def replace_in_paragraph(par, pattern, repl) -> int:
    """pattern — regex; repl(match) -> str. Заменяет даже если текст разбит на несколько runs."""
    runs = par.runs
    if not runs:
        return 0
    texts = [r.text for r in runs]
    full = "".join(texts)
    matches = list(re.finditer(pattern, full))
    if not matches:
        return 0
    # границы runs
    bounds, pos = [], 0
    for t in texts:
        bounds.append((pos, pos + len(t)))
        pos += len(t)
    for m in reversed(matches):
        s, e = m.start(), m.end()
        new = repl(m)
        first = next(i for i, (a, b) in enumerate(bounds) if a <= s < b or (a == b == s))
        last = next(i for i, (a, b) in enumerate(bounds) if a < e <= b) if e > s else first
        a0 = bounds[first][0]
        al = bounds[last][0]
        if first == last:
            t = texts[first]
            texts[first] = t[: s - a0] + new + t[e - a0:]
        else:
            texts[first] = texts[first][: s - a0] + new
            for i in range(first + 1, last):
                texts[i] = ""
            texts[last] = texts[last][e - al:]
        # пересчитать границы
        bounds, pos = [], 0
        for t in texts:
            bounds.append((pos, pos + len(t)))
            pos += len(t)
    for r, t in zip(runs, texts):
        if r.text != t:
            r.text = t
    return len(matches)


def _all_paragraphs(doc):
    parts = [doc.element.body]
    for s in doc.sections:
        for hf in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
            try:
                parts.append(hf._element)
            except Exception:
                pass
    seen, out = set(), []
    for part in parts:
        for p in list(part.iter(qn("w:p"))):  # включая таблицы и надписи (text box)
            if id(p) not in seen:
                seen.add(id(p))
                out.append(Paragraph(p, None))
    return out


def docx_replace(src, dst, pairs):
    """pairs: список (regex, функция/строка). Возвращает число замен."""
    d = Document(src)
    n = 0
    for par in _all_paragraphs(d):
        for pat, rep in pairs:
            fn = rep if callable(rep) else (lambda m, r=rep: r)
            n += replace_in_paragraph(par, pat, fn)
    d.save(dst)
    return n


def docx_fill(src, dst, values: dict, next_value=None):
    """Заполняет {{метки}}. next_value(key) — для счётчиков (например исходящий номер)."""
    cache = {}

    def get(m):
        k = m.group(1)
        if k in values:
            return str(values[k])
        if next_value is not None:
            if k not in cache:
                v = next_value(k)
                if v is None:
                    return m.group(0)
                cache[k] = v
            return cache[k]
        return m.group(0)
    return docx_replace(src, dst, [(PH, get)])


def docx_placeholders(path) -> set:
    d = Document(path)
    out = set()
    for par in _all_paragraphs(d):
        out.update(PH.findall("".join(r.text for r in par.runs)))
    return out


# ---------------------------------------------------------------- Excel
def _si_text(si_xml: str) -> str:
    return "".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", si_xml, re.S))


def _unescape(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def xlsx_fill(src, dst, values: dict, numeric_keys=(), next_value=None):
    """Заменяет {{метки}} в общих строках Excel. Ячейка, где стоит только числовая метка,
    становится числом (чтобы формулы и формат «90 000,00» работали)."""
    tmp = dst + ".tmp"
    cache = {}

    def val(k):
        if k in values:
            return values[k]
        if next_value is not None:
            if k not in cache:
                cache[k] = next_value(k)
            return cache[k]
        return None

    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        names = zin.namelist()
        ss = zin.read("xl/sharedStrings.xml").decode("utf-8") if "xl/sharedStrings.xml" in names else None
        numeric_idx = {}
        if ss is not None:
            sis = re.findall(r"<si>.*?</si>|<si/>", ss, re.S)
            new_sis = []
            for idx, si in enumerate(sis):
                text = _unescape(_si_text(si))
                if "{{" not in text:
                    new_sis.append(si)
                    continue
                only = PH.fullmatch(text.strip())
                if only and only.group(1) in numeric_keys:
                    v = val(only.group(1))
                    try:
                        numeric_idx[idx] = float(str(v).replace(" ", "").replace(" ", "").replace(",", "."))
                    except (TypeError, ValueError):
                        pass

                def rep(m):
                    v = val(m.group(1))
                    return m.group(0) if v is None else str(v)
                new_text = PH.sub(rep, text)
                rpr = re.search(r"<rPr>.*?</rPr>", si, re.S)
                if rpr:
                    new_sis.append(f'<si><r>{rpr.group(0)}<t xml:space="preserve">{escape(new_text)}</t></r></si>')
                else:
                    new_sis.append(f'<si><t xml:space="preserve">{escape(new_text)}</t></si>')
            it = iter(new_sis)
            ss = re.sub(r"<si>.*?</si>|<si/>", lambda m: next(it), ss, flags=re.S)
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/sharedStrings.xml" and ss is not None:
                data = ss.encode("utf-8")
            elif item.filename.startswith("xl/worksheets/sheet") and numeric_idx:
                xml = data.decode("utf-8")

                def cell(m):
                    attrs, idx = m.group(1), int(m.group(2))
                    if idx in numeric_idx:
                        attrs = re.sub(r'\s+t="s"', "", attrs)
                        n = numeric_idx[idx]
                        return f"<c{attrs}><v>{int(n) if n == int(n) else n}</v></c>"
                    return m.group(0)
                xml = re.sub(r'<c(\s[^>]*t="s"[^>]*)><v>(\d+)</v></c>', cell, xml)
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(tmp, dst)


def xlsx_set_cells(src, dst, cells: dict, sheet="xl/worksheets/sheet1.xml"):
    """Записывает в ячейки текст (как общую строку), не трогая остальное. cells: {"A13": "{{Заказчик}}"}"""
    tmp = dst + ".tmp"
    with zipfile.ZipFile(src) as zin:
        ss = zin.read("xl/sharedStrings.xml").decode("utf-8")
        xml = zin.read(sheet).decode("utf-8")
        base = len(re.findall(r"<si>.*?</si>|<si/>", ss, re.S))
        add = []
        for i, (ref, text) in enumerate(cells.items()):
            idx = base + i
            add.append(f'<si><t xml:space="preserve">{escape(text)}</t></si>')
            pat = re.compile(r'<c r="%s"([^>]*?)(/>|>.*?</c>)' % ref, re.S)
            m = pat.search(xml)
            if not m:
                raise ValueError(f"ячейка {ref} не найдена")
            attrs = re.sub(r'\s+t="[^"]*"', "", m.group(1))
            xml = xml[:m.start()] + f'<c r="{ref}"{attrs} t="s"><v>{idx}</v></c>' + xml[m.end():]
        ss = ss.replace("</sst>", "".join(add) + "</sst>")
        total = base + len(add)
        ss = re.sub(r'uniqueCount="\d+"', f'uniqueCount="{total}"', ss, count=1)
        ss = re.sub(r'(<sst[^>]*?)\scount="\d+"', lambda m: f'{m.group(1)} count="{total}"', ss, count=1)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "xl/sharedStrings.xml":
                    data = ss.encode("utf-8")
                elif item.filename == sheet:
                    data = xml.encode("utf-8")
                zout.writestr(item, data)
    shutil.move(tmp, dst)


def xlsx_placeholders(path) -> set:
    with zipfile.ZipFile(path) as z:
        if "xl/sharedStrings.xml" not in z.namelist():
            return set()
        return set(PH.findall(_unescape(z.read("xl/sharedStrings.xml").decode("utf-8"))))


# ================================================================ таблицы товаров
# В шаблоне одна строка-образец с метками {{т.№}} {{т.Наименование}} {{т.Ед}} {{т.Кол}} {{т.Цена}} {{т.Сумма}}.
# Программа размножает её по числу позиций, сдвигает всё, что ниже, и растягивает формулы итогов.
ITEM = re.compile(r"\{\{\s*т\.([^{}]+?)\s*\}\}")


def _item_value(it, key, i):
    key = key.strip()
    if key == "№":
        return i
    if key == "Наименование":
        return it.get("name", "")
    if key == "Ед":
        return it.get("unit", "")
    if key == "Кол":
        return it.get("qty", "")
    if key == "Цена":
        return it.get("price", "")
    if key == "Сумма":
        return round(float(it.get("qty") or 0) * float(it.get("price") or 0), 2)
    return ""


def _fmt_num(v):
    if isinstance(v, float):
        if v == int(v):
            return f"{int(v):,}".replace(",", " ")
        return f"{v:,.2f}".replace(",", " ").replace(".", ",")
    if isinstance(v, int):
        return f"{v:,}".replace(",", " ")
    return str(v)


def docx_fill_items(doc, items):
    import copy
    for tbl in doc.tables:
        for row in list(tbl.rows):
            if "{{т." not in "".join(c.text for c in row.cells):
                continue
            tr = row._tr
            anchor = tr
            for i, it in enumerate(items, 1):
                new = copy.deepcopy(tr)
                anchor.addnext(new)
                anchor = new
                for p in new.iter(qn("w:p")):
                    par = Paragraph(p, None)
                    replace_in_paragraph(par, ITEM, lambda m, it=it, i=i: _fmt_num(_item_value(it, m.group(1), i)))
            tr.getparent().remove(tr)
            break


def docx_fill_full(src, dst, values, items=None, next_value=None):
    d = Document(src)
    if items is not None:
        docx_fill_items(d, items)
    cache = {}

    def get(m):
        k = m.group(1)
        if k in values:
            return str(values[k])
        if next_value is not None:
            if k not in cache:
                v = next_value(k)
                if v is None:
                    return m.group(0)
                cache[k] = v
            return cache[k]
        return m.group(0)
    for par in _all_paragraphs(d):
        replace_in_paragraph(par, PH, get)
    d.save(dst)


_REF = re.compile(r"(?<![A-Za-z_!'\"])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(])")


def _shift_formula(f, after_row, delta, tpl_row, last_row):
    """Сдвигает ссылки на строки ниже after_row на delta; затем диапазоны X{tpl}:X{tpl} растягивает до last_row."""
    def rep(m):
        r = int(m.group(4))
        if r > after_row:
            r += delta
        return f"{m.group(1)}{m.group(2)}{m.group(3)}{r}"
    parts = re.split(r'("[^"]*")', f)
    f = "".join(p if p.startswith('"') else _REF.sub(rep, p) for p in parts)
    if tpl_row > 0 and last_row > tpl_row:
        f = re.sub(r"(\$?[A-Z]{1,3}\$?)%d:(\$?[A-Z]{1,3}\$?)%d(?!\d)" % (tpl_row, tpl_row),
                   lambda m: f"{m.group(1)}{tpl_row}:{m.group(2)}{last_row}", f)
    return f


def xlsx_fill_items_openpyxl(src, dst, values, items, numeric_keys=(), next_value=None):
    """Для книг без картинок: размножает строку товаров на каждом листе и заполняет метки."""
    import copy
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    wb = load_workbook(src)
    cache = {}

    def val(k):
        if k in values:
            return values[k]
        if next_value is not None:
            if k not in cache:
                cache[k] = next_value(k)
            return cache[k]
        return None

    for ws in wb.worksheets:
        tpl_rows = sorted({c.row for row in ws.iter_rows() for c in row
                           if isinstance(c.value, str) and "{{т." in c.value}, reverse=True)
        for tpl in tpl_rows:
            n = max(1, len(items))
            delta = n - 1
            max_col = ws.max_column
            tpl_cells = {c: ws.cell(tpl, c) for c in range(1, max_col + 1)}
            col_of = {}
            for c, cell in tpl_cells.items():
                if isinstance(cell.value, str):
                    m = ITEM.search(cell.value)
                    if m:
                        col_of[m.group(1).strip()] = c
            tpl_merges = [mr for mr in ws.merged_cells.ranges if mr.min_row == tpl == mr.max_row]
            if delta:
                below = [mr for mr in list(ws.merged_cells.ranges) if mr.min_row > tpl]
                coords = [(mr.min_row, mr.min_col, mr.max_row, mr.max_col) for mr in below]
                for mr in below:
                    ws.unmerge_cells(str(mr))
                heights = {r: ws.row_dimensions[r].height for r in range(tpl + 1, ws.max_row + 1)}
                ws.insert_rows(tpl + 1, delta)
                for r in sorted(heights, reverse=True):
                    ws.row_dimensions[r + delta].height = heights[r]
                for (r1, c1, r2, c2) in coords:
                    ws.merge_cells(start_row=r1 + delta, start_column=c1, end_row=r2 + delta, end_column=c2)
                for r in range(tpl + 1 + delta, ws.max_row + 1):
                    for c in range(1, ws.max_column + 1):
                        cell = ws.cell(r, c)
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            cell.value = _shift_formula(cell.value, tpl, delta, tpl, tpl + delta)
            tpl_vals = {c: cell.value for c, cell in tpl_cells.items()}
            tpl_styles = {c: copy.copy(cell._style) for c, cell in tpl_cells.items()}
            for i in range(n):
                r = tpl + i
                it = items[i] if i < len(items) else {}
                if i:
                    ws.row_dimensions[r].height = ws.row_dimensions[tpl].height
                    for c in tpl_cells:
                        ws.cell(r, c)._style = copy.copy(tpl_styles[c])
                    for mr in tpl_merges:
                        ws.merge_cells(start_row=r, start_column=mr.min_col, end_row=r, end_column=mr.max_col)
                for c, v in tpl_vals.items():
                    dc = ws.cell(r, c)
                    if not isinstance(v, str):
                        dc.value = v
                        continue
                    m = ITEM.fullmatch(v.strip())
                    if m:
                        key = m.group(1).strip()
                        if key == "Сумма" and "Кол" in col_of and "Цена" in col_of:
                            dc.value = f"={get_column_letter(col_of['Цена'])}{r}*{get_column_letter(col_of['Кол'])}{r}"
                        else:
                            x = _item_value(it, key, i + 1) if it else ""
                            if key in ("Кол", "Цена") and x != "":
                                try:
                                    x = float(x)
                                    x = int(x) if x == int(x) else x
                                except ValueError:
                                    pass
                            dc.value = x
                    elif "{{т." in v:
                        dc.value = ITEM.sub(lambda mm: str(_item_value(it, mm.group(1), i + 1)), v)
                    elif v.startswith("=") and i:
                        dc.value = re.sub(r"([A-Z]{1,3})%d(?!\d)" % tpl, lambda mm: f"{mm.group(1)}{r}", v)
                    else:
                        dc.value = v
        # обычные метки
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and "{{" in v:
                    only = PH.fullmatch(v.strip())
                    if only and only.group(1) in numeric_keys:
                        x = val(only.group(1))
                        try:
                            cell.value = float(x)
                            continue
                        except (TypeError, ValueError):
                            pass
                    cell.value = PH.sub(lambda m: (lambda x: m.group(0) if x is None else str(x))(val(m.group(1))), v)
    wb.save(dst)
