"""Редактор шаблонов прямо в программе: посмотреть документ, поправить или добавить текст и метки.

Word (.docx): документ разбирается на абзацы — по порядку, вместе с ячейками таблиц.
Правка меняет только текст абзаца: оформление берётся от его начала (шрифт, размер, жирность,
выравнивание), поэтому печати, подписи, картинки, колонтитулы и остальные абзацы не трогаются.
Excel (.xlsx): значения ячеек на листах.
Перед каждым сохранением прежняя версия кладётся в папку .история — её можно вернуть.
"""
from __future__ import annotations

import copy
import html
import os
import shutil
import time

HIST = ".история"
KEEP = 20          # сколько прежних версий хранить на один шаблон


# ------------------------------------------------------------------ Word
def _blocks(doc):
    """Абзацы документа по порядку: (id, абзац, где). Таблицы — по ячейкам (объединённые — один раз)."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    out = []
    body = doc.element.body
    for bi, el in enumerate(body.iterchildren()):
        tag = el.tag.split("}")[-1]
        if tag == "p":
            out.append((f"p{bi}", Paragraph(el, doc), None))
        elif tag == "tbl":
            t = Table(el, doc)
            seen = set()
            for ri, row in enumerate(t.rows):
                for ci, cell in enumerate(row.cells):
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    for pi, p in enumerate(cell.paragraphs):
                        out.append((f"t{bi}_{ri}_{ci}_{pi}", p, {"t": bi, "r": ri, "c": ci, "first": pi == 0}))
    return out


def _style(p):
    st = {}
    try:
        name = (p.style.name or "") if p.style is not None else ""
        if name.lower().startswith(("heading", "заголовок", "title")):
            st["h"] = True
    except Exception:
        pass
    al = p.alignment
    if al is not None:
        st["align"] = {1: "center", 2: "right", 3: "justify"}.get(int(al), "")
    runs = [r for r in p.runs if r.text.strip()]
    if runs and all(r.bold for r in runs):
        st["b"] = True
    if runs and runs[0].font.size:
        st["size"] = round(runs[0].font.size.pt, 1)
    if any(r.element.xpath(".//*[local-name()='drawing' or local-name()='pict']") for r in p.runs):
        st["img"] = True
    if len({(r.bold, r.italic, r.underline) for r in runs}) > 1:
        st["mixed"] = True      # в абзаце разное оформление — после правки станет как его начало
    return st


def docx_read(path):
    import docx
    d = docx.Document(path)
    out = []
    for bid, p, where in _blocks(d):
        out.append({"id": bid, "text": p.text, "st": _style(p), "cell": where})
    return {"kind": "docx", "blocks": out}


def _text_runs(p):
    return [r for r in p.runs if not r.element.xpath(".//*[local-name()='drawing' or local-name()='pict']")]


def _set_text(p, text, last=False):
    """Весь текст абзаца — в одном фрагменте (первом или последнем). Картинки в абзаце сохраняются."""
    runs = _text_runs(p)
    if runs:
        keep = runs[-1] if last else runs[0]
        keep.text = text             # python-docx сам превращает \n в перенос строки, \t — в табуляцию
        for r in runs:
            if r is not keep:
                r._r.getparent().remove(r._r)
    else:
        p.add_run(text)


def _edit_text(p, new):
    """Правка с сохранением оформления: меняются только изменённые символы, остальное (жирное слово,
    подчёркивание, другой шрифт) остаётся как было."""
    import difflib
    runs = _text_runs(p)
    texts = [r.text for r in runs]
    old = "".join(texts)
    if not runs or old != p.text:          # гиперссылки/поля внутри — по-простому
        _set_text(p, new)
        return
    owner = [i for i, t in enumerate(texts) for _ in t]
    out = [""] * len(runs)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            for k in range(i1, i2):
                out[owner[k]] += old[k]
        elif op in ("replace", "insert"):
            if op == "replace":
                tgt = owner[i1]
            else:                          # вставка — к предыдущему фрагменту (дописали в конец слова/строки)
                tgt = owner[i1 - 1] if i1 > 0 else 0
            out[tgt] += new[j1:j2]
    for r, t, was in zip(runs, out, texts):
        if t != was:
            r.text = t
    for r, t, was in zip(runs, out, texts):
        if was and not t and len(r._r) <= 2:   # опустевший фрагмент без другого содержимого — убираем
            r._r.getparent().remove(r._r)


def docx_save(path, changes, inserts, deletes):
    """changes: [{id,text}], inserts: [{after,text}], deletes: [id]."""
    import docx
    d = docx.Document(path)
    by = {bid: (p, where) for bid, p, where in _blocks(d)}
    n = 0
    for c in changes or []:
        if c.get("id") in by:
            _edit_text(by[c["id"]][0], str(c.get("text", "")))
            n += 1
    from docx.text.paragraph import Paragraph
    for ins in inserts or []:       # новые абзацы подряд после указанного — с оформлением соседнего
        ref = by.get(ins.get("after"))
        if not ref:
            continue
        p = ref[0]
        last = p._p
        texts = ins.get("texts") if isinstance(ins.get("texts"), list) else [ins.get("text", "")]
        for text in texts:
            new = copy.deepcopy(p._p)
            for el in new.xpath(".//*[local-name()='drawing' or local-name()='pict']"):
                el.getparent().remove(el)
            last.addnext(new)
            _set_text(Paragraph(new, p._parent), str(text), last=True)   # оформление — как у конца соседнего абзаца
            last = new
            n += 1
    for bid in deletes or []:
        ref = by.get(bid)
        if not ref:
            continue
        p, where = ref
        if where:                    # в ячейке должен остаться хотя бы один абзац
            cell_ps = p._p.getparent().findall(p._p.tag)
            if len(cell_ps) <= 1:
                _set_text(p, "")
                n += 1
                continue
        p._p.getparent().remove(p._p)
        n += 1
    d.save(path)
    return n


# ------------------------------------------------------------------ Excel
def xlsx_read(path, max_rows=300, max_cols=30):
    import openpyxl
    from openpyxl.utils import get_column_letter
    wb = openpyxl.load_workbook(path)
    sheets = []
    for ws in wb.worksheets:
        rows = []
        mr, mc = min(ws.max_row, max_rows), min(ws.max_column, max_cols)
        merged_hidden = set()
        for rng in ws.merged_cells.ranges:
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    if (r, c) != (rng.min_row, rng.min_col):
                        merged_hidden.add((r, c))
        for r in range(1, mr + 1):
            row = []
            for c in range(1, mc + 1):
                v = ws.cell(r, c).value
                row.append(None if (r, c) in merged_hidden else ("" if v is None else str(v)))
            rows.append(row)
        sheets.append({"name": ws.title, "cols": [get_column_letter(c) for c in range(1, mc + 1)], "rows": rows,
                       "cut": ws.max_row > max_rows or ws.max_column > max_cols})
    return {"kind": "xlsx", "sheets": sheets}


def _val(s, old):
    """Текст остаётся текстом (ИНН, счета), число — числом, «=…» — формулой."""
    import re
    s = s.strip()
    if s == "":
        return None
    if s.startswith("="):
        return s
    if isinstance(old, (int, float)) and not isinstance(old, bool) or old is None:
        if re.fullmatch(r"-?\d{1,12}", s) and not (len(s.lstrip("-")) > 1 and s.lstrip("-").startswith("0")):
            return int(s)
        if re.fullmatch(r"-?\d{1,12}[.,]\d+", s):
            return float(s.replace(",", "."))
    return s


def xlsx_save(path, cells):
    """cells: [{sheet, r, c, v}] — r, c с 1. Числа остаются числами, «=…» — формулой."""
    import openpyxl
    wb = openpyxl.load_workbook(path)
    n = 0
    for x in cells or []:
        if x.get("sheet") not in wb.sheetnames:
            continue
        ws = wb[x["sheet"]]
        cell = ws.cell(int(x["r"]), int(x["c"]))
        v = _val(str(x.get("v", "")), cell.value)
        cell.value = v
        n += 1
    wb.save(path)
    return n


# ------------------------------------------------------------------ версии
def backup(path):
    d = os.path.join(os.path.dirname(path), HIST)
    os.makedirs(d, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(path))
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    dst = os.path.join(d, f"{base}__{stamp}{ext}")
    n = 2
    while os.path.exists(dst):        # две версии в одну секунду — не затираем
        dst = os.path.join(d, f"{base}__{stamp}-{n}{ext}")
        n += 1
    shutil.copy2(path, dst)
    olds = sorted(f for f in os.listdir(d) if f.startswith(base + "__") and f.endswith(ext))
    for f in olds[:-KEEP]:
        try:
            os.remove(os.path.join(d, f))
        except OSError:
            pass
    return dst


def versions(path):
    d = os.path.join(os.path.dirname(path), HIST)
    base, ext = os.path.splitext(os.path.basename(path))
    if not os.path.isdir(d):
        return []
    out = []
    for f in sorted(os.listdir(d), key=lambda x: os.path.getmtime(os.path.join(d, x)), reverse=True):
        if f.startswith(base + "__") and f.endswith(ext):
            stamp = f[len(base) + 2:-len(ext)]
            try:
                t = time.strptime(stamp[:19], "%Y-%m-%d_%H-%M-%S")
                label = time.strftime("%d.%m.%Y %H:%M:%S", t)
            except ValueError:
                label = stamp
            out.append({"file": f, "label": label})
    return out


def restore(path, vfile):
    src = os.path.join(os.path.dirname(path), HIST, os.path.basename(vfile))
    if not os.path.isfile(src):
        raise FileNotFoundError("Такой версии нет")
    with open(src, "rb") as f:
        data = f.read()
    backup(path)                       # текущая версия тоже остаётся в списке
    with open(path, "wb") as f:
        f.write(data)


# ------------------------------------------------------------------ просмотр
def preview_html(data, marks=None):
    """Простой вид документа в окне (работает и на телефоне, без Word)."""
    marks = marks or {}

    def esc_m(t):
        s = html.escape(t)
        import re
        return re.sub(r"\{\{\s*([^{}]+?)\s*\}\}", lambda m: f'<span class="mk" title="{html.escape(marks.get(m.group(1), ""))}">'
                      f'{{{{{m.group(1)}}}}}</span>', s).replace("\n", "<br>")
    out = []
    if data["kind"] == "docx":
        cur_t, row = None, None
        rows = {}
        order = []
        for b in data["blocks"]:
            if b["cell"]:
                t = b["cell"]["t"]
                if t not in rows:
                    rows[t] = {}
                    order.append(("t", t))
                rows[t].setdefault(b["cell"]["r"], {}).setdefault(b["cell"]["c"], []).append(b)
            else:
                order.append(("p", b))
        for kind, x in order:
            if kind == "p":
                st = x["st"]
                style = f'text-align:{st.get("align") or "left"};' + ("font-weight:700;" if st.get("b") or st.get("h") else "")
                out.append(f'<p style="{style}">{esc_m(x["text"]) or "&nbsp;"}{" 🖼" if st.get("img") else ""}</p>')
            else:
                out.append('<table>')
                for r in sorted(rows[x]):
                    out.append("<tr>" + "".join(
                        "<td>" + "<br>".join(esc_m(b["text"]) for b in rows[x][r][c]) + "</td>" for c in sorted(rows[x][r])) + "</tr>")
                out.append("</table>")
    else:
        for sh in data["sheets"]:
            out.append(f"<h4>{html.escape(sh['name'])}</h4><table>")
            for row in sh["rows"]:
                if not any(v for v in row if v):
                    continue
                out.append("<tr>" + "".join("" if v is None else f"<td>{esc_m(v)}</td>" for v in row) + "</tr>")
            out.append("</table>")
    return "\n".join(out)
