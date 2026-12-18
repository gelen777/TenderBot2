"""Контакты участников: номера, WhatsApp, разбор карточки реестра поставщиков."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import contacts as c  # noqa: E402

assert c.phones("0552472524, (0312) 62-53-13") == ["0552472524", "0312625313"]
assert c.wa("0552472524") == "996552472524"
assert c.wa("+996 700 123 456") == "996700123456"
assert c.wa("0312625313") == ""            # городской — без WhatsApp
assert c.nice("996552472524") == "0552 47 25 24"
card = "Наименование\tОсОО Тест\nФактический адрес\tс. Маевка, ул. Набережная, 182/2\nРабочий телефон\t0552472524\nЭлектронная почта\tvi-ai.ko@mail.ru\nСайт\tNone"
r = c.parse_popp_card(card)
assert r == {"address": "с. Маевка, ул. Набережная, 182/2", "phone": "0552472524", "email": "vi-ai.ko@mail.ru"}, r
m = c.merge({"phone": "0552 472 524", "address": "Бишкек"}, r)
assert [p["wa"] for p in m["phones"]] == ["996552472524"] and m["email"] == "vi-ai.ko@mail.ru" and m["address"] == "Бишкек", m
assert c.parse_popp_card("Электронная почта\tнет") == {}
print("ok contacts")
