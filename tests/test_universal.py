"""Проверка «любого сайта»: python tests/test_universal.py  (нужны bs4, requests; для okmot — playwright с chromium)."""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app")); sys.path.insert(0, HERE)
import mock_sites, scraper, universal  # noqa: E402

URLS = {"okmot": "http://127.0.0.1:8801/supplier/tenders", "donors": "http://127.0.0.1:8802/ru/ob-yavleniya/",
        "gost": "http://127.0.0.1:8803/", "proc": "http://127.0.0.1:8804/", "camp": "http://127.0.0.1:8805/tendery"}
NEED = {"okmot": 6, "donors": 4, "gost": 5, "proc": 5, "camp": 4}


def main():
    mock_sites.start(); time.sleep(0.5)
    try:
        import playwright.sync_api  # noqa: F401
        browser = True
    except Exception:
        browser = False
    bad = []
    for k, u in URLS.items():
        if k == "okmot" and not browser:
            print(f"SKIP {k}: нет playwright"); continue
        items, rep = scraper.fetch_all([{"id": k, "name": k, "url": u, "kind": "generic"}], pages=4,
                                       keywords=["уголь"], progress=lambda m: None, kw_pages=1, latest=True)
        ok = len(items) >= NEED[k]
        print(("OK  " if ok else "FAIL"), k, len(items), rep[k].get("error") or "")
        if not ok:
            bad.append(k)
    # даты/суммы/номер
    assert universal.find_amount("2 554 400 сом") == 2554400
    assert universal.fmt_date(universal.find_dates("до 24 ноября 2026 г. в 09:00")[0][1]) == "24.11.2026 09:00"
    assert universal.NUM_RX.search("Published: November 1") is None
    assert scraper.detect_kind("https://goszakupki.okmot.kg/supplier/tenders") == "egz"
    assert scraper.detect_kind("https://zakupki.okmot.kg/popp/") == "popp"
    print("ГОТОВО" if not bad else f"ОШИБКИ: {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
