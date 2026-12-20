"""Карточки объявлений хранятся на компьютере: открытие без сайта, сверка изменений, очередь фоновой проверки."""
import json, os, sys, tempfile, time
from datetime import datetime, timedelta

HOME = tempfile.mkdtemp(prefix="tb_cards_")
os.environ["TENDERBOT_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import server as S  # noqa: E402

dl = (datetime.now() + timedelta(days=5)).strftime("%d.%m.%Y %H:%M")
pub = datetime.now().strftime("%d.%m.%Y %H:%M")
T = {"id": "gov:1", "name": "Бумага А4", "org": "Школа", "amount": 1000, "url": "https://zakupki.gov.kg/x", "deadline": dl,
     "published": pub, "status": "Приём заявок"}
T2 = {**T, "id": "gov:2", "name": "Ручки"}
S.save(S.F_CACHE, [T, T2])
S.save(S.F_FAV, {"gov:1": dict(T)})

det1 = {"fields": {"_deadline": dl, "Статус": "Опубликовано"}, "lots": [{"number": "1", "name": "Бумага", "amount": 1000}],
        "requirements": ["a"], "attachments": [{"name": "ТЗ.pdf", "url": "u"}]}
calls = []


def fake_fetch(t, progress=None, headless=True):
    calls.append(t["id"])
    return json.loads(json.dumps(CUR))


S._detail_fetch = fake_fetch
CUR = det1
S.app.before_request_funcs[None] = [f for f in S.app.before_request_funcs.get(None, []) if f.__name__ not in ("_gate_account", "_gate_license")]
cl = S.app.test_client()

# 1) первый раз — с сайта, сохраняется
r = cl.get("/api/detail/gov:1").get_json()
assert calls == ["gov:1"] and r["card"]["fetched"] and r["detail"]["lots"][0]["name"] == "Бумага", r.get("card")
assert os.path.exists(S._card_path("gov:1"))
# 2) второй раз — из хранилища, без сайта
r = cl.get("/api/detail/gov:1").get_json()
assert calls == ["gov:1"] and not r["card"]["fetched"], r["card"]
# 3) фоновая сверка находит изменения и пишет их в список, избранное, уведомления
CUR = {**det1, "fields": {"_deadline": "31.12.2026 10:00", "Статус": "Опубликовано"},
       "lots": [{"number": "1", "name": "Бумага", "amount": 1200}], "attachments": [{"name": "Изменения.pdf", "url": "u2"}]}
ch = S.card_refresh(T)
assert any("Срок подачи" in x for x in ch) and any("сумма 1000 → 1200" in x for x in ch), ch
assert "Добавлен файл: Изменения.pdf" in ch and "Убран файл: ТЗ.pdf" in ch, ch
assert next(x for x in S.load(S.F_CACHE, []) if x["id"] == "gov:1")["deadline"] == "31.12.2026 10:00"
assert S.load(S.F_FAV, {})["gov:1"]["deadline"] == "31.12.2026 10:00"
assert any(n["kind"] == "changed" for n in S.load(S.F_NOTIFY, []))
r = cl.get("/api/detail/gov:1").get_json()
assert r["card"]["changes"] and r["detail"]["lots"][0]["amount"] == 1200
# 4) неудачная загрузка не затирает хорошую карточку
CUR = {"fields": {}, "lots": [], "warning": "сайт не ответил"}
assert S.card_refresh(T) is None and S.card_get("gov:1")["det"]["lots"][0]["amount"] == 1200
# 5) очередь: свежая карточка не нужна; новое объявление недели — нужно
S._cards["fail"].clear()
todo = [t["id"] for t in S._cards_todo()]
assert "gov:1" not in todo and "gov:2" in todo, todo
os.utime(S._card_path("gov:1"), (time.time() - 4 * 3600,) * 2)   # избранное старше 3 ч — перепроверить
assert [t["id"] for t in S._cards_todo()][0] == "gov:1"
# 6) телефон берёт из хранилища
calls.clear()
r = cl.post("/api/phone/detail", json={"tender": {"id": "gov:1", "name": "Бумага А4", "url": T["url"]}}).get_json()
assert not calls and r["detail"]["lots"][0]["amount"] == 1200 and r["detail"]["card"]["at"], r
# 7) статус показывает хранилище
assert "store" in cl.get("/api/status").get_json()
print("OK test_cards")
