"""Портал ЭГЗ goszakupki.okmot.kg: python tests/test_egz.py
Ответы — копии настоящих (24.11.2026), сокращённые."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
import egz, scraper, guar  # noqa: E402

PUB = [{"id": f"6b058a1597ebf11cffef7d{i:02d}", "number": f"2026112436892912{i:02d}", "companyId": 1100965,
        "companyName": "Учреждение \"Районная территориальная больница Базар-Коргон\"", "type": "PRODUCT",
        "name": n, "method": "REQUEST_FOR_QUOTATION", "amount": 245000, "datePublished": "2026-11-24 18:55",
        "dateContest": "2026-11-27 18:58", "status": "VERIFIED_PUBLISHED"} for i, n in enumerate(
    ["Покупка хлеб", "Канцтовары", "Приобретение шин", "Уголь каменный", "Ремонт кровли"])]
SEARCH = [{"id": "6b055c2297ebf11cffef7d3e", "number": "202611243682228607", "name": "Приобретение угля", "type": "SERVICE",
           "companyName": "Таласская областная больница", "method": "REQUEST_FOR_QUOTATION", "total": 21800.0,
           "datePublished": "2026-11-24T16:43:43.654", "dateContest": "2026-11-27T17:00:00", "status": "VERIFIED_PUBLISHED",
           "ate": {"id": 365, "name": "Кыргызская Республика"}}]
CARD = {"id": "6b058a1597ebf11cffef7d00", "view": "PRODUCT", "method": "REQUEST_FOR_QUOTATION", "name": "Покупка хлеб",
        "dateContest": "2026-11-27 18:58", "validnessPeriodOfBid": 20, "bidWarranty": True,
        "instructionForPreparingBid": {"file": "6afd62b6a1e66c1b46bbef56", "fileName": "Приложение 2 (1).docx"},
        "warrantyProvisionForm": "OTHER", "allowMonetaryValue": "PERCENT", "bidSecurityAmount": 2, "validnessPeriodOfGOTZ": 35,
        "guaranteeProvision": 5,
        "qualifiers": [{"id": 5, "title": "Участники закупок должны выполнить свои обязательства по уплате налогов",
                        "template": "Предоставить информацию об отсутствии задолженности по уплате налоговых взносов"}],
        "criterias": [], "paymentAfterAcceptanceBool": True, "paymentAfterAcceptance": 100, "paymentMaturity": "2026-12-31 00:00",
        "projectFile": {"file": "6afd655ea1e66c1b46bbef8b", "fileName": "Документ.docx"},
        "documents": [{"title": "Счет-фактура (инвойс) поставщика", "data": "INVOICE"}], "packaging": "В зависимости от товара",
        "lots": [{"id": "c8df", "name": "Хлеб буханка", "deliveryDetail": "С. Базар-Коргон ул. Сайдуллаева №69",
                  "deliveryPeriod": "Ежедневно", "deliveryCondition": "С доставкой до склада", "incoterm": {"title": "DDP"},
                  "documents": [], "number": "L001-01", "lotAmount": 245000,
                  "products": [{"id": "x", "planningDetail": {"okgz": {"codeName": "15811100-7", "name": "Хлеб"},
                                                              "measurementUnit": {"shortNameRU": "шт"}, "amount": 3500,
                                                              "description": "Хлеб пшеничный, буханка 500 г"}}]}],
        "companyId": 1100965, "companyName": "Учреждение \"Районная территориальная больница Базар-Коргон\"",
        "status": "VERIFIED_PUBLISHED", "number": "202611243689291230", "datePublished": "2026-11-24 18:55:34", "total": 245000}
COMP = {"id": 1100965, "inn": "01234567890123", "factAddress": "г. Базар-Коргон, ул. Сайдуллаева 69", "workPhone": "(037-36)-5-01-05",
        "bic": "440803", "checkingAccount": "4408033002000680", "bank": {"name": "Центральное Казначейство"},
        "attachment": {"file": "6a66e2a0673e46207b45c47d", "fileName": "депозит тендер счет.PDF"}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        pg = int(q.get("first", ["0"])[0])
        if u.path == "/api/public_tender/published":
            body = {"content": PUB if pg == 0 else [], "last": True}
        elif u.path == "/api/public_search/search/published":
            body = {"content": SEARCH if pg == 0 and "уг" in q.get("q", [""])[0] else [], "last": True}
        elif u.path.startswith("/api/public_tender/get/"):
            body = CARD
        elif u.path.startswith("/api/main/public/company/get/"):
            body = COMP
        else:
            self.send_response(302); self.send_header("Location", "/auth/login"); self.end_headers(); return
        b = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 8811), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start(); time.sleep(0.3)
    base = "http://127.0.0.1:8811"
    assert scraper.detect_kind("https://goszakupki.okmot.kg/supplier/tenders") == "egz"
    assert scraper.detect_kind("https://zakupki.okmot.kg/popp/") == "popp"
    e = egz.Egz(base=base)
    lat = e.latest()
    assert len(lat) == 5 and lat[0]["deadline"] == "27.11.2026 18:58" and lat[0]["amount"] == 245000, lat[0]
    assert lat[0]["url"].endswith("/public/order/view/6b058a1597ebf11cffef7d00")
    s = e.search("уголь")
    assert len(s) == 1 and s[0]["amount"] == 21800 and s[0]["published"] == "24.11.2026 16:43" and s[0]["type"] == "Услуги"
    det = e.detail({"id": "s123:6b058a1597ebf11cffef7d00"})
    f = det["fields"]
    assert f["_deadline"] == "27.11.2026 18:58" and f["_validity"] == "20"
    g = guar.parse(det)
    assert g["gokz"]["kind"] == "pct" and g["gokz"]["pct"] == 2, g
    assert g["goik"]["kind"] == "pct" and g["goik"]["pct"] == 5, g
    assert det["lots"][0]["number"] == "L001-01" and det["lots"][0]["qty"] == 3500
    assert det["requirements"] and len(det["attachments"]) == 2
    assert det["bank_letter"]["url"].endswith("/api/file/c/6a66e2a0673e46207b45c47d")
    assert det["org_card"]["account"] == "4408033002000680"
    CARD["warrantyProvisionForm"] = "DECLARATION"
    assert guar.parse(e.detail({"id": "x"}))["gokz"]["kind"] == "decl"
    # сбор, как его делает fetch_all (без браузера)
    orig = egz.Egz.__init__.__defaults__
    egz.Egz.__init__.__defaults__ = (None, base)
    got = []
    src = {"id": "s123", "name": "ЭГЗ", "url": "https://goszakupki.okmot.kg/supplier/tenders", "kind": "egz"}
    scraper._egz_collect(None, src, ["уголь"], True, 10, 2, lambda m: None,
                         lambda r, s, kw=None: got.append(scraper.tag_source(r, s)["id"]))
    egz.Egz.__init__.__defaults__ = orig
    assert len(set(got)) == 6 and got[0].startswith("s123:"), got   # просмотр всех открытых может найти уже найденное — в базе дубли схлопываются
    print("ГОТОВО: egz")


if __name__ == "__main__":
    main()
