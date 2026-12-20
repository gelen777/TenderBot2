"""Мои товары: чтение прайсов (Excel, Word, CSV, строки счёта), обновление цен, ручной ввод, подбор к позициям тендера."""
import os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import mygoods as G  # noqa: E402

D = tempfile.mkdtemp(prefix="tb_goods_")
G.PATH, G.PICKS = os.path.join(D, "mygoods.json"), os.path.join(D, "picks.json")
F = os.path.join(D, "Мои прайсы")
os.makedirs(F)

# Excel: шапка не в первой строке, столбцы в своём порядке
import openpyxl  # noqa: E402
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["ОсОО «Бишкек Канц» — прайс-лист на 20.12.2026"])
ws.append([])
ws.append(["№", "Наименование товара", "Характеристики", "Ед. изм.", "Цена закупки, сом", "Остаток"])
ws.append([1, "Бумага SvetoCopy A4", "A4, 80 г/м², 500 л, белизна 146%", "пачка", 330, 400])
ws.append([2, "Бумага Снегурочка A4", "A4, 65 г/м2, 500 листов", "пачка", "290,50", 60])
ws.append([3, "Ручка шариковая Erich Krause R-301 синяя", "0,7 мм", "шт", 11, 3000])
ws.append(["", "Итого", "", "", "", ""])
wb.save(os.path.join(F, "Прайс БишкекКанц декабрь.xlsx"))

# Word: таблица КП (цена и сумма)
from docx import Document  # noqa: E402
doc = Document()
doc.add_paragraph("Коммерческое предложение. Поставщик: ОсОО «Опт-Маркет»")
t = doc.add_table(rows=3, cols=5)
for r, row in enumerate([["Наименование", "Ед.", "Кол-во", "Цена", "Сумма"],
                         ["Папка-скоросшиватель картонная A4", "шт", "2000", "9", "18000"],
                         ["Ручка BIC Cristal синяя 1,0 мм", "шт", "1200", "14", "16800"]]):
    for c, v in enumerate(row):
        t.cell(r, c).text = v
doc.save(os.path.join(F, "КП Опт-Маркет.docx"))

# CSV с ; и запятой в цене
open(os.path.join(F, "склад.csv"), "w", encoding="cp1251").write("Товар;Марка;Ед;Цена;Страна\nСтеплер №24/6;Kangaro;шт;210,00;Индия\n")

rep = G.scan_folder(F)
by = {r["file"]: r for r in rep}
assert by["Прайс БишкекКанц декабрь.xlsx"]["n"] == 3 and by["Прайс БишкекКанц декабрь.xlsx"]["kind"] == "прайс", rep
assert by["КП Опт-Маркет.docx"]["n"] == 2 and by["КП Опт-Маркет.docx"]["kind"] == "коммерческое предложение", rep
assert by["склад.csv"]["n"] == 1, rep
L = G.listing()
assert L["total"] == 6, L["total"]
paper = next(x for x in L["items"] if "Снегурочка" in x["name"])
assert paper["cost"] == 290.5 and paper["unit"] == "пачка" and paper["stock"] == 60 and "Бишкек Канц" in paper["supplier"], paper
folder = next(x for x in L["items"] if "Папка" in x["name"])
assert folder["cost"] == 9 and "Опт-Маркет" in folder["supplier"], folder
st = next(x for x in L["items"] if "Степлер" in x["name"])
assert st["brand"] == "Kangaro" and st["country"] == "Индия" and st["cost"] == 210
assert G.scan_folder(F) == []                       # без изменений — не перечитывает

# новый прайс того же файла: цена изменилась, один товар убран
ws.delete_rows(5)
ws["E4"] = 345
wb.save(os.path.join(F, "Прайс БишкекКанц декабрь.xlsx"))
os.utime(os.path.join(F, "Прайс БишкекКанц декабрь.xlsx"), (1, 2))
r = G.scan_folder(F)[0]
assert r["updated"] == 1 and r["removed"] == 1 and r["added"] == 0, r
sv = next(x for x in G.load()["items"] if "SvetoCopy" in x["name"])
assert sv["cost"] == 345 and sv["prev"] == 330

# строки счёта без таблицы
items = G._lines_items("Счёт № 15\n1. Бумага А4 Ballet 80 г/м2 пачка 10 375,00 3 750,00\n2 Скотч прозрачный 48 мм шт 5 45 225\nИтого 3 975,00", "ИП Тест")
assert [(i["name"][:12], i["cost"], i["stock"]) for i in items] == [("Бумага А4 Ba", 375.0, 10.0), ("Скотч прозра", 45.0, 5.0)], items

# ручной ввод, правка, удаление
m = G.put_item({"name": "Маркер текстовыделитель жёлтый", "unit": "шт", "cost": "38", "supplier": "сам"})
assert m and m["manual"] and m["unit"] == "шт"
m2 = G.put_item({**m, "cost": 40})
assert m2["cost"] == 40 and m2["prev"] == 38
assert G.put_item({"name": "", "cost": 5}) is None
G.delete([m["id"]])
assert not any(x["id"] == m["id"] for x in G.load()["items"])

# подбор: бумага 80 г/м² → SvetoCopy впереди, требования отмечены
res = G.match([{"name": "Бумага офисная А4, плотность 80 г/м², 500 листов, белизна не менее 146%", "unit": "пачка", "qty": 100},
               {"name": "Ручка шариковая синяя, толщина линии 0,7 мм", "unit": "шт", "qty": 500},
               {"name": "Калькулятор настольный 12 разрядов", "unit": "шт", "qty": 3}])
p0, p1, p2 = res["positions"]
assert p0["cands"][0]["name"] == "Бумага SvetoCopy A4", p0["cands"]
chk = dict((a, s) for a, s in p0["cands"][0]["checks"])
assert chk["A4"] == "y" and chk["80 г/м²"] == "y" and chk["146 %"] == "y" and chk["500 л"] == "y", chk
assert p1["cands"][0]["name"].startswith("Ручка шариковая Erich") and p1["cands"][0]["score"] >= 70 and p1["cands"][1]["checks"][0] == ["0,7 мм", "n"], p1["cands"]
assert not p2["cands"]

# забыть файл: товары убраны, файл не читается, пока не заменят
G.forget_file("склад.csv")
assert not any("Степлер" in x["name"] for x in G.load()["items"]) and G.scan_folder(F) == []
assert "Товар;Марка" in G.csv_text()
G.set_settings({"mm": "12", "ex": 5})
assert G.load()["settings"]["mm"] == 12
G.picks_put("t1", {"0": {"id": "x", "price": 400}})
assert G.picks_get("t1")["0"]["price"] == 400
print("OK test_mygoods")
