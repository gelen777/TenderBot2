"""База рынка по товарам: разбор ответа портала, цена за единицу, карточка товара, самопроверка, пометка в поиске, совет по лоту."""
import os, sys, tempfile, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import marketdb as M  # noqa: E402

OOO = "Общество с ограниченной ответственностью"


def sub(company, lot_total, qty=132, plan_unit=400.0, code="30197622-0", okgz="Бумага для печати", unit="пчк.", hidden=False, descr="Офисная бумага A4, 80 г", lot="Бумага А4"):
    return {"companyName": company, "companyInn": "123",
            "lots": [{"priceHidden": hidden, "totalAmount": lot_total,
                      "lotDetail": {"number": "L001-01", "name": lot,
                                    "products": [{"count": qty, "planningDetail": {"okgz": {"codeName": code, "name": okgz},
                                                                                   "measurementUnit": {"shortNameRU": unit},
                                                                                   "amount": qty, "priceForOneUnit": plan_unit,
                                                                                   "description": descr}}]}}]}


def ev(win, lose, note="Нет сертификата"):
    return {"evaluationDetails": [
        {"lotNumber": "L001-01", "companyName": win, "position": 1, "took": None, "amount": 52800, "submissionAmount": 43824},
        {"lotNumber": "L001-01", "companyName": lose, "position": 0, "note": note, "amount": 52800}]}


# ---- разбор
head = {"num": "1", "name": "Приобретение бумаги А4", "org": "Мэрия города Ош", "date": "2026-11-01", "st": "CONTRACT_SIGNED", "total": 52800}
rec = M.parse("t1", head, [sub("ИП Караев", 43824), sub(f'{OOO} "Канц"', 48180), sub("Скрытый", 1, hidden=True)],
              ev("ИП Караев", f'{OOO} "Канц"'), reg="osh")
assert rec["final"] == 1 and rec["lots"]["L001-01"]["plan"] == 52800, rec["lots"]
assert len(rec["items"]) == 1 and rec["items"][0]["qty"] == 132 and rec["items"][0]["share"] == 1.0
bids = {b["company"]: b for b in rec["bids"]}
assert set(bids) == {"ИП Караев", 'ОсОО "Канц"'}, bids            # скрытая цена в базу не идёт
assert bids["ИП Караев"]["win"] == 1 and bids['ОсОО "Канц"']["note"] == "Нет сертификата"

# ---- база: 6 тендеров бумаги + 1 угля, у бумаги цена победителя растёт
d = tempfile.mkdtemp()
c = M.connect(os.path.join(d, "market.db"))
M.store(c, rec)
for i, (win_unit, date) in enumerate([(330, "2026-07-01"), (335, "2026-08-01"), (340, "2026-09-01"), (345, "2026-10-01"), (350, "2026-12-01")]):
    h = dict(head, date=date, org=f"Школа №{i}")
    M.store(c, M.parse(f"p{i}", h, [sub("ИП Караев", win_unit * 132), sub(f'{OOO} "Канц"', 380 * 132)], ev("ИП Караев", f'{OOO} "Канц"'), "bish"))
coal = dict(head, name="Поставка угля", date="2026-10-10")
M.store(c, M.parse("c1", coal, [sub("ИП Уголь", 7400 * 50, qty=50, plan_unit=8000, code="09111100-1", okgz="Уголь", unit="т", descr="Уголь каменный", lot="Уголь")],
                   {"evaluationDetails": [{"lotNumber": "L001-01", "companyName": "ИП Уголь", "position": 1, "amount": 400000}]}, "naryn"))
c.commit()

r = M.products(c, "бумаги")
assert len(r["items"]) == 1, r
g = r["items"][0]
assert g["tenders"] == 6 and g["plan"] == 400 and g["unit"] == "пчк.", g
assert 330 <= g["win"] <= 345 and g["disc"] < 0 and g["lowest"] == 100, g
assert M.products(c, "угля")["items"][0]["name"] == "Уголь"           # «угля» находит «Уголь»
assert M.products(c, "уголь")["items"][0]["code"] == "09111100-1"
assert len(M.products(c, "")["items"]) == 2

P = M.product(c, g["key"])
assert [m["m"] for m in P["months"]][-1] == "2026-12" and P["winners"][0]["name"] == "ИП Караев" and P["winners"][0]["w"] == 6, P["winners"]
assert P["why"][0]["text"] == "Нет сертификата" and P["list"][0]["date"] == "2026-12-01", P["why"]
assert P["advice"] and 330 <= P["advice"] <= 350
assert {x["reg"] for x in P["regions"]} == {"bish", "osh"}

rows = M.csv_rows(c, "бумага")
assert rows[0][0] == "Дата" and len(rows) == 1 + 12, len(rows)

# ---- совет по лоту: за единицу (товар известен) и по названию (другие сайты)
adv = M.lot_advice(c, {"name": "Бумага", "plan": 40000, "products": [{"okgz": "30197622-0: Бумага для печати", "unit": "пчк.", "qty": 100, "name": "Бумага А4"}]})
assert adv and adv["how"] in ("mix", "unit", "ratio") and 33000 <= adv["advice"] <= 36000 and not adv["by_name"], adv
assert {"ratio", "unit", "mix"} <= set(adv["ways"]), adv["ways"]
M._idx["t"] = 0
adv2 = M.lot_advice(c, {"name": "Приобретение бумаги для печати", "plan": 100000})
assert adv2 and adv2["by_name"] and adv2["advice"] < 100000, adv2

# ---- самопроверка и пометка в поиске
bt = M.backtest(c)
assert bt["best"] in ("unit", "ratio", "mix") and "ratio" in bt["methods"], bt
assert M.meta_get(c, "backtest")["best"] == bt["best"]
M._idx["t"] = 0
mk = M.tender_mark(c, {"name": "Закупка бумаги для печати"})
assert mk and "рынок" in mk["t"], mk
mk2 = M.tender_mark(c, {"name": "Бумага", "detail": {"lots": [{"amount": 50000, "products": [{"okgz": "30197622-0: Бумага", "unit": "пчк.", "qty": 100}]}]}})
assert mk2 and mk2["good"] and "выше рынка" in mk2["t"], mk2
assert M.tender_mark(c, {"name": "Ремонт крыши"}) is None

# ---- что перечитывать: новые и без итогов; подписанные — нет
items = {"p0": {"st": "CONTRACT_SIGNED", "date": "2026-07-01"}, "new": {"st": "PROTOCOL_OPENED", "date": time.strftime("%Y-%m-%d")}}
assert M._todo(c, items) == ["new"]
st = M.status(c)
assert st["tenders"] == 7 and st["products"] == 2 and st["auto"]["best"]
print("OK test_marketdb")


def test_groups():
    import goodsgroups as G
    assert G.group_of("44111100-3", "Цемент") == "build"
    assert G.group_of("30192121-5", "Ручки шариковые") == "office"
    assert G.group_of("39224300-1", "Веник") == "hoz"
    assert G.group_of("33141000-0", "Удлинители") == "elec"          # чужой код, но слово в названии
    assert G.group_of("45453000-7", "Электропроводка и электромонтажные работы") == "works"   # работы не трогаем
    assert G.group_of("50110000-9", "Ремонт автомобилей") == "serv"
    assert G.group_of("392211821-0", "Чайник эмалированный") == "hoz"  # 9-значный код
    assert G.group_of("", "Что-то") == "other"
    assert G.group_of("42131000-6", "Краны и вентили") == "plumb" and G.group_of("42520000-7", "Вентиляционное оборудование") == "equip"


test_groups()
print("OK groups")


def test_offers():
    """Цена, марка и страна каждого участника по каждому товару; вид товара из описания."""
    import marketdb as M
    def prod(pid, name, descr, qty, pu):
        return {"id": pid, "planningDetail": {"okgz": {"codeName": "30213100-6", "name": name}, "measurementUnit": {"shortNameRU": "шт"},
                                              "amount": qty, "priceForOneUnit": pu, "description": descr}}
    lot = {"number": "1", "name": "Техника", "products": [prod("a", "Ноутбук", "Ноутбук 15.6 дюйм, 8 ГБ, 512 ГБ SSD", 2, 50000),
                                                         prod("b", "Мышь", "Мышь беспроводная", 4, 500)]}
    def sub(comp, total, offers):
        return {"companyName": comp, "lots": [{"lotDetail": lot, "totalAmount": total, "products": [
            {"product": {"id": pid}, "priceOfUnit": p, "model": m, "countryOfOrigin": {"title": c}} for pid, p, m, c in offers]}]}
    subs = [sub("ОсОО Альфа", 97600, [("b", 400, "Logitech M185", "Китай"), ("a", 48000, "Lenovo IdeaPad 3", "Китай")]),
            sub("ОсОО Бета", 99000, [("a", 48500, "Ноутбук 15.6 дюйм, 8 ГБ, 512 ГБ SSD", "Китай"), ("b", 500, "по ТЗ", "")])]
    ev = {"evaluationDetails": [{"lotNumber": "1", "companyName": "ОсОО Альфа", "position": 1, "took": True},
                                {"lotNumber": "1", "companyName": "ОсОО Бета", "position": 2}]}
    rec = M.parse("t1", {"st": "CONTRACT_SIGNED", "date": "2026-12-01", "org": "Школа"}, subs, ev)
    assert len(rec["offers"]) == 4
    o = {(x["pos"], x["model"]): x["price"] for x in rec["offers"]}
    assert o[(0, "Lenovo IdeaPad 3")] == 48000 and o[(1, "Logitech M185")] == 400   # порядок в заявке другой — сопоставлено по id
    c = M.connect(":memory:")
    M.store(c, rec)
    P = M.product(c, "30213100-6|шт")
    win = [p for t in P["list"] for p in t["parts"] if p["win"]]
    assert win and win[0]["price"] == 48000 and win[0]["model"] == "Lenovo IdeaPad 3", win   # точная цена, не доля лота
    names = [m["name"] for m in P["models"]]
    assert "Lenovo IdeaPad 3" in names and not any("512" in n for n in names), names   # повтор описания — не марка
    assert M.brand("по ТЗ") == ""
    k, lab = M.variant("Ноутбук 15.6 дюйм, 8 ГБ, 512 ГБ SSD")
    assert lab.startswith("Ноутбук 15.6") and "8 гб" in lab and "512 гб" in lab, lab
    assert P["countries"][0]["name"] == "Китай"
    # карточка участника и заказчика
    subs[0]["companyInn"], subs[0]["creatorFullName"] = "01234567890123", "Иванов Иван"
    M.store(c, M.parse("t1", {"st": "CONTRACT_SIGNED", "date": "2026-12-01", "org": "Школа"}, subs, ev))
    C = M.company(c, "альфа")
    assert C["t_wins"] == 1 and C["t_decided"] == 1 and C["t_rate"] == 100 and C["customers"][0]["ln"] == 1
    assert C["wins"] == 1 and C["lots"] == 1 and C["signer"] == "Иванов Иван" and C["inn"] == "01234567890123", C
    assert C["customers"][0]["key"] == "Школа" and C["rivals"][0]["key"] == "бета" and C["rivals"][0]["beat"] == 1
    assert C["products"][0]["n"] == 2 and C["products"][0]["w"] == 2 and C["countries"][0]["name"] == "Китай"
    B = M.company(c, "бета")
    assert B["wins"] == 0 and B["list"][0]["winner_key"] == "альфа"
    O = M.customer(c, "Школа")
    assert O["tenders"] == 1 and O["suppliers"][0]["key"] == "альфа" and O["suppliers"][0]["w"] == 1, O
    assert M.customer(c, "Нет такого").get("none") and M.company(c, "никто").get("none")
    need = M.companies_need_info(c, 5)
    assert need and need[0][0] == "альфа" and need[0][2] == "01234567890123", need
    M.company_info_save(c, "альфа", "Альфа", "01234567890123", {"city": "Бишкек"})
    assert "альфа" not in [x[0] for x in M.companies_need_info(c, 5)]
    assert M.country("Кыргызская Республика") == "Кыргызстан" and M.country("Белаpусь") == "Беларусь"


test_offers()
print("OK offers")
