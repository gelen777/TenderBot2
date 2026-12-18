"""Рынок и точность.

После вскрытия программа сверяет советуемую цену анализа с итогом (кто победил и за сколько) и копит базу:
цены всех участников по каждому лоту, снижение от плана по товарам, кому чаще отдаёт заказчик и за что отклоняет.
Хранится в data/market.json и не пропадает, даже если тендер убрали из слежки.

«Верно» — советуемая цена была бы первой (не выше цены победителя) или выше неё не больше чем на 3 %.
Анализ, сделанный уже после вскрытия, в точность не идёт (он видел итоги) — показывается отдельно.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from datetime import datetime

OK_GAP = 0.03          # до 3 % выше цены победителя — «верно»
CHEAP_GAP = 0.10       # ниже победителя больше чем на 10 % — «выиграли бы, но можно было дороже»
MONTHS = {"янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12}
FORMS = [(r"общество с ограниченной ответственностью", "ОсОО"), (r"открытое акционерное общество", "ОАО"),
         (r"закрытое акционерное общество", "ЗАО"), (r"индивидуальный предприниматель", "ИП"),
         (r"государственное предприятие", "ГП"), (r"муниципальное предприятие", "МП")]
PLACE_MARK = re.compile(r"(?i)^(подтвержден\w*|присвоено \d+ место|\d+ место|победител\w*|)$")


def _num(x):
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def when(s) -> float:
    """Дата из «25.11.2026 10:00», «2026-12-17» или «25 ноя 2026 10:00:00» → секунды (0 — не понять)."""
    s = str(s or "")
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\D+(\d{1,2}):(\d{2}))?", s)
    if m:
        d, mo, y, h, mi = m.groups()
        return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0)).timestamp()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return datetime(int(m[1]), int(m[2]), int(m[3])).timestamp()
    m = re.search(r"(\d{1,2})\s+([а-я]{3})[а-я]*\.?\s+(\d{4})(?:\D+(\d{1,2}):(\d{2}))?", s.lower())
    if m and m[2] in MONTHS:
        return datetime(int(m[3]), MONTHS[m[2]], int(m[1]), int(m[4] or 0), int(m[5] or 0)).timestamp()
    return 0.0


def short(name: str) -> str:
    """«Общество с ограниченной ответственностью "Кош-Тамчы" (4410…)» → «ОсОО "Кош-Тамчы"»."""
    s = re.sub(r"\s*\(\d{6,}\)\s*$", "", str(name or "")).strip()
    for rx, ab in FORMS:
        s = re.sub(rx, ab + " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def key(name: str) -> str:
    """Ключ участника для склейки разных написаний: без формы собственности, кавычек, ИНН и пробелов."""
    s = short(name).lower().replace("ё", "е")
    s = re.sub(r"^(осоо|оао|зао|ип|гп|мп)\s+", "", s)
    return re.sub(r"[^a-zа-яөүң0-9]+", "", s)


def _lots(rec: dict) -> list[dict]:
    """Лоты из протокола вскрытия и итогов: план, цены всех участников, победитель, причины отклонения."""
    op, ev = rec.get("opening") or {}, rec.get("evaluation") or {}
    lots: dict[str, dict] = {}
    order: list[str] = []

    def lot(lid, name=""):
        lid = str(lid or name or "?")
        if lid not in lots:
            lots[lid] = {"lot": lid, "name": name, "plan": 0.0, "parts": [], "winner": "", "price": 0.0, "cancel": "", "evaluated": False}
            order.append(lid)
        if name and not lots[lid]["name"]:
            lots[lid]["name"] = name
        return lots[lid]

    for p in op.get("participants") or []:
        for pl in p.get("lots") or []:
            L = lot(pl.get("lot"), pl.get("lot_name", ""))
            pr = _num(pl.get("price"))
            L["parts"].append({"name": short(p.get("name")), "key": key(p.get("name")), "price": pr, "place": 0,
                               "win": False, "mark": "", "me": bool(p.get("me"))})
    for el in ev.get("lots") or []:
        L = lot(el.get("lot"), el.get("name", ""))
        L["plan"] = _num(el.get("plan")) or L["plan"]
        L["cancel"] = el.get("cancel") or ""
        L["evaluated"] = True
        for w in el.get("winners") or []:
            nm = w.get("name") or ""
            if not nm or nm == "Отменён":
                continue
            k = key(nm)
            pp = next((x for x in L["parts"] if x["key"] == k), None)
            if pp is None:
                pp = {"name": short(nm), "key": k, "price": 0.0, "place": 0, "win": False, "mark": "", "me": bool(w.get("me"))}
                L["parts"].append(pp)
            pp.update(place=int(w.get("place") or 0), win=bool(w.get("win")), mark=(w.get("mark") or "").strip())
            if w.get("win"):
                L["winner"] = pp["name"]
        win = next((x for x in L["parts"] if x["win"]), None)
        L["price"] = _num(el.get("price")) or (win["price"] if win else 0.0)
    for L in lots.values():
        if not L["evaluated"]:   # итогов ещё нет — лидер по вскрытию (самая низкая цена)
            pr = [x for x in L["parts"] if x["price"] > 0]
            if pr:
                b = min(pr, key=lambda x: x["price"])
                L["price"], L["winner"] = b["price"], b["name"] + " (по вскрытию)"
    return sorted((lots[k] for k in order), key=lambda L: (re.sub(r"\d+", lambda m: m[0].zfill(6), L["lot"])))


def _nm(s):
    return re.sub(r"[^a-zа-яөүң0-9]+", "", str(s or "").lower().replace("ё", "е"))


def verdict(advice: float, win: float) -> dict | None:
    if not advice or not win:
        return None
    gap = (advice - win) / win
    if gap <= 0:
        txt = "выиграли бы" + (f" (на {round(-gap * 100)}% ниже — можно было дороже)" if -gap > CHEAP_GAP else "")
        return {"ok": True, "gap": round(gap * 100, 1), "text": txt}
    if gap <= OK_GAP:
        return {"ok": True, "gap": round(gap * 100, 1), "text": f"верно (выше победителя на {round(gap * 100, 1)}%)"}
    return {"ok": False, "gap": round(gap * 100, 1), "text": f"промах {round(gap * 100)}%"}


def ingest(db: dict, tid: str, rec: dict, an: dict | None, extra: dict) -> bool:
    """Записать/обновить тендер в базе. extra: reg, city, cats, amount. Возвращает True, если что-то есть."""
    lots = _lots(rec)
    if not lots:
        return False
    if len(lots) == 1 and not lots[0]["plan"]:
        lots[0]["plan"] = _num(extra.get("amount"))
    alots = [L for L in (an or {}).get("lots") or [] if isinstance(L, dict)]
    if alots:
        by_name = {_nm(a.get("name")): a for a in alots if a.get("name")}
        for i, L in enumerate(lots):
            a = by_name.get(_nm(L["name"])) if len(alots) > 1 else None
            if a is None:   # по названию не нашли — по порядку (лоты отсортированы по номеру)
                a = alots[i] if len(alots) == len(lots) else (alots[0] if len(lots) == 1 and len(alots) == 1 else None)
            if not a:
                continue
            L["plan"] = L["plan"] or _num(a.get("plan"))
            L["advice"] = _num(a.get("advice"))
            if not L["cancel"]:
                L["verdict"] = verdict(L["advice"], L["price"])
    opened = when((rec.get("opening") or {}).get("date")) or when(rec.get("deadline"))
    atime = when((an or {}).get("time"))
    db.setdefault("tenders", {})[tid] = {
        "tid": tid, "name": rec.get("name", ""), "org": rec.get("org", ""), "number": rec.get("number", ""), "url": rec.get("url", ""),
        "reg": extra.get("reg", ""), "city": extra.get("city", ""), "cats": extra.get("cats") or [],
        "opened": opened, "date": time.strftime("%d.%m.%Y", time.localtime(opened)) if opened else "",
        "evaluated": any(L["evaluated"] for L in lots), "lots": lots,
        "analysis": {"time": (an or {}).get("time", ""), "late": bool(atime and opened and atime >= opened)} if alots else None,
        "upd": time.time()}
    return True


def ingest_history(db: dict, an: dict, extra_of) -> int:
    """Прошлые тендеры, которые анализ нашёл на Портале ЭГЗ (победитель и его цена) — тоже в базу."""
    n = 0
    for s in (an or {}).get("similar") or []:
        u = s.get("url") or ""
        if not u or not s.get("winner") or not _num(s.get("price")):
            continue
        hid = "h:" + u.rsplit("/", 1)[-1]
        if hid in db.setdefault("tenders", {}):
            continue
        t = {"name": s.get("name", ""), "org": s.get("org", "")}
        ex = extra_of(t)
        db["tenders"][hid] = {"tid": hid, "name": t["name"], "org": t["org"], "url": u, "number": "", "reg": ex.get("reg", ""),
                              "city": ex.get("city", ""), "cats": ex.get("cats") or [], "opened": when(s.get("date")), "date": s.get("date", ""),
                              "evaluated": True, "history": True, "analysis": None, "upd": time.time(),
                              "lots": [{"lot": "1", "name": t["name"], "plan": _num(s.get("plan")), "price": _num(s.get("price")),
                                        "winner": short(s["winner"]), "cancel": "", "evaluated": True, "n_parts": int(s.get("parts") or 0),
                                        "parts": [{"name": short(s["winner"]), "key": key(s["winner"]), "price": _num(s.get("price")),
                                                   "place": 1, "win": True, "mark": "", "me": False}]}]}
        n += 1
    return n


def _disc(L):
    return (L["price"] / L["plan"] - 1) * 100 if L.get("plan") and L.get("price") and not L.get("cancel") else None


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _words(q):
    return [w[:max(3, len(w) - 2)] for w in re.findall(r"[a-zа-яёөүң0-9]{3,}", (q or "").lower().replace("ё", "е"))]


def summary(db: dict, q: str = "", reg: str = "") -> dict:
    T = [t for t in (db.get("tenders") or {}).values() if not reg or t.get("reg") == reg]
    # ---- точность
    checks, late = [], []
    for t in T:
        for L in t["lots"]:
            v = L.get("verdict")
            if not v:
                continue
            pr = sorted(p["price"] for p in L["parts"] if p["price"] > 0)
            second = next((x for x in pr if x > L["price"]), 0.0)   # следующая цена после победителя
            row = {"tid": t["tid"], "name": L["name"] or t["name"], "org": t["org"], "date": t["date"], "opened": t["opened"],
                   "advice": L["advice"], "win": L["price"], "winner": L["winner"], "plan": L.get("plan") or 0, **v,
                   "diff": round(L["advice"] - L["price"]),                                   # наша цена минус цена победителя, сом
                   "second": second, "spread": round(second - L["price"]) if second else None,  # разрыв 1-го и 2-го места
                   "spread_pct": round((second / L["price"] - 1) * 100, 1) if second else None, "n_parts": len(pr)}
            (late if (t.get("analysis") or {}).get("late") else checks).append(row)
    checks.sort(key=lambda r: -r["opened"])
    late.sort(key=lambda r: -r["opened"])
    by_org = defaultdict(list)
    for r in checks:
        by_org[r["org"]].append(r)
    acc = {"n": len(checks), "ok": sum(r["ok"] for r in checks),
           "miss": _avg([abs(r["gap"]) for r in checks]),
           "by_org": sorted(({"org": o, "n": len(rs), "ok": sum(r["ok"] for r in rs)} for o, rs in by_org.items()), key=lambda x: -x["n"])[:30],
           "last": checks[:40], "late": late[:20]}
    acc["pct"] = round(acc["ok"] * 100 / acc["n"]) if acc["n"] else None
    now = time.localtime()

    def period(rs):
        n = len(rs)
        return {"n": n, "ok": sum(r["ok"] for r in rs), "pct": round(sum(r["ok"] for r in rs) * 100 / n) if n else None,
                "gap": _avg([abs(r["gap"]) for r in rs]), "som": round(sum(abs(r["diff"]) for r in rs) / n) if n else None,
                "spread": _avg([r["spread_pct"] for r in rs])}
    mon = [r for r in checks if r["opened"] and time.localtime(r["opened"])[:2] == now[:2]]
    yr = [r for r in checks if r["opened"] and time.localtime(r["opened"])[0] == now[0]]
    acc["periods"] = [{"name": "Этот месяц", **period(mon)}, {"name": "Этот год", **period(yr)}, {"name": "Всё время", **period(checks)}]
    # ---- цены по товарам
    words = _words(q)
    lots = []
    for t in T:
        for L in t["lots"]:
            if L.get("cancel") or not L.get("price"):
                continue
            txt = (L["name"] + " " + t["name"]).lower().replace("ё", "е")
            if words and not all(w in txt for w in words):
                continue
            n_p = max(len([p for p in L["parts"] if p["price"] > 0]), L.get("n_parts") or 0)
            lots.append({"t": t, "L": L, "disc": _disc(L), "n": n_p})
    by_cat = defaultdict(list)
    for x in lots:
        for c in (x["t"]["cats"] or ["Другое"])[:2]:
            by_cat[c].append(x)
    goods = []
    for c, xs in by_cat.items():
        ds = [x["disc"] for x in xs if x["disc"] is not None]
        goods.append({"name": c, "n": len(xs), "disc": _avg(ds), "min": round(min(ds), 1) if ds else None,
                      "max": round(max(ds), 1) if ds else None, "parts": _avg([x["n"] for x in xs if x["n"]])})
    goods.sort(key=lambda g: -g["n"])
    ds = [x["disc"] for x in lots if x["disc"] is not None]
    price = {"q": q, "n": len(lots), "disc": _avg(ds), "parts": _avg([x["n"] for x in lots if x["n"]]), "goods": goods[:30],
             "lots": [{"name": x["L"]["name"] or x["t"]["name"], "org": x["t"]["org"], "date": x["t"]["date"], "plan": x["L"].get("plan") or 0,
                       "price": x["L"]["price"], "winner": x["L"]["winner"], "disc": None if x["disc"] is None else round(x["disc"], 1),
                       "parts": sorted([{"name": p["name"], "price": p["price"], "win": p["win"], "me": p["me"]} for p in x["L"]["parts"] if p["price"] > 0],
                                       key=lambda p: p["price"])[:10]}
                      for x in sorted(lots, key=lambda x: -x["t"]["opened"])[:60]] if words else []}
    # ---- заказчики
    orgs = defaultdict(lambda: {"n": 0, "lots": 0, "disc": [], "lowest": 0, "ev": 0, "win": Counter(), "why": Counter(), "cats": Counter()})
    for t in T:
        o = orgs[t["org"] or "—"]
        o["n"] += 1
        o["cats"].update(t["cats"][:2])
        for L in t["lots"]:
            o["lots"] += 1
            if L.get("cancel"):
                o["why"]["Лот отменён: " + re.sub(r"(?i)^лот\s*№?\s*\d+\s*", "", L["cancel"])[:80]] += 1
                continue
            o["disc"].append(_disc(L))
            if L.get("evaluated") and L.get("winner") and not t.get("history"):
                o["ev"] += 1
                pr = [p["price"] for p in L["parts"] if p["price"] > 0]
                w = next((p for p in L["parts"] if p["win"]), None)
                if w and pr and w["price"] and w["price"] <= min(pr):
                    o["lowest"] += 1
            if L.get("winner") and "(по вскрытию)" not in L["winner"]:
                o["win"][L["winner"]] += 1
            for p in L["parts"]:
                m = p.get("mark") or ""
                if m and not PLACE_MARK.match(m):
                    o["why"][m[:90]] += 1
    org_list = [{"org": k, "n": v["n"], "lots": v["lots"], "disc": _avg(v["disc"]), "lowest": v["lowest"], "ev": v["ev"],
                 "winners": [{"name": n, "c": c} for n, c in v["win"].most_common(6)],
                 "why": [{"text": n, "c": c} for n, c in v["why"].most_common(6)], "cats": [c for c, _ in v["cats"].most_common(3)]}
                for k, v in orgs.items()]
    org_list.sort(key=lambda x: -x["n"])
    # ---- участники
    P = defaultdict(lambda: {"name": "", "n": 0, "win": 0, "disc": [], "cats": Counter(), "regs": Counter(), "orgs": Counter(), "me": False})
    for t in T:
        for L in t["lots"]:
            for p in L["parts"]:
                if not p["key"]:
                    continue
                x = P[p["key"]]
                x["name"] = x["name"] or p["name"]
                x["me"] = x["me"] or p["me"]
                x["n"] += 1
                x["win"] += 1 if p["win"] else 0
                if p["price"] and L.get("plan"):
                    x["disc"].append((p["price"] / L["plan"] - 1) * 100)
                x["cats"].update(t["cats"][:2])
                if t.get("reg"):
                    x["regs"][t["reg"]] += 1
                x["orgs"][t["org"]] += 1
    parts = [{"name": v["name"], "n": v["n"], "win": v["win"], "disc": _avg(v["disc"]), "me": v["me"],
              "cats": [c for c, _ in v["cats"].most_common(3)], "regs": [c for c, _ in v["regs"].most_common(2)],
              "orgs": [c for c, _ in v["orgs"].most_common(3)]} for v in P.values()]
    parts.sort(key=lambda x: (-x["n"], -x["win"]))
    return {"acc": acc, "price": price, "orgs": org_list[:80], "parts": parts[:120],
            "total": {"tenders": len(T), "lots": sum(len(t["lots"]) for t in T), "own": sum(1 for t in T if not t.get("history"))}}


def hint(db: dict, org: str, name: str) -> str:
    """Подсказка к анализу из своей базы: как снижают у этого заказчика и по похожему товару."""
    T = list((db.get("tenders") or {}).values())
    out = []
    od = [_disc(L) for t in T if org and t["org"] == org for L in t["lots"]]
    od = [x for x in od if x is not None]
    if od:
        out.append(f"у этого заказчика в вашей базе {len(od)} лот(ов), снижают в среднем {abs(_avg(od))}%")
    ws = _words(name)[:3]
    if ws:
        gd = [_disc(L) for t in T for L in t["lots"] if sum(w in (L["name"] + " " + t["name"]).lower() for w in ws) >= min(2, len(ws))]
        gd = [x for x in gd if x is not None]
        if len(gd) >= 2:
            out.append(f"по похожему товару — {len(gd)} лот(ов), в среднем {abs(_avg(gd))}% ниже плана")
    return "; ".join(out)
