import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import docread  # noqa: E402

TEXT = """ГП «Завод» просит Вас предоставить коммерческое предложение на уголь каменный марки Д для заключения договора:
Просим предоставить коммерческие предложения до 22.12.2026
Просим указать цены с учетом всех налогов и доставки до места назначения Покупателя: Кыргызская Республика, г. Бишкек ул. Садыгалиева 2/1
Отдел закупок: zakupki.test@gmail.com +996 (998) 40 50 55
ИНН 02102200010047 тел. (3133) 4-72-46"""


class DocRead(unittest.TestCase):
    def test_items(self):
        rows = [["шапка", "", ""], ["№", "Наименование", "Ед. изм.", "Кол-во", "Примечание"],
                ["1", "Ремень Зил", "шт", "2", "Зил"], ["", "Пневмо шланг", "м", "10,5", ""], ["", "Итого", "", "", ""]]
        it = docread.items_from_rows(rows)
        self.assertEqual([x["name"] for x in it], ["Ремень Зил", "Пневмо шланг"])
        self.assertEqual(it[1]["qty"], 10.5)
        self.assertEqual(it[0]["unit"], "шт")

    def test_facts(self):
        f = docread.facts(TEXT)
        self.assertEqual(f["deadline"], "22.12.2026")
        self.assertEqual(f["address"], "Кыргызская Республика, г. Бишкек ул. Садыгалиева 2/1")
        self.assertTrue(f["what"].startswith("Просит Вас предоставить"))
        self.assertEqual(f["emails"], ["zakupki.test@gmail.com"])
        self.assertEqual(len(f["phones"]), 2)            # ИНН не считается телефоном

    def test_no_table(self):
        self.assertEqual(docread.items_from_rows([["a", "b"], ["c", "d"]]), [])


if __name__ == "__main__":
    unittest.main()
