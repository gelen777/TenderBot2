"""«Рынок и точность»: сверка советуемой цены после вскрытия, отчёт по периодам, база цен."""
import os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import market  # noqa: E402

now = time.localtime()
d_open = time.strftime("%d.%m.%Y 10:00", now)                       # вскрытие сегодня
d_an = time.strftime("%d.%m.%Y 08:00", now)                         # анализ — раньше вскрытия
OOO = "Общество с ограниченной ответственностью"

rec = {"name": "Моторное масло и фильтры", "org": "Мэрия города Каракол", "number": "1", "deadline": d_open,
       "opening": {"date": d_open, "participants": [
           {"name": f'{OOO} "Авто-Ойл"', "lots": [{"lot": "L002-01", "lot_name": "Фильтры", "price": 95000}, {"lot": "L001-01", "lot_name": "Масло", "price": 450000}]},
           {"name": f'{OOO} "Лубритек" (123456789)', "lots": [{"lot": "L001-01", "lot_name": "Масло", "price": 470000}]},
           {"name": "ИП Асанов", "lots": [{"lot": "L002-01", "lot_name": "Фильтры", "price": 99000}]}]},
       "evaluation": {"lots": [
           {"lot": "L001-01", "name": "Масло", "plan": 500000, "price": 450000, "cancel": "",
            "winners": [{"name": f'{OOO} "Авто-Ойл"', "place": 1, "win": True, "mark": "Подтверждено"},
                        {"name": f'{OOO} "Лубритек"', "place": 2, "win": False, "mark": "Нет сертификата соответствия"}]},
           {"lot": "L002-01", "name": "Фильтры", "plan": 100000, "price": 95000, "cancel": "",
            "winners": [{"name": f'{OOO} "Авто-Ойл"', "place": 1, "win": True, "mark": "Подтверждено"}]}]}}
an = {"time": d_an, "lots": [{"name": "Фильтры", "plan": 100000, "advice": 97000},      # на 2,1% выше победителя — верно
                             {"name": "Масло", "plan": 500000, "advice": 440000}]}     # ниже победителя — выиграли бы

db = {}
assert market.ingest(db, "t1", rec, an, {"reg": "issyk", "city": "Каракол", "cats": ["Топливо и ГСМ"], "amount": 600000})
L = db["tenders"]["t1"]["lots"]
assert [x["lot"] for x in L] == ["L001-01", "L002-01"], "лоты по номеру"
assert L[0]["advice"] == 440000 and L[1]["advice"] == 97000, "советуемая цена сопоставлена по названию лота"
assert L[0]["verdict"]["ok"] and L[1]["verdict"]["ok"]
assert L[0]["winner"] == 'ОсОО "Авто-Ойл"'

S = market.summary(db)
A = S["acc"]
assert (A["n"], A["ok"], A["pct"]) == (2, 2, 100), A
m = A["periods"][0]
assert m["name"] == "Этот месяц" and (m["n"], m["ok"]) == (2, 2), m
assert m["som"] == round((10000 + 2000) / 2), m                 # в среднем на 6 000 сом от победителя
r = next(x for x in A["last"] if x["name"] == "Масло")
assert r["diff"] == -10000 and r["second"] == 470000 and r["spread"] == 20000 and r["spread_pct"] == 4.4, r

# участник с ИНН и без — один и тот же
names = {p["name"]: p for p in S["parts"]}
assert names['ОсОО "Авто-Ойл"']["win"] == 2 and names['ОсОО "Лубритек"']["n"] == 1
o = S["orgs"][0]
assert o["winners"][0]["c"] == 2 and o["lowest"] == 2 and any("сертификат" in w["text"] for w in o["why"]), o

# анализ после вскрытия — не в счёт
db2 = {}
market.ingest(db2, "t2", rec, dict(an, time=time.strftime("%d.%m.%Y 12:00", now)), {})
A2 = market.summary(db2)["acc"]
assert A2["n"] == 0 and len(A2["late"]) == 2

# промах
assert market.verdict(110000, 100000)["ok"] is False and market.verdict(103000, 100000)["ok"] is True
assert "можно было дороже" in market.verdict(80000, 100000)["text"]
# поиск цен по товару
P = market.summary(db, q="масло")["price"]
assert P["n"] >= 1 and P["lots"][0]["parts"][0]["price"] == 450000
assert "снижают" in market.hint(db, "Мэрия города Каракол", "Моторное масло")
print("ГОТОВО: рынок и точность")
