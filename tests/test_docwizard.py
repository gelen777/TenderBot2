"""Мастер документов: python tests/test_docwizard.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import docx  # noqa: E402
import docwizard as W  # noqa: E402

d = tempfile.mkdtemp()
src, out, tpl = (os.path.join(d, n) for n in ("f.docx", "o.docx", "t.docx"))
doc = docx.Document()
doc.add_paragraph("Наименование участника: ____________")
doc.add_paragraph("ИНН: __________")
t = doc.add_table(rows=2, cols=2); t.cell(0, 0).text = "Наименование банка"; t.cell(1, 0).text = "БИК"; t.cell(1, 1).text = "______"
doc.add_paragraph("«__» ________ 20__ г.")
doc.add_paragraph("Директор ________ / ________ /")
doc.add_paragraph("Общая сумма составляет 1 190 000 (Один миллион сто девяносто тысяч) сом.")
g = doc.add_table(rows=3, cols=5)
for i, h in enumerate(["№", "Наименование", "Кол-во", "Цена", "Сумма"]): g.cell(0, i).text = h
for i, v in enumerate(["1", "Этикетки", "350000", "3,4", "1 190 000"]): g.cell(1, i).text = v
g.cell(2, 1).text = "Итого"
doc.save(src)
c = {"company_name": "Ромашка", "legal_form": "ОсОО", "inn": "02206202610171", "director_name": "Иванов Иван Иванович",
     "bank_name": "Оптима Банк", "bank_bik": "109018"}
ctx, items, total = W.context({}, {}, c, [{"name": "Бумага", "qty": "100", "price": "450"}, {"name": "Ручки", "qty": "200", "price": "25,5"}])
r = W.analyze(src, ctx, items, total)
W.apply(src, out, r["suggestions"])
o = docx.Document(out)
txt = "\n".join(p.text for p in o.paragraphs)
cells = [[c.text for c in row.cells] for tb in o.tables for row in tb.rows]
assert "ОсОО «Ромашка»" in txt and "02206202610171" in txt and "/ Иванов И.И. /" in txt, txt
assert "50 100 (Пятьдесят тысяч сто) сом" in txt, txt
assert ["БИК", "109018"] in cells and ["Наименование банка", "Оптима Банк"] in cells, cells
assert ["2", "Ручки", "200", "25,50", "5 100"] in cells and ["", "Итого", "", "", "50 100"] in cells, cells
n, used = W.make_template(out, tpl, ctx)
assert "{{ИНН}}" in used and "{{ИНН}}" in "\n".join(p.text for p in docx.Document(tpl).paragraphs)
print("ГОТОВО: мастер документов")
