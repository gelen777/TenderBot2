"""База рынка по товарам: программа сама, в фоне, читает итоги всех тендеров Портала ЭГЗ и копит на компьютере
цены каждого товара — план за единицу, цены всех участников и победителя за единицу, кто выигрывает, кто покупает,
за что отклоняют.

Портал отдаёт в заявке товары лота (код ОКГЗ, единица, количество, план за единицу) и сумму участника по лоту.
Цена участника за единицу = его сумма по лоту × доля товара в плане лота / количество
(в лоте из одного товара — точно, из нескольких — оценка).

Хранится в data/market.db (SQLite). Обновляется раз в 6 часов: новые тендеры и те, у которых ещё нет итогов.
Нагрузка: только интернет, 3 запроса одновременно — процессор почти не занят.

Самопроверка: на прошлых тендерах программа считает, какой способ дал бы цену победителя точнее
(цена за единицу товара, снижение по товару, снижение у заказчика, общее снижение), и анализ берёт лучший.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import analytics
import goodsgroups
import egz
import market

CYCLE = 6 * 3600          # как часто обновлять
RECHECK = 20 * 3600       # тендер без итогов перечитываем не чаще
KEEP_OPEN_DAYS = 150      # тендер без итогов старше — больше не перечитываем
THREADS = 3
R_LO, R_HI = 0.3, 1.5     # цена/план вне этих границ — ошибка ввода, в расчёт не идёт
DATA_VER = 2              # 2 — цена, марка/модель и страна каждого участника по каждому товару (offers)
HIT_LO, HIT_HI = -0.10, 0.03   # «попал»: от 10 % ниже цены победителя до 3 % выше

FINAL = {"CONTRACT_SIGNED", "FRAMEWORK_CONTRACT_SIGNED"}
DECIDED = FINAL | {"WAITING_SIGN_CONTRACT", "EVALUATION_COMPLATED", "EVALUATION_APPLIED_BY_PROCUREMENT"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenders(tid TEXT PRIMARY KEY, num TEXT, name TEXT, org TEXT, inn TEXT, date TEXT, st TEXT,
  total REAL, reg TEXT, fetched REAL, final INTEGER, nbids INTEGER, ok INTEGER);
CREATE TABLE IF NOT EXISTS lots(tid TEXT, lot TEXT, name TEXT, plan REAL, PRIMARY KEY(tid, lot));
CREATE TABLE IF NOT EXISTS items(tid TEXT, lot TEXT, pos INTEGER, code TEXT, okgz TEXT, unit TEXT, qty REAL, plan_unit REAL,
  descr TEXT, share REAL, n INTEGER, txt TEXT, PRIMARY KEY(tid, lot, pos));
CREATE TABLE IF NOT EXISTS bids(tid TEXT, lot TEXT, ckey TEXT, company TEXT, inn TEXT, total REAL, place INTEGER, win INTEGER,
  note TEXT, PRIMARY KEY(tid, lot, ckey));
CREATE TABLE IF NOT EXISTS offers(tid TEXT, lot TEXT, pos INTEGER, ckey TEXT, price REAL, model TEXT, country TEXT, spec TEXT,
  PRIMARY KEY(tid, lot, pos, ckey));
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE INDEX IF NOT EXISTS items_code ON items(code, unit);
CREATE INDEX IF NOT EXISTS tenders_date ON tenders(date);
"""

_lock = threading.RLock()
_conns: dict = {}
STATUS = {"running": False, "done": 0, "total": 0, "log": "", "last": 0.0, "next": 0.0, "error": ""}
_cache: dict = {}


def _num(x):
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("ё", "е")).strip()


SKIP = {"для", "на", "по", "из", "при", "без", "под", "над", "все", "всех"}
VARIANTS = {"угл": ["уголь", "угля", "углем", "угле"]}   # «угля» и «уголь», но не «углами»


def stems(s) -> list:
    """Основы слов: «бумаги А4» → ['бумаг', 'а4'], «угля»/«уголь» → ['угл']."""
    out = []
    for w in re.findall(r"[a-zа-яөүң0-9]+(?:-[a-zа-яөүң0-9]+)*", norm(s)):
        if len(w) < 2 or w in SKIP or w.isdigit():
            continue
        st = analytics.stem(w) if len(w) >= 4 else w
        if st not in out:
            out.append(st)
    return out


# ------------------------------------------------------------------ хранение
def connect(path: str) -> sqlite3.Connection:
    with _lock:
        c = _conns.get(path)
        if c is None:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            c = sqlite3.connect(path, check_same_thread=False, timeout=30)
            c.executescript(SCHEMA)
            c.execute("PRAGMA journal_mode=WAL")
            _conns[path] = c
            if int(meta_get(c, "data_ver", 1) or 1) < DATA_VER:   # новая версия данных — один раз перечитать всё
                meta_set(c, "reread_before", time.time())
                meta_set(c, "data_ver", DATA_VER)
        return c


def meta_get(c, k, default=None):
    with _lock:
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    try:
        return json.loads(r[0]) if r else default
    except ValueError:
        return default


def meta_set(c, k, v):
    with _lock:
        c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES(?, ?)", (k, json.dumps(v, ensure_ascii=False)))
        c.commit()


def _own_spec(op: dict, prod: dict) -> str:
    """Описание участника — только если он написал своё (а не повторил заказчика или модель): место в базе бережём."""
    sp = (op.get("specification") or "").strip()
    nsp = norm(sp)[:120]
    mine = norm((prod.get("planningDetail") or {}).get("description") or prod.get("specifications") or "")[:120]
    return "" if not nsp or nsp == mine or nsp == norm(op.get("model") or "")[:120] else sp[:1500]


def parse(tid: str, head: dict, subs: list, ev: dict | None, reg: str = "") -> dict:
    """Ответы портала → строки базы (без обращения к сети, проверяется тестами)."""
    lots, items, bids, offers, pids = {}, [], {}, {}, {}
    for s in subs or []:
        comp = (s.get("companyName") or "").strip()
        ck = market.key(comp)
        for L in s.get("lots") or []:
            ld = L.get("lotDetail") or {}
            lot = str(ld.get("number") or ld.get("id") or "1")
            prods = ld.get("products") or []
            if lot not in lots:
                plan_total = sum(_num((p.get("planningDetail") or {}).get("priceForOneUnit")) * _num((p.get("planningDetail") or {}).get("amount") or p.get("count"))
                                 for p in prods)
                lots[lot] = {"name": (ld.get("name") or "").strip(), "plan": plan_total}
                for i, p in enumerate(prods):
                    pids[(lot, p.get("id") or i)] = i
                    pd = p.get("planningDetail") or {}
                    ok = pd.get("okgz") or {}
                    mu = pd.get("measurementUnit") or {}
                    qty = _num(pd.get("amount") or p.get("count"))
                    pu = _num(pd.get("priceForOneUnit"))
                    descr = (pd.get("description") or p.get("specifications") or "").strip()[:1500]
                    okn = (ok.get("name") or "").strip()
                    items.append({"lot": lot, "pos": i, "code": ok.get("codeName") or ok.get("id") or "", "okgz": okn,
                                  "unit": (mu.get("shortNameRU") or mu.get("fullName") or "").strip(), "qty": qty, "plan_unit": pu,
                                  "descr": descr, "share": (pu * qty / plan_total) if plan_total else (1.0 / max(1, len(prods))),
                                  "n": len(prods), "txt": norm(f"{okn} {descr} {ld.get('name') or ''}")})
            if ck and not L.get("priceHidden"):
                tot = _num(L.get("totalAmount"))
                if tot > 0:
                    bids[(lot, ck)] = {"lot": lot, "ckey": ck, "company": market.short(comp), "inn": str(s.get("companyInn") or ""),
                                       "total": tot, "place": 0, "win": 0, "note": ""}
                    for j, op in enumerate(L.get("products") or []):   # что и почём предложил участник по каждому товару
                        pid = (op.get("product") or {}).get("id")
                        pos = pids.get((lot, pid), pids.get((lot, j)) if pid is None else None)
                        if pos is None:
                            pos = next((k for k, pp in enumerate(prods) if pp.get("id") == pid), None)
                        price = _num(op.get("priceOfUnit"))
                        if pos is None or price <= 0:
                            continue
                        offers[(lot, pos, ck)] = {"lot": lot, "pos": pos, "ckey": ck, "price": price,
                                                  "model": re.sub(r"\s+", " ", op.get("model") or "").strip()[:300],
                                                  "country": ((op.get("countryOfOrigin") or {}).get("title") or "").strip()[:60],
                                                  "spec": _own_spec(op, prods[pos] if pos < len(prods) else {})}
    for d in (ev or {}).get("evaluationDetails") or []:
        lot = str(d.get("lotNumber") or "")
        comp = (d.get("companyName") or "").strip()
        ck = market.key(comp)
        if not ck:
            continue
        if lot not in lots:
            # итоги называют лот по номеру; если номера в заявках другие — ищем по названию
            lot = next((k for k, v in lots.items() if v["name"] and v["name"] == (d.get("lotName") or "").strip()), lot)
        if lot in lots and not lots[lot]["plan"]:
            lots[lot]["plan"] = _num(d.get("amount"))
        b = bids.get((lot, ck))
        if b is None:
            sa = _num(d.get("submissionAmount"))
            if not sa:
                continue
            b = bids[(lot, ck)] = {"lot": lot, "ckey": ck, "company": market.short(comp), "inn": "", "total": sa, "place": 0, "win": 0, "note": ""}
        pos = int(d.get("position") or 0)
        b["place"] = pos
        b["win"] = int(pos == 1 and d.get("took") is not False)
        b["note"] = (d.get("note") or "").strip()[:300]
    st = head.get("st") or ""
    return {"tid": tid, "num": head.get("num", ""), "name": head.get("name", ""), "org": head.get("org", ""), "inn": head.get("inn", ""),
            "date": head.get("date", ""), "st": st, "total": _num(head.get("total")), "reg": reg,
            "final": int(st in FINAL), "lots": lots, "items": items, "bids": list(bids.values()),
            "offers": list(offers.values())}


def store(c, rec: dict):
    tid = rec["tid"]
    with _lock:
        c.execute("DELETE FROM lots WHERE tid=?", (tid,))
        c.execute("DELETE FROM items WHERE tid=?", (tid,))
        c.execute("DELETE FROM bids WHERE tid=?", (tid,))
        c.execute("DELETE FROM offers WHERE tid=?", (tid,))
        c.execute("INSERT OR REPLACE INTO tenders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (tid, rec["num"], rec["name"], rec["org"], rec["inn"], rec["date"], rec["st"], rec["total"], rec["reg"],
                   time.time(), rec["final"], len(rec["bids"]), 1))
        c.executemany("INSERT OR REPLACE INTO lots VALUES(?,?,?,?)", [(tid, k, v["name"], v["plan"]) for k, v in rec["lots"].items()])
        c.executemany("INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(tid, i["lot"], i["pos"], i["code"], i["okgz"], i["unit"], i["qty"], i["plan_unit"], i["descr"], i["share"], i["n"], i["txt"])
                       for i in rec["items"]])
        c.executemany("INSERT OR REPLACE INTO bids VALUES(?,?,?,?,?,?,?,?,?)",
                      [(tid, b["lot"], b["ckey"], b["company"], b["inn"], b["total"], b["place"], b["win"], b["note"]) for b in rec["bids"]])
        c.executemany("INSERT OR REPLACE INTO offers VALUES(?,?,?,?,?,?,?,?)",
                      [(tid, o["lot"], o["pos"], o["ckey"], o["price"], o["model"], o["country"], o["spec"]) for o in rec.get("offers") or []])


# ------------------------------------------------------------------ сбор
def _todo(c, items: dict) -> list:
    with _lock:
        have = {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT tid, fetched, final, st FROM tenders")}
    now = time.time()
    reread = float(meta_get(c, "reread_before", 0) or 0)
    out = []
    for tid, t in items.items():
        h = have.get(tid)
        if h is None:
            out.append(tid)
            continue
        fetched, final, st = h
        if (fetched or 0) < reread:   # записано до новой версии данных — перечитать
            out.append(tid)
            continue
        if final:
            continue
        if st != t.get("st") or now - (fetched or 0) > RECHECK:
            try:
                age = (datetime.now() - datetime.strptime(t.get("date") or "2000-01-01", "%Y-%m-%d")).days
            except ValueError:
                age = 0
            if age <= KEEP_OPEN_DAYS or st != t.get("st"):
                out.append(tid)
    out.sort(key=lambda i: items[i].get("date") or "", reverse=True)
    return out


def collect(data_dir: str, place_fn=None, stop=None, say=lambda m: None, limit=None) -> int:
    """Один проход: обновить список прошлых тендеров ЭГЗ и дочитать участников, цены и итоги."""
    c =connect(os.path.join(data_dir, "market.db"))
    items = analytics.History(data_dir).items(say, max_age=CYCLE)
    todo = _todo(c, items)
    if limit:
        todo = todo[:limit]
    STATUS.update(total=len(todo), done=0)
    e = egz.Egz()

    def one(tid):
        if stop is not None and stop.is_set():
            return None
        t = items[tid]
        try:
            subs = e.get(f"/api/public_submission/getSubmissionsbyTenderId?tenderId={tid}") or []
            ev = e.get(f"/api/public_evaluation/evaluationDetailByTenderId?id={tid}") if t.get("st") in DECIDED else None
        except Exception as ex:  # noqa: BLE001
            return ("err", tid, str(ex)[:200])
        reg = ""
        if place_fn:
            try:
                reg = place_fn({"name": t.get("name", ""), "org": t.get("org", "")})[0] or ""
            except Exception:
                reg = ""
        time.sleep(0.15)
        return ("ok", tid, parse(tid, t, subs, ev, reg))

    n = errs = 0
    with ThreadPoolExecutor(THREADS) as ex:
        for r in ex.map(one, todo):
            if r is None:
                continue
            if r[0] == "ok":
                store(c, r[2])
                n += 1
            else:
                errs += 1
            STATUS["done"] += 1
            if STATUS["done"] % 25 == 0:
                with _lock:
                    c.commit()
                say(f"Читаю итоги тендеров: {STATUS['done']} из {len(todo)}")
    with _lock:
        c.commit()
    _cache.clear()
    meta_set(c, "last", time.time())
    if errs:
        STATUS["error"] = f"не прочитано {errs} (сайт не ответил) — повторю в следующий раз"
    return n


def run_forever(data_dir: str, place_fn=None, stop: threading.Event | None = None, first_delay=60):
    """Фоновый сборщик: раз в 6 часов. Ошибки не роняют программу — повтор через полчаса."""
    stop = stop or threading.Event()
    if stop.wait(first_delay):
        return
    while not stop.is_set():
        STATUS.update(running=True, error="", log="Обновляю базу рынка…")
        wait = CYCLE
        try:
            collect(data_dir, place_fn, stop, say=lambda m: STATUS.update(log=m))
            STATUS["log"] = "Самопроверка способов расчёта цены…"
            backtest(connect(os.path.join(data_dir, "market.db")))
            STATUS.update(last=time.time(), log="")
        except Exception as ex:  # noqa: BLE001
            STATUS.update(error=f"сбор рынка не получился: {str(ex)[:200]}", log="")
            wait = 1800
        STATUS.update(running=False, next=time.time() + wait)
        if stop.wait(wait):
            return


def status(c) -> dict:
    with _lock:
        n_t, n_ok = c.execute("SELECT COUNT(*), SUM(nbids>0) FROM tenders").fetchone()
        n_p = c.execute("SELECT COUNT(DISTINCT code||'|'||unit) FROM items").fetchone()[0]
    s = dict(STATUS)
    s["last"] = s.get("last") or meta_get(c, "last", 0) or 0
    s.update(tenders=n_t or 0, with_bids=n_ok or 0, products=n_p or 0, auto=meta_get(c, "backtest", {}))
    for k in ("last", "next"):
        s[k + "_s"] = time.strftime("%d.%m %H:%M", time.localtime(s[k])) if s.get(k) else ""
    return s


# ------------------------------------------------------------------ товары
def _rows(c, where="", args=()):
    """Строки «товар × участник»: цена участника за единицу и всё, что нужно для карточки."""
    q = f"""SELECT i.tid, i.lot, i.pos, i.code, i.okgz, i.unit, i.qty, i.plan_unit, i.share, i.n, i.descr,
                   t.date, t.org, t.reg, t.name, t.st, b.company, b.ckey, b.total, b.place, b.win, b.note, o.price, o.model, o.country
            FROM items i JOIN tenders t ON t.tid=i.tid LEFT JOIN bids b ON b.tid=i.tid AND b.lot=i.lot
            LEFT JOIN offers o ON o.tid=i.tid AND o.lot=i.lot AND o.pos=i.pos AND o.ckey=b.ckey {where}"""
    with _lock:
        rows = c.execute(q, args).fetchall()
    out = []
    for (tid, lot, pos, code, okgz, unit, qty, pu, share, n, descr, date, org, reg, tname, st, comp, ck, total, place, win, note,
         oprice, model, country) in rows:
        off = oprice or ((total * share / qty) if (total and qty) else None)   # своя цена участника за единицу, иначе — доля лота
        if off and pu and not (R_LO <= off / pu <= R_HI):
            off = None
        out.append({"tid": tid, "lot": lot, "pos": pos, "key": f"{code}|{unit}", "okgz": okgz, "unit": unit, "qty": qty, "plan": pu, "n": n,
                    "descr": descr, "date": date or "", "org": org, "reg": reg, "tname": tname, "st": st, "company": comp, "ckey": ck,
                    "total": total, "offer": off, "place": place or 0, "win": bool(win), "note": note or "", "exact": n == 1 or bool(oprice),
                    "model": model or "", "country": country or ""})
    return out


def _med(xs):
    xs = [x for x in xs if x]
    return statistics.median(xs) if xs else None


def _r(x, nd=2):
    return None if x is None else round(x, nd)


def _search_where(q: str):
    ws = stems(q)
    codes = re.findall(r"\b\d{8}-\d\b", q or "")
    if codes:
        return "WHERE i.code IN (%s)" % ",".join("?" * len(codes)), tuple(codes)
    if not ws:
        return "", ()
    conds, args = [], []
    for w in ws:
        vs = VARIANTS.get(w, [w])
        conds.append("(" + " OR ".join("i.txt LIKE ?" for _ in vs) + ")")
        args += [f"%{v}%" for v in vs]
    return "WHERE " + " AND ".join(conds), tuple(args)


def summarize(rows: list) -> dict:
    """Сводка по одному товару (строки одного ключа). Цены — по лотам из одного товара, если таких хватает (там цена точная)."""
    tids = {r["tid"] for r in rows}
    orgs_n = len({r["org"] for r in rows})
    if sum(1 for r in rows if r["exact"] and r["win"] and r["offer"]) >= 3:
        rows = [r for r in rows if r["exact"]]
    plans = {(r["tid"], r["lot"]): r["plan"] for r in rows if r["plan"]}
    offers = [r["offer"] for r in rows if r["offer"]]
    wins = [r for r in rows if r["win"] and r["offer"]]
    win_u = [r["offer"] for r in wins]
    ratios = [r["offer"] / r["plan"] for r in wins if r["plan"]]
    recent = sorted(wins, key=lambda r: r["date"], reverse=True)
    rec_u = [r["offer"] for r in recent if r["date"] >= _days_ago(180)]
    pl = sorted(plans.values())
    mixed = bool(pl) and len(pl) >= 4 and pl[int(len(pl) * 0.9) - 1] > 1.6 * pl[int(len(pl) * 0.1)]   # под одним кодом разные товары
    if mixed and ratios:
        advice = _med(pl) * _med(ratios)
    else:
        advice = _med(rec_u) if len(rec_u) >= 3 else _med(win_u)
    lots = defaultdict(list)
    for r in rows:
        if r["offer"]:
            lots[(r["tid"], r["lot"])].append(r)
    dec = [v for v in lots.values() if any(x["win"] for x in v)]
    lowest = sum(1 for v in dec if min(v, key=lambda x: x["offer"])["win"])
    nparts = [len(v) for v in lots.values()]
    off_sorted = sorted(offers)
    p10 = off_sorted[int(len(off_sorted) * 0.1)] if off_sorted else None
    p90 = off_sorted[min(len(off_sorted) - 1, int(len(off_sorted) * 0.9))] if off_sorted else None
    return {"tenders": len(tids), "orgs": orgs_n, "plan": _r(_med(list(plans.values()))),
            "offer": _r(_med(offers)), "offer_lo": _r(p10), "offer_hi": _r(p90), "win": _r(_med(win_u)), "advice": _r(advice),
            "disc": _r((_med(ratios) - 1) * 100, 1) if ratios else None, "parts": _r(statistics.mean(nparts), 1) if nparts else None,
            "lowest": round(100 * lowest / len(dec)) if dec else None, "decided": len(dec), "wins": len(wins),
            "exact": all(r["exact"] for r in rows), "mixed": mixed}


def _days_ago(d):
    return datetime.fromtimestamp(time.time() - d * 86400).strftime("%Y-%m-%d")


def _key_groups(c) -> dict:
    """Каждый товар (код|ед.) → (группа, сколько тендеров). Запоминается до следующего обновления базы."""
    ck = ("__kg",)
    if _cache.get(ck) and time.time() - _cache[ck][0] < 600:
        return _cache[ck][1]
    with _lock:
        names = c.execute("SELECT code, unit, okgz, COUNT(*) FROM items GROUP BY code, unit, okgz").fetchall()
        cnt = dict(((k, u), n) for k, u, n in c.execute("SELECT code, unit, COUNT(DISTINCT tid) FROM items GROUP BY code, unit").fetchall())
    best = {}
    for code, unit, okgz, n in names:
        if (code, unit) not in best or n > best[(code, unit)][1]:
            best[(code, unit)] = (okgz or "", n)
    out = {f"{code}|{unit}": (goodsgroups.group_of(code, nm), cnt.get((code, unit), 0)) for (code, unit), (nm, _) in best.items()}
    _cache[ck] = (time.time(), out)
    return out


def groups(c) -> list:
    """Группы товаров со счётом: сколько разных товаров в каждой."""
    n = Counter(g for g, _ in _key_groups(c).values())
    return [{"id": g, "name": nm, "icon": ic, "n": n[g]} for g, nm, ic in goodsgroups.GROUPS if n[g]]


def products(c, q: str = "", limit: int = 60, grp: str = "") -> dict:
    """Список товаров по запросу: каждый — код ОКГЗ + единица. grp — только одна группа (стройматериалы, канцтовары…)."""
    where, args = _search_where(q)
    kg = _key_groups(c)
    ck = ("__top", limit, grp)
    if not where:   # без запроса — самые частые товары (запоминается до следующего обновления базы)
        if _cache.get(ck) and time.time() - _cache[ck][0] < 600:
            return _cache[ck][1]
        keys = sorted((k for k, (g, _) in kg.items() if not grp or g == grp), key=lambda k: -kg[k][1])[:limit]
        if not keys:
            return {"q": q, "grp": grp, "items": [], "groups": groups(c)}
        rows = _rows(c, "WHERE i.code||'|'||i.unit IN (%s)" % ",".join("?" * len(keys)), tuple(keys))
    else:
        rows = _rows(c, where, args)
    by = defaultdict(list)
    for r in rows:
        if not grp or kg.get(r["key"], ("other",))[0] == grp:
            by[r["key"]].append(r)
    ws = stems(q)
    if ws:   # слово есть в названии или описании самого товара — остальные попали по названию смешанного лота («канцтовары»)
        def own(rs):
            return any(all(any(v in norm(r["okgz"] + " " + r["descr"]) for v in VARIANTS.get(w, [w])) for w in ws) for r in rs)
        mine = {k: rs for k, rs in by.items() if own(rs)}
        if mine:
            by = mine
    out = []
    for k, rs in by.items():
        s = summarize(rs)
        name = Counter(r["okgz"] for r in rs).most_common(1)[0][0] or Counter(r["descr"] for r in rs).most_common(1)[0][0]
        ex = [d for d, _ in Counter(r["descr"] for r in rs if r["descr"]).most_common(2)]
        g = kg.get(k, (goodsgroups.group_of(k.split("|")[0], name),))[0]
        out.append({"key": k, "code": k.split("|")[0], "name": name, "unit": rs[0]["unit"], "examples": ex,
                    "grp": g, "grp_name": goodsgroups.NAMES.get(g, ""), **s})
    def in_name(x):   # слово в самом названии товара — выше тех, где оно только в описании
        return all(any(v in norm(x["name"]) for v in VARIANTS.get(w, [w])) for w in ws) if ws else True
    out.sort(key=lambda x: (not in_name(x), -x["tenders"], -(x["wins"] or 0)))
    res = {"q": q, "grp": grp, "items": out[:limit], "groups": groups(c)}
    if not where:
        _cache[ck] = (time.time(), res)
    return res


_ATTR = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(тб|tb|гб|gb|мб|mb|дюйм\w*|\"|”|мм|см|мл|л|кг|г/м2|г/м²|гр|г|вт|w|ква|квт|мп|мпикс|ггц|ghz|а4|a4|а3|a3)(?![а-яa-z])", re.I)
_CUT = re.compile(r"\.(?=\s|$)|[;:\n(]|,\s|\s[-–—]\s")


def variant(descr: str) -> tuple:
    """Вид товара из описания заказчика: (ключ для группировки, подпись). «Ноутбук HP… 16 ГБ, 512 ГБ» → вид + размеры."""
    d = re.sub(r"\s+", " ", descr or "").strip()
    if not d:
        return "", ""
    head = _CUT.split(d, 1)[0].strip()[:60] or d[:60]
    attrs = []
    for num, u in _ATTR.findall(d):
        if u.lower() in ("мм", "см", "гр", "г", "мб", "mb"):   # размеры и вес деталей только дробят виды
            continue
        a = f"{num.replace(',', '.')} {u.lower().replace('gb', 'гб').replace('tb', 'тб').replace('”', '\"')}"
        a = re.sub(r" (дюйм\w*|\")$", '"', a)
        if a not in attrs:
            attrs.append(a)
        if len(attrs) >= 3:
            break
    label = head + (" · " + ", ".join(attrs) if attrs else "")
    return norm(head) + "|" + ",".join(attrs), label


_JUNK = re.compile(r"вложен|подтвержд|подвержд|соответ|прикреп|приложен|согласно|техническ|характерист|канцтовар|хозяйств|товар|"
                   r"\bтз\b|имеется|^да$|^нет$|^есть$|\d{8}-\d|требован|специфик|описан|см\.|указан|^по\s|гост|договор|стандартн|^нов\w*$|"
                   r"и т\.?\s?д|и другие|принадлежност|^в наличии|^оригинал$|^любой|^любая|^разн", re.I)


def brand(model: str, descr: str = "") -> str:
    """Марка/модель, которую предложил участник. Если он повторил описание заказчика или написал отписку — пусто."""
    m = re.sub(r"\s+", " ", model or "").strip(" .,-:;\"'")
    if not m or len(m) > 80 or _JUNK.search(m):
        return ""
    lat = len(re.findall(r"[A-Za-z]", m))
    if lat < 2 and len(re.findall(r"[А-Яа-яЁё]", m)) < 4:   # «000», «tel», «Б/н»
        return ""
    nm, nd = norm(m), norm(descr)
    if len(nm) > 25 and nd and (nm[:25] in nd or nd[:25] in nm):
        return ""
    if not lat and all(w in nd for w in stems(m)):   # «Бумага А4 класс В» — просто название товара
        return ""
    return m


def _variants(rows: list) -> list:
    v = defaultdict(lambda: {"t": set(), "plan": [], "win": [], "off": [], "brands": Counter(), "label": Counter()})
    for r in rows:
        k, lab = variant(r["descr"])
        if not k:
            continue
        x = v[k]
        x["label"][lab] += 1
        if (r["tid"], r["lot"], r["pos"]) not in x["t"] and r["plan"]:
            x["plan"].append(r["plan"])
        x["t"].add((r["tid"], r["lot"], r["pos"]))
        if r["offer"]:
            x["off"].append(r["offer"])
            if r["win"]:
                x["win"].append(r["offer"])
        b = brand(r["model"], r["descr"] + " " + r["okgz"])
        if b:
            x["brands"][b] += 1
    out = [{"name": x["label"].most_common(1)[0][0], "n": len(x["t"]), "plan": _r(_med(x["plan"])), "win": _r(_med(x["win"])),
            "lo": _r(min(x["off"])) if x["off"] else None, "hi": _r(max(x["off"])) if x["off"] else None,
            "brands": [b for b, _ in x["brands"].most_common(3)]} for x in v.values()]
    return sorted(out, key=lambda x: (-x["n"], -(len(x["brands"]))))[:25]


def _models(rows: list) -> tuple:
    m = defaultdict(lambda: {"n": 0, "w": 0, "p": [], "wp": [], "c": Counter(), "who": Counter()})
    cn = defaultdict(lambda: {"n": 0, "w": 0, "p": []})
    for r in rows:
        if not r["offer"]:
            continue
        if r["country"]:
            y = cn[r["country"]]
            y["n"] += 1
            y["w"] += r["win"]
            y["p"].append(r["offer"])
        b = brand(r["model"], r["descr"] + " " + r["okgz"])
        if not b:
            continue
        x = m[norm(b)]
        x.setdefault("name", Counter())[b] += 1
        x["n"] += 1
        x["w"] += r["win"]
        x["p"].append(r["offer"])
        if r["win"]:
            x["wp"].append(r["offer"])
        if r["country"]:
            x["c"][r["country"]] += 1
        x["who"][r["company"]] += 1
    models = sorted(({"name": x["name"].most_common(1)[0][0], "n": x["n"], "w": x["w"], "price": _r(_med(x["p"])), "win": _r(_med(x["wp"])),
                      "country": ", ".join(k for k, _ in x["c"].most_common(2)), "who": ", ".join(k for k, _ in x["who"].most_common(2))}
                     for x in m.values()), key=lambda x: (-x["n"], -x["w"]))[:25]
    countries = sorted(({"name": k, "n": y["n"], "w": y["w"], "price": _r(_med(y["p"]))} for k, y in cn.items()), key=lambda x: -x["n"])[:10]
    return models, countries


def product(c, key: str) -> dict:
    """Карточка товара: цены, месяцы, победители, заказчики, области, причины отклонения, прошлые тендеры."""
    code, _, unit = key.partition("|")
    rows = _rows(c, "WHERE i.code=? AND i.unit=?", (code, unit))
    if not rows:
        return {"key": key, "none": True}
    s = summarize(rows)
    months = defaultdict(list)
    for r in rows:
        if r["win"] and r["offer"]:
            months[r["date"][:7]].append(r["offer"])
    win_by = defaultdict(lambda: {"n": 0, "w": 0, "p": []})
    for r in rows:
        if r["ckey"] and r["offer"]:
            w = win_by[r["ckey"]]
            w["name"] = r["company"]
            w["n"] += 1
            w["w"] += r["win"]
            w["p"].append(r["offer"])
    winners = sorted(({"name": w["name"], "n": w["n"], "w": w["w"], "price": _r(_med(w["p"]))} for w in win_by.values()),
                     key=lambda x: (-x["w"], -x["n"]))[:12]
    orgs = defaultdict(lambda: {"n": set(), "qty": 0.0, "p": []})
    for r in rows:
        o = orgs[r["org"]]
        if r["tid"] not in o["n"]:
            o["qty"] += r["qty"] or 0
        o["n"].add(r["tid"])
        if r["plan"]:
            o["p"].append(r["plan"])
    customers = sorted(({"org": market.short(k), "n": len(v["n"]), "qty": round(v["qty"]), "plan": _r(_med(v["p"]))} for k, v in orgs.items()),
                       key=lambda x: -x["n"])[:12]
    regs = defaultdict(list)
    for r in rows:
        if r["win"] and r["offer"]:
            regs[r["reg"] or "none"].append(r["offer"])
    regions = sorted(({"reg": k, "n": len(v), "win": _r(_med(v))} for k, v in regs.items()), key=lambda x: -x["n"])
    why = Counter(re.sub(r"\s+", " ", r["note"])[:160] for r in rows if r["note"] and not r["win"])
    tl = {}
    for r in sorted(rows, key=lambda r: r["date"], reverse=True):
        t = tl.setdefault((r["tid"], r["lot"], r["pos"]), {"tid": r["tid"], "date": r["date"], "org": market.short(r["org"]), "name": r["tname"],
                                                 "qty": r["qty"], "plan": r["plan"], "parts": [], "url": egz.view_url(r["tid"])})
        t.setdefault("descr", r["descr"][:300])
        if r["company"] and r["offer"]:
            t["parts"].append({"name": r["company"], "price": _r(r["offer"]), "win": r["win"], "model": brand(r["model"], r["descr"] + " " + r["okgz"]),
                               "country": r["country"]})
    for t in tl.values():
        t["parts"].sort(key=lambda p: (not p["win"], p["price"]))
    models, countries = _models(rows)
    return {"key": key, "code": code, "unit": unit, "name": Counter(r["okgz"] for r in rows).most_common(1)[0][0],
            "variants": _variants(rows), "models": models, "countries": countries,
            "examples": [d for d, _ in Counter(r["descr"] for r in rows if r["descr"]).most_common(4)], **s,
            "months": [{"m": k, "win": _r(_med(v)), "n": len(v)} for k, v in sorted(months.items())][-12:],
            "winners": winners, "customers": customers, "regions": regions,
            "why": [{"text": k, "c": v} for k, v in why.most_common(6)], "list": list(tl.values())[:40]}


def csv_rows(c, q: str = "", grp: str = "") -> list:
    where, args = _search_where(q)
    rows = _rows(c, where, args)
    kg = _key_groups(c)
    gname = lambda r: goodsgroups.NAMES.get(kg.get(r["key"], ("other",))[0], "")
    if grp:
        rows = [r for r in rows if kg.get(r["key"], ("other",))[0] == grp]
    out = [["Дата", "Заказчик", "Объявление", "Группа", "Код ОКГЗ", "Товар", "Описание", "Ед.", "Кол-во", "План за ед.", "Участник",
            "Цена за ед.", "К плану, %", "Победитель", "Место", "Причина отклонения", "Точно / оценка", "Вид", "Марка / модель участника", "Страна"]]
    for r in sorted(rows, key=lambda r: r["date"], reverse=True):
        pct = round((r["offer"] / r["plan"] - 1) * 100, 1) if r["offer"] and r["plan"] else ""
        out.append([r["date"], r["org"], r["tname"], gname(r), r["key"].split("|")[0], r["okgz"], r["descr"], r["unit"], r["qty"], r["plan"],
                    r["company"] or "", _r(r["offer"]) or "", pct, "да" if r["win"] else "", r["place"] or "", r["note"],
                    "точно" if r["exact"] else "оценка", variant(r["descr"])[1], r["model"], r["country"]])
    return out


# ------------------------------------------------------------------ цена для анализа
def _prod_key(p: dict) -> str:
    """Товар из карточки тендера ({'okgz': '30197622-0: Бумага…', 'unit': 'пчк.'}) → ключ базы."""
    code = (p.get("okgz") or "").split(":")[0].strip()
    return f"{code}|{(p.get('unit') or '').strip()}" if code else ""


def _by_key(c, key):
    if key not in _cache:
        code, _, unit = key.partition("|")
        _cache[key] = summarize(_rows(c, "WHERE i.code=? AND i.unit=?", (code, unit))) if code else None
        if len(_cache) > 3000:
            _cache.clear()
    return _cache[key]


def _single(c, where="", args=()):
    """Лоты из одного товара с ценой победителя, по дате: (ключ, кол-во, план за ед., дата, заказчик, сумма победителя)."""
    with _lock:
        return c.execute(f"""SELECT i.code||'|'||i.unit, i.qty, i.plan_unit, t.date, t.org, b.total
                             FROM items i JOIN tenders t ON t.tid=i.tid JOIN bids b ON b.tid=i.tid AND b.lot=i.lot AND b.win=1
                             WHERE i.n=1 AND i.qty>0 AND i.plan_unit>0 AND b.total>0 {where} ORDER BY t.date""", args).fetchall()


def _ok_ratio(total, plan):
    return plan > 0 and R_LO <= total / plan <= R_HI


def _org_ratio(c, org):
    """Обычное снижение у этого заказчика (последние 15 лотов)."""
    k = ("__org", org)
    if k not in _cache:
        rs = [tot / (pu * q) for _, q, pu, _, _, tot in _single(c, "AND t.org=?", (org,)) if _ok_ratio(tot, pu * q)]
        _cache[k] = statistics.median(rs[-15:]) if len(rs) >= 2 else None
    return _cache[k]


def _all_ratio(c):
    """Обычное снижение на всём рынке (последние 300 лотов)."""
    k = ("__all",)
    if k not in _cache:
        rs = [tot / (pu * q) for _, q, pu, _, _, tot in _single(c) if _ok_ratio(tot, pu * q)]
        _cache[k] = statistics.median(rs[-300:]) if len(rs) >= 20 else None
    return _cache[k]


def _key_hist(c, key):
    """По товару: [(план за ед., цена победителя за ед., снижение)] по дате."""
    k = ("__hist", key)
    if k not in _cache:
        code, _, unit = key.partition("|")
        _cache[k] = [(pu, tot / q, tot / (pu * q)) for _, q, pu, _, _, tot in _single(c, "AND i.code=? AND i.unit=?", (code, unit))
                     if _ok_ratio(tot, pu * q)]
    return _cache[k]


def predict(hist, org_r, all_r, plan, qty=0.0, plan_unit=0.0) -> dict:
    """Все способы сразу (одинаково и в анализе, и в самопроверке). hist — история товара до этого лота."""
    P = {}
    if len(hist) >= 2:
        P["ratio"] = statistics.median([r for _, _, r in hist[-15:]]) * plan
        if qty and plan_unit:   # цена за единицу — только по прошлым закупкам того же товара (план за ед. отличается не больше чем на четверть)
            sim = [u for pu, u, _ in hist if 0.8 <= pu / plan_unit <= 1.25]
            if len(sim) >= 2:
                P["unit"] = statistics.median(sim[-15:]) * qty
    if org_r:
        P["org"] = org_r * plan
    if all_r:
        P["all"] = all_r * plan
    base = [P[k] for k in ("ratio", "org", "all") if k in P]
    if base:
        P["mix"] = statistics.median(base + ([P["unit"]] if "unit" in P else []))
    return P


def lot_advice(c, lot: dict, org: str = "") -> dict | None:
    """Советуемая цена лота по своей базе. Считает всеми способами и берёт тот, что лучше всех попадал на прошлых тендерах
    (самопроверка); если для него не хватает данных — «смешанный» (середина по товару, заказчику и рынку)."""
    plan = _num(lot.get("plan") or lot.get("amount"))
    if not plan:
        return None
    prods = [p for p in lot.get("products") or [] if p.get("okgz")]
    keys = [_prod_key(p) for p in prods] if prods else []
    if not keys:   # товаров нет (другие сайты) — товар по названию лота
        k = match_name(c, lot.get("name", ""))
        keys = [k] if k else []
    hist = []
    for k in keys:
        hist += _key_hist(c, k)
    qty = _num(prods[0].get("qty")) if len(prods) == 1 else 0.0
    P = predict(hist, _org_ratio(c, org) if org else None, _all_ratio(c), plan, qty, plan / qty if qty else 0.0)
    if not hist or "mix" not in P:
        return None
    best = (meta_get(c, "backtest", {}) or {}).get("best") or "mix"
    how = best if best in P else "mix"
    adv = P[how]
    items = []
    for k in keys:
        s = _by_key(c, k)
        if s:
            items.append({"name": (_idx["info"].get(k) or {}).get("name", "") or k.split("|")[0], "unit": k.split("|", 1)[1], "qty": qty,
                          "win": s.get("advice"), "plan": s.get("plan"), "disc": s.get("disc"), "n": s["decided"], "mixed": s.get("mixed")})
    return {"advice": round(adv, -1) if adv >= 1000 else round(adv, 2), "how": how, "n": len(hist), "by_name": not prods,
            "disc": _r((adv / plan - 1) * 100, 1), "items": items,
            "ways": {m: _r((v / plan - 1) * 100, 1) for m, v in P.items()}}


# ------------------------------------------------------------------ самопроверка
def backtest(c, max_lots: int = 3000) -> dict:
    """Какой способ дал бы цену победителя точнее на прошлых тендерах (считая только то, что было известно раньше).
    «Попал» — от 10 % ниже до 3 % выше цены победителя."""
    rows = _single(c)
    hist, org_r, all_r = defaultdict(list), defaultdict(list), []
    stat = defaultdict(lambda: {"n": 0, "hit": 0, "err": []})
    start = max(0, len(rows) - max_lots)
    for idx, (key, qty, pu, date, org, total) in enumerate(rows):
        plan = pu * qty
        if not _ok_ratio(total, plan):
            continue
        r = total / plan
        if idx >= start:
            P = predict(hist[key], statistics.median(org_r[org][-15:]) if len(org_r[org]) >= 2 else None,
                        statistics.median(all_r[-300:]) if len(all_r) >= 20 else None, plan, qty, pu)
            for m, p in P.items():
                g = (p - total) / total
                s = stat[m]
                s["n"] += 1
                s["hit"] += HIT_LO <= g <= HIT_HI
                s["err"].append(abs(g))
        hist[key].append((pu, total / qty, r))
        org_r[org].append(r)
        all_r.append(r)
    out = {m: {"n": s["n"], "hit": round(100 * s["hit"] / s["n"]), "err": round(100 * statistics.median(s["err"]), 1)}
           for m, s in stat.items() if s["n"]}
    cand = [m for m in out if out[m]["n"] >= max(20, len(rows) // 20) and m != "all" and m != "org"]   # нужен ответ по товару
    best = max(cand, key=lambda m: (out[m]["hit"], -out[m]["err"])) if cand else "mix"
    res = {"methods": out, "best": best, "time": time.strftime("%d.%m.%Y %H:%M"), "lots": len(rows)}
    meta_set(c, "backtest", res)
    _cache.clear()
    return res


METHOD_RU = {"unit": "по цене за единицу того же товара", "ratio": "по снижению от плана для этого товара",
             "org": "по снижению у этого заказчика", "all": "по общему снижению на рынке",
             "mix": "по середине трёх оценок (товар, заказчик, весь рынок)"}


# ------------------------------------------------------------------ пометка в поиске
_idx = {"t": 0, "words": {}, "info": {}}


def _index(c):
    """Справочник «основа слова → товары» по названиям ОКГЗ (для пометки в списке поиска). Раз в 10 минут."""
    if time.time() - _idx["t"] < 600:
        return _idx
    with _lock:
        rows = c.execute("""SELECT i.code||'|'||i.unit k, i.okgz, COUNT(DISTINCT i.tid) FROM items i GROUP BY k, i.okgz""").fetchall()
    words, info = defaultdict(set), {}
    for k, okgz, n in rows:
        st = set(stems(okgz))
        if not st or n < 5:
            continue
        if k not in info or info[k]["n"] < n:
            info[k] = {"stems": st, "n": n, "name": okgz}
        for w in st:
            words[w].add(k)
    _idx.update(t=time.time(), words=words, info=info)
    return _idx


def match_name(c, name: str) -> str:
    """Товар базы по названию тендера или лота: все слова названия ОКГЗ есть в названии; из подходящих — самый точный."""
    ix = _index(c)
    ns = set(stems(name))
    cand = set()
    for w in ns:
        cand |= ix["words"].get(w, set())
    best = ""
    for k in cand:
        i = ix["info"][k]
        if i["stems"] <= ns and (not best or (len(i["stems"]), i["n"]) > (len(ix["info"][best]["stems"]), ix["info"][best]["n"])):
            best = k
    return best


def tender_mark(c, t: dict) -> dict | None:
    """Пометка для списка поиска: «план выше рынка на 12 %» (если известны товары) или «рынок: обычно −8 %»."""
    det = t.get("detail") or {}
    over = []
    for L in det.get("lots") or []:
        ps = L.get("products") or []
        if len(ps) == 1 and _num(ps[0].get("qty")) and _num(L.get("amount")):
            s = _by_key(c, _prod_key(ps[0]))
            if s and s.get("advice") and s["decided"] >= 3 and not s.get("mixed"):
                over.append(_num(L["amount"]) / _num(ps[0]["qty"]) / s["advice"] - 1)
    if over:
        o = round(100 * statistics.median(over))
        if o >= 5:
            return {"t": f"план выше рынка на {o} %", "good": True}
        if o <= -5:
            return {"t": f"план ниже рынка на {abs(o)} %", "good": False}
        return {"t": "план как на рынке", "good": False}
    best = match_name(c, t.get("name", ""))
    if not best:
        return None
    s = _by_key(c, best)
    if not s or s.get("disc") is None or s["decided"] < 5:
        return None
    return {"t": f"рынок: обычно {str(s['disc']).replace('.', ',')} % от плана", "good": s["disc"] <= -8, "key": best}
