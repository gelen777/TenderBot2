"""TenderBot как MCP-сервер: Claude (Claude Desktop, Claude Code) может сам пользоваться программой.

Запуск (это делает Claude, не вы):  python.exe -I mcp_server.py
Сервер говорит по протоколу MCP через stdin/stdout и передаёт команды запущенной программе TenderBot
на этом же компьютере (http://127.0.0.1:8765). Наружу ничего не открывает.

Что доступно Claude: поиск тендеров, карточка объявления, избранное, подготовка пакета документов,
готовые пакеты, вскрытие и итоги, журнал ошибок. Пароли сайтов, ЭЦП, ключи и токены через MCP не выдаются.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

PORT = int(os.environ.get("TENDERBOT_PORT", 8765))
BASE = f"http://127.0.0.1:{PORT}"
NAME = "tenderbot"
try:
    VERSION = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "version.txt"), encoding="utf-8").read().strip()
except OSError:
    VERSION = "0"

SECRET_KEYS = ("password", "pass", "token", "secret", "cookie", "key", "pin", "ecp", "эцп", "пароль")


class TBError(Exception):
    pass


def api(method, path, body=None, timeout=60):
    data = json.dumps(body or {}).encode("utf-8") if method == "POST" else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "User-Agent": "TenderBot-MCP/" + VERSION})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(raw)
        except ValueError:
            raise TBError(f"TenderBot ответил кодом {e.code}")
        if j.get("need_account"):
            raise TBError("В TenderBot не выполнен вход в аккаунт — откройте программу и войдите.")
        if j.get("need_password"):
            raise TBError("TenderBot заблокирован паролем — откройте программу и введите пароль.")
        raise TBError(j.get("error") or j.get("message") or f"код {e.code}")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise TBError("TenderBot не запущен на этом компьютере (или не отвечает). Запустите программу и повторите. "
                      f"Подробно: {getattr(e, 'reason', e)}")
    try:
        return json.loads(raw)
    except ValueError:
        return {"text": raw}


def clean(o):
    """Убираем всё, похожее на секреты, и служебные поля."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()
                if not str(k).startswith("_") and not any(s in str(k).lower() for s in SECRET_KEYS)}
    if isinstance(o, list):
        return [clean(x) for x in o]
    return o


def brief(t):
    keys = ("id", "number", "name", "org", "amount", "deadline", "days_left", "published", "source_name", "type",
            "region", "status", "url", "fav")
    d = {k: t.get(k) for k in keys if t.get(k) not in (None, "", [])}
    g = t.get("guar") or t.get("gokz")
    if isinstance(g, dict) and g.get("kind"):
        d["gokz"] = g
    if t.get("prepared"):
        d["prepared"] = t["prepared"]
    return d


# ---------------------------------------------------------------- инструменты
def t_search(a):
    lim = max(1, min(int(a.get("limit") or 20), 200))
    body = {"query": a.get("query") or "", "cat": a.get("category") or "", "limit": max(lim, 100),
            "only_open": a.get("only_open", True)}
    for k in ("min_amount", "max_amount", "max_days"):
        if a.get(k) not in (None, ""):
            body[{"min_amount": "min_amount", "max_amount": "max_amount", "max_days": "max_days"}[k]] = a[k]
    if a.get("exclude"):
        body["exclude"] = a["exclude"]
    r = api("POST", "/api/results", body)
    items = r.get("items") or []
    return {"found_open": r.get("total_open", len(items)), "in_base": r.get("total_cached"),
            "shown": min(lim, len(items)), "items": [brief(t) for t in items[:lim]],
            "hint": "Это поиск по базе программы. Чтобы подтянуть свежие объявления с сайтов — refresh_from_sites."}


def t_refresh(a):
    r = api("POST", "/api/search", {"query": a.get("query") or ""})
    if not a.get("wait", True):
        return r
    t0 = time.time()
    st = {}
    while time.time() - t0 < float(a.get("wait_seconds") or 240):
        time.sleep(3)
        st = api("GET", "/api/status")
        if not st.get("running"):
            break
    return {"started": r, "running": st.get("running"), "last_run": st.get("last_run"), "log": st.get("log"),
            "report": clean(st.get("report") or {}), "error": st.get("error") or ""}


def t_status(a):
    st = api("GET", "/api/status")
    keep = ("running", "log", "last_run", "error", "warn", "report", "query", "version", "auto_new", "auto_active")
    return clean({k: st.get(k) for k in keep if k in st})


def t_detail(a):
    tid = str(a["id"])
    r = api("GET", "/api/detail/" + tid, timeout=240)
    det = r.get("detail") or {}
    return clean({"tender": brief(r.get("tender") or r), "fields": det.get("fields"), "lots": det.get("lots"),
                  "requirements": det.get("requirements"), "attachments": [x.get("name") for x in det.get("attachments") or []],
                  "gokz": r.get("guar") or det.get("guar"), "warning": det.get("warning") or ""})


def t_fav_list(a):
    r = api("GET", "/api/favorites")
    return {"count": len(r.get("items") or []), "items": [dict(brief(t), note=t.get("note", "")) for t in r.get("items") or []]}


def t_fav(a):
    tid = str(a["id"])
    favs = {t.get("id") for t in api("GET", "/api/favorites").get("items") or []}
    want = a.get("add", True)
    body = {"note": a["note"]} if a.get("note") is not None else {}
    if (tid in favs) == want and not body:
        return {"ok": True, "fav": want, "msg": "уже так"}
    if tid in favs and not want:
        return api("POST", "/api/fav/" + tid, {})
    return api("POST", "/api/fav/" + tid, body)


def t_prepare(a):
    tid = str(a["id"])
    lots = a.get("lots")
    gopp = {}
    if not lots:
        r = api("GET", "/api/detail/" + tid, timeout=240)
        det = r.get("detail") or {}
        gopp = r.get("gopp_prefill") or {}
        lots = [{"number": str(l.get("number") or i + 1), "name": l.get("name", ""), "qty": l.get("qty") or 1,
                 "unit": l.get("unit") or "шт", "price": float(l.get("amount") or 0), "planned": float(l.get("amount") or 0)}
                for i, l in enumerate(det.get("lots") or [])]
        if not lots:
            raise TBError("У объявления не нашлось лотов — передайте lots с ценами.")
    for l in lots:
        l.setdefault("planned", l.get("price", 0))
    r = api("POST", "/api/prepare/" + tid, {"lots": lots, "gopp": gopp, "download": bool(a.get("download_attachments", True))},
            timeout=600)
    out = clean(r)
    try:
        an = _analysis(tid, wait=240)
        out["analysis"] = {k: an.get(k) for k in ("summary", "lots", "stats", "companies", "me") if k in an} if an.get("summary") else an
    except TBError as e:
        out["analysis"] = {"error": str(e)}
    out["note"] = "Пакет на компьютере. Подаёт заявку на портале сам пользователь (ЭЦП). Проверьте цены и документы перед подачей."
    return out


def _analysis(tid, force=False, wait=300):
    r = api("POST", "/api/analysis/" + tid, {"force": bool(force)})
    t0 = time.time()
    while r.get("busy") and time.time() - t0 < wait:
        time.sleep(2)
        r = api("GET", "/api/analysis/" + tid)
    if r.get("busy"):
        return {"busy": True, "log": r.get("log"), "note": "Анализ ещё идёт — повторите через минуту."}
    if not r.get("res"):
        return {"error": r.get("error") or "анализ не получился"}
    return r["res"]


def t_analysis(a):
    return _analysis(str(a["id"]), a.get("refresh"))


def t_packs(a):
    r = api("GET", "/api/history")
    items = r.get("items") or []
    return {"count": len(items), "items": [clean({k: x.get(k) for k in ("id", "name", "org", "date", "folder", "zip", "total", "won")})
                                           for x in items[: int(a.get("limit") or 30)]]}


def t_opening(a):
    tid = str(a["id"])
    api("POST", "/api/opening/" + tid, {})
    t0 = time.time()
    r = {}
    while time.time() - t0 < 180:
        time.sleep(3)
        r = api("GET", "/api/opening/" + tid)
        if not r.get("busy"):
            break
    return clean({"busy": r.get("busy"), "log": r.get("log"), "result": r.get("rec"), "tender": brief(r.get("tender") or {})})


def t_market(a):
    """Цены рынка по товару из своей базы (все тендеры Портала ЭГЗ): без key — список товаров, с key — карточка."""
    from urllib.parse import quote
    if a.get("product_id"):
        r = api("GET", "/api/market/product?key=" + quote(str(a["product_id"])))
        r["list"] = (r.get("list") or [])[: int(a.get("limit") or 15)]
        r["product_id"] = r.pop("key", "")
        return clean(r)
    r = api("GET", "/api/market/products?q=" + quote(str(a.get("query") or "")) + "&limit=" + str(int(a.get("limit") or 15))
            + "&grp=" + quote(str(a.get("group") or "")))
    st = r.get("status") or {}
    items = [dict({k: v for k, v in i.items() if k != "key"}, product_id=i.get("key", "")) for i in r.get("items") or []]
    return clean({"items": items, "groups": r.get("groups") or [], "base": {k: st.get(k) for k in ("tenders", "with_bids", "products", "running", "last_s", "auto_text")}})


def t_errors(a):
    r = api("GET", "/api/errors/text")
    return {"text": r.get("text", "")}


def obj(props, req=()):
    return {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}


S, N, B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
TID = {"type": "string", "description": "id тендера из search_tenders (поле id)"}
TOOLS = [
    ("search_tenders", "Найти открытые тендеры Кыргызстана в базе TenderBot (Госзакупки КР, Муниципальные, ЭГЗ, Tenders.kg, Бикотендер). "
     "Слово или фраза, можно несколько через запятую; можно номер объявления.",
     obj({"query": dict(S, description="что ищем: «уголь», «ремонт кровли», номер"),
          "category": dict(S, description="категория программы: 'mine' — все мои, 'u:<имя>' — моя категория"),
          "min_amount": dict(N, description="сумма от, сом"), "max_amount": dict(N, description="сумма до, сом"),
          "max_days": dict(N, description="подать не позже чем через N дней"),
          "exclude": dict(S, description="исключить слова, через запятую"),
          "only_open": B, "limit": dict(N, description="сколько вернуть, до 200 (по умолчанию 20)")}), t_search, True),
    ("refresh_from_sites", "Загрузить свежие объявления с сайтов (как кнопка «Обновить»/«Найти на сайтах»). Ждёт окончания до ~4 мин.",
     obj({"query": dict(S, description="искать это слово на сайтах; пусто — просто обновить базу"), "wait": B, "wait_seconds": N}), t_refresh, False),
    ("search_status", "Состояние программы: идёт ли загрузка, когда обновлялась база, ошибки последнего поиска.", obj({}), t_status, True),
    ("tender_details", "Карточка объявления с сайта: лоты, требования, файлы заказчика, ГОКЗ. Может занять до минуты.",
     obj({"id": TID}, ("id",)), t_detail, True),
    ("list_favorites", "Избранные тендеры с заметками.", obj({}), t_fav_list, True),
    ("set_favorite", "Добавить тендер в избранное (add=true, можно с заметкой) или убрать (add=false).",
     obj({"id": TID, "add": B, "note": S}, ("id",)), t_fav, False),
    ("prepare_documents", "Подготовить пакет документов для участия (заявка, ценовое предложение, анкета и др.) в папке на компьютере. "
     "Если lots не переданы — берутся лоты с плановыми ценами. Вместе с пакетом возвращает анализ тендера (цены победителей, участники). "
     "Подаёт заявку пользователь сам.",
     obj({"id": TID, "download_attachments": B,
          "lots": {"type": "array", "items": obj({"number": S, "name": S, "qty": N, "unit": S, "price": dict(N, description="цена лота всего, сом")},
                                                ("name", "price"))}}, ("id",)), t_prepare, False),
    ("tender_analysis", "Анализ тендера: за сколько обычно побеждают (снижение от плановой, советуемая цена по лотам), кто участвует у этого "
     "заказчика, сколько раз и как часто выигрывает, что заказчик покупал за год, ваша история у него, похожие прошедшие тендеры. "
     "По открытым итогам Портала ЭГЗ. Первый раз до 2–3 минут.",
     obj({"id": TID, "refresh": dict(B, description="пересчитать заново")}, ("id",)), t_analysis, True),
    ("list_packages", "Готовые пакеты документов: папки, ZIP, дата, победа.", obj({"limit": N}), t_packs, True),
    ("opening_results", "Проверить вскрытие и итоги по тендеру (кто участвовал, цены, победитель). Ждёт до 3 мин.",
     obj({"id": TID}, ("id",)), t_opening, False),
    ("market_prices", "Цены рынка по товару из базы TenderBot (итоги всех тендеров Портала ЭГЗ, копятся на компьютере): план за единицу, "
     "цена победителя за единицу, снижение, сколько участников, кто выигрывает и кто покупает. query — товар или код ОКГЗ; "
     "product_id из списка — карточка товара (по месяцам, поставщики, заказчики, причины отклонения, прошлые тендеры).",
     obj({"query": S, "product_id": dict(S, description="product_id товара из списка (код ОКГЗ|единица)"), "limit": N,
          "group": dict(S, description="только одна группа: build стройматериалы, office канцтовары, hoz хозтовары, food продукты, "
                        "fuel топливо, elec электро, plumb сантехника, tools инструменты, it компьютеры, med медицина… (список — в ответе, groups)")}),
     t_market, True),
    ("error_log", "Журнал ошибок программы на компьютере (текстом).", obj({}), t_errors, True),
]
BY = {t[0]: t for t in TOOLS}


# ---------------------------------------------------------------- протокол MCP (JSON-RPC по строкам stdin/stdout)
def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(m):
    mid, meth, p = m.get("id"), m.get("method"), m.get("params") or {}
    if meth == "initialize":
        return {"protocolVersion": p.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": NAME, "title": "TenderBot", "version": VERSION},
                "instructions": "TenderBot — тендеры Кыргызстана на компьютере пользователя. Сначала search_tenders (база), "
                                "при необходимости refresh_from_sites. Когда пользователь просит «подготовить» тендер — сначала tender_analysis и покажи карточку "
                                "(вывод, цены по лотам, кто участвует и как часто выигрывает, история заказчика), затем prepare_documents "
                                "с ценами, которые он подтвердит. Подаёт заявку пользователь сам (ЭЦП)."}
    if meth == "ping":
        return {}
    if meth == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s,
                           "annotations": {"readOnlyHint": ro, "openWorldHint": True}} for n, d, s, _, ro in TOOLS]}
    if meth == "tools/call":
        t = BY.get(p.get("name"))
        if not t:
            raise KeyError("Нет такого инструмента: " + str(p.get("name")))
        try:
            res = t[3](p.get("arguments") or {})
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}], "isError": False}
        except TBError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except Exception as e:  # noqa: BLE001
            return {"content": [{"type": "text", "text": f"Ошибка: {type(e).__name__}: {e}"}], "isError": True}
    if mid is None:
        return None
    raise LookupError("method")


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        if "method" not in m:
            continue
        try:
            r = handle(m)
            if m.get("id") is not None:
                send({"jsonrpc": "2.0", "id": m["id"], "result": r if r is not None else {}})
        except LookupError:
            if m.get("id") is not None:
                send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "Method not found: " + str(m.get("method"))}})
        except Exception as e:  # noqa: BLE001
            if m.get("id") is not None:
                send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32603, "message": str(e)}})


if __name__ == "__main__":
    main()
