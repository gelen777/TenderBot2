"""Анализ тендера: какая продукция, по какой цене обычно побеждают, кто участвует у заказчика и как часто выигрывает,
что заказчик покупал раньше и как вы выступали у него.

Источник — открытые итоги Портала ЭГЗ (goszakupki.okmot.kg): все вскрытые и завершённые тендеры с участниками,
ценами и победителями. Список прошлых тендеров хранится в data/egz_hist.json (обновляется раз в 12 часов),
участники и победители — в data/egz_hist_det.json (завершённые больше не меняются, читаются один раз).
"""
from __future__ import annotations

import json
import os
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import egz
import results

STATUSES = ["PROTOCOL_OPENED", "EVALUATION_APPLIED_BY_PROCUREMENT", "EVALUATION_COMPLATED",
            "EVALUATION_FIRST_PACKAGE_PUBLISHED", "EVALUATION_FIRST_STAGE_COMPLETED", "EVALUATION_SECOND_PACKAGE_OPENED",
            "EVALUATION_SECOND_STAGE_COMPLETED", "EVALUATION_THIRD_STAGE_COMPLETED", "WAITING_SIGN_CONTRACT",
            "CONTRACT_SIGNED", "FRAMEWORK_CONTRACT_SIGNED"]
FINAL = {"CONTRACT_SIGNED", "FRAMEWORK_CONTRACT_SIGNED"}
DECIDED = FINAL | {"WAITING_SIGN_CONTRACT", "EVALUATION_COMPLATED", "EVALUATION_APPLIED_BY_PROCUREMENT"}

STOP = set("""поставка поставки приобретение приобретения закупка закупки закуп услуги услуга услуг работы работ работа
выполнение оказание товар товары товаров нужд нужды для по на из при под без над всех года году годы период периода
пользования обеспечения обеспечение учреждения учреждение отдела отдел района район области область города город
ремонт текущий текущего прочие прочих разные разных различные различных материалы материалов средства средств
также другие других номер лот лота лоты кыргызской республики республика кр мэрии мэрия айыл аймак окмоту
покупка покупки здания зданий зданиях установкой установка нужно необходимых необходимые""".split())
LEGAL_SHORT = [(r"общество с ограниченной ответственностью|общество с ограниченной ответственност\w*", "ОсОО"),
               (r"индивидуальный предприниматель", "ИП"), (r"открытое акционерное общество", "ОАО"),
               (r"закрытое акционерное общество", "ЗАО"), (r"частный предприниматель", "ЧП")]


def short_name(n: str) -> str:
    n = re.sub(r"\s+", " ", n or "").strip()
    for rx, sh in LEGAL_SHORT:
        n = re.sub(rx, sh, n, flags=re.I)
    return n


def fm(x) -> str:
    return f"{round(x):,}".replace(",", " ")
SIM_MAX = 60          # сколько похожих тендеров читать
MONTHS = 12


def _now():
    return time.strftime("%d.%m.%Y %H:%M")


ENDS = sorted("""ами ями ого его ому ему ыми ими ых их ой ей ий ый ая яя ое ее ые ие ую юю ов ев ам ям ах ях ом ем а я о е ы и у ю ь""".split(), key=len, reverse=True)
ALIAS = {"угол": "угл", "уголн": "угл"}


def stem(w: str) -> str:
    for e in ENDS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            w = w[:-len(e)]
            break
    w = w[:6]
    return ALIAS.get(w, w)


def words(text: str) -> list:
    return [stem(w) for w in re.findall(r"[a-zа-яөүң0-9]+", (text or "").lower().replace("ё", "е"))
            if len(w) >= 4 and w not in STOP and not w.isdigit()]


def stems(text: str) -> set:
    return set(words(text))


def _date(s):
    try:
        return datetime.strptime((s or "")[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _load(f, d):
    try:
        return json.load(open(f, encoding="utf-8"))
    except Exception:
        return d


def _save(f, o):
    tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(o, fh, ensure_ascii=False)
    os.replace(tmp, f)


_lock = threading.Lock()


class History:
    def __init__(self, data_dir: str):
        self.f_list = os.path.join(data_dir, "egz_hist.json")
        self.f_det = os.path.join(data_dir, "egz_hist_det.json")
        self.e = egz.Egz()

    # ---------- список прошлых тендеров
    def items(self, say=lambda m: None, max_age=12 * 3600) -> dict:
        with _lock:
            c = _load(self.f_list, {})
            if c.get("items") and time.time() - c.get("ts", 0) < max_age:
                return c["items"]
            say("Загружаю список прошлых тендеров с Портала ЭГЗ…")
            first = self._page(0)
            pages = int(first.get("totalPages") or 1)
            got = list(first.get("content") or [])
            done = [1]

            def one(pg):
                try:
                    r = self._page(pg).get("content") or []
                except Exception:
                    r = []
                done[0] += 1
                say(f"Список прошлых тендеров: страница {done[0]} из {pages}")
                return r
            with ThreadPoolExecutor(6) as ex:
                for r in ex.map(one, range(1, pages)):
                    got += r
            items = dict(c.get("items") or {})
            for t in got:
                tid = str(t.get("id") or "")
                if not tid:
                    continue
                items[tid] = {"num": str(t.get("number") or ""), "name": (t.get("name") or "").strip(),
                              "org": (t.get("companyName") or "").strip(), "inn": str(t.get("companyInn") or ""),
                              "total": float(t.get("total") or 0), "date": (t.get("dateContest") or "")[:10],
                              "st": t.get("status") or "", "lots": [(l.get("name") or "").strip() for l in t.get("lots") or []][:30]}
            _save(self.f_list, {"ts": time.time(), "items": items})
            return items

    def _page(self, pg):
        r = self.e.s.post(self.e.base + f"/api/public_search/searchExtended?first={pg}&rows=100", json={"status": STATUSES}, timeout=60)
        r.raise_for_status()
        return r.json()

    # ---------- участники и победители
    def details(self, ids: list, items: dict, say=lambda m: None) -> dict:
        with _lock:
            det = _load(self.f_det, {})
        todo = [i for i in ids if i not in det or not (det[i].get("final") or
                                                       (det[i].get("ts", 0) > time.time() - 86400 and items.get(i, {}).get("st") not in FINAL))]
        n = [0]

        def one(tid):
            rec = {"parts": [], "win": [], "ts": time.time(), "final": items.get(tid, {}).get("st") in FINAL}
            try:
                subs = self.e.get(f"/api/public_submission/getSubmissionsbyTenderId?tenderId={tid}") or []
                for s in subs:
                    lots = s.get("lots") or []
                    rec["parts"].append({"n": (s.get("companyName") or "").strip(), "inn": str(s.get("companyInn") or ""),
                                         "p": round(sum(float(l.get("totalAmount") or 0) for l in lots if not l.get("priceHidden")), 2)})
                if items.get(tid, {}).get("st") in DECIDED:
                    ev = self.e.get(f"/api/public_evaluation/evaluationDetailByTenderId?id={tid}") or {}
                    for d in ev.get("evaluationDetails") or []:
                        if d.get("position") == 1 and d.get("took") is not False:
                            rec["win"].append({"lot": (d.get("lotName") or "").strip(), "n": (d.get("companyName") or "").strip(),
                                               "plan": float(d.get("amount") or 0), "p": float(d.get("submissionAmount") or 0)})
                rec["ok"] = True
            except Exception as e:  # noqa: BLE001
                rec["err"] = str(e)[:200]
            n[0] += 1
            say(f"Читаю участников и победителей: {n[0]} из {len(todo)}")
            return tid, rec
        if todo:
            with ThreadPoolExecutor(8) as ex:
                got = list(ex.map(one, todo))
            with _lock:
                det = _load(self.f_det, {})
                for tid, rec in got:
                    if rec.get("ok") or tid not in det:
                        det[tid] = rec
                _save(self.f_det, det)
        return det


# ---------------------------------------------------------------- анализ
def _median(xs):
    return statistics.median(xs) if xs else None


def _pct(r):
    return None if r is None else round((r - 1) * 100)


def _same_org(a: str, b: str) -> bool:
    na, nb = results.norm_name(a), results.norm_name(b)
    return bool(na) and (na == nb or (len(na) > 12 and (na in nb or nb in na)))


def _short(name, n=60):
    name = short_name(name)
    return name if len(name) <= n else name[:n - 1] + "…"


def _topic(name: str, org: str = "") -> str:
    """Короткая тема тендера для группировки «что покупал»: 2 главных слова (без названия заказчика и места)."""
    skip = stems(org)
    ws = [w for w in re.findall(r"[а-яёa-z]+", (name or "").lower().replace("ё", "е")) if len(w) >= 4 and w not in STOP and w[:6] not in skip]
    if not ws:   # «Ремонт зданий …»: берём первые слова как есть
        ws = [w for w in re.findall(r"[а-яёa-z]+", (name or "").lower().replace("ё", "е")) if len(w) >= 4 and w[:6] not in skip]
    return " ".join(ws[:2]) or "прочее"


def analyze(tender: dict, data_dir: str, mine: list, say=lambda m: None) -> dict:
    h = History(data_dir)
    items = h.items(say)
    det_t = (tender.get("detail") or {})
    cur_lots = [{"name": (l.get("name") or "").strip(), "plan": float(l.get("amount") or 0), "products": l.get("products") or []}
                for l in det_t.get("lots") or [] if (l.get("name") or "").strip()]
    if not cur_lots:
        cur_lots = [{"name": tender.get("name", ""), "plan": float(tender.get("amount") or 0)}]
    S = stems(tender.get("name", "") + " " + " ".join(l["name"] for l in cur_lots))
    main = (words(tender.get("name", "")) or [None])[0]   # главное слово: «уголь» в «Поставка угля для котельной»
    cur_num = str(tender.get("number") or "")
    cutoff = datetime.now() - timedelta(days=30 * MONTHS)

    org_ids, sim = [], []
    for tid, t in items.items():
        if t.get("num") == cur_num and cur_num:
            continue
        d = _date(t.get("date"))
        if _same_org(t.get("org", ""), tender.get("org", "")):
            org_ids.append(tid)
        if not S:
            continue
        T = stems(t["name"] + " " + " ".join(t.get("lots") or []))
        ov = len(S & T)
        need = 1 if len(S) <= 2 else 2
        if ov >= need and (len(S) > 3 or not main or main in T):
            sim.append((ov / max(1, len(S)), d or datetime(2000, 1, 1), tid))
    sim.sort(reverse=True)
    sim_ids = [x[2] for x in sim[:SIM_MAX]]
    org_ids.sort(key=lambda i: items[i].get("date", ""), reverse=True)
    org_ids = org_ids[:80]
    det = h.details(list(dict.fromkeys(org_ids + sim_ids)), items, say)
    say("Считаю…")

    def won(tid):
        return (det.get(tid) or {}).get("win") or []

    def parts(tid):
        return (det.get(tid) or {}).get("parts") or []

    def ratio(tid):
        w = [x for x in won(tid) if x["plan"] > 0 and x["p"] > 0]
        if not w:
            return None
        r = sum(x["p"] for x in w) / sum(x["plan"] for x in w)
        return r if 0.15 < r <= 1.3 else None

    # ---- похожие тендеры: цены и участники
    sim_dec = [i for i in sim_ids if items[i]["st"] in DECIDED or won(i)]
    ratios = [r for r in (ratio(i) for i in sim_dec) if r]
    np_ = [len(parts(i)) for i in sim_ids if parts(i)]
    win_amounts = [sum(x["p"] for x in won(i)) for i in sim_dec if won(i)]
    nofail = [i for i in sim_ids if items[i]["st"] in ("FAILED", "NOT_HELD", "CANCELED")]

    # ---- лоты: обычное снижение от плановой по похожим лотам
    lots_out = []
    allwin = [(x, stems(x["lot"])) for i in sim_dec for x in won(i) if x["plan"] > 0 and x["p"] > 0]
    r_all = _median(ratios)
    for l in cur_lots:
        L = stems(l["name"])
        rs = [x["p"] / x["plan"] for x, T in allwin if L and len(L & T) >= (1 if len(L) <= 2 else 2) and 0.15 < x["p"] / x["plan"] <= 1.3]
        r = _median(rs) if len(rs) >= 2 else r_all
        lo = {"name": l["name"], "plan": l["plan"], "n": len(rs) if len(rs) >= 2 else 0,
              "disc": _pct(r), "min": _pct(min(rs)) if len(rs) >= 2 else None, "max": _pct(max(rs)) if len(rs) >= 2 else None,
              "advice": round(l["plan"] * r, -1) if (r and l["plan"]) else None}
        try:   # своя база рынка по товарам: цена за единицу каждого товара (способ выбран самопроверкой)
            import marketdb
            m = marketdb.lot_advice(marketdb.connect(os.path.join(data_dir, "market.db")), l, tender.get("org", ""))
            if m and m.get("advice") and (m["n"] >= 3 or m["n"] >= lo["n"]):
                lo.update(advice=m["advice"], n=max(lo["n"], m["n"]), mkt=m,
                          disc=round(m["disc"]) if m.get("disc") is not None else lo["disc"])
        except Exception:  # noqa: BLE001 — анализ работает и без базы
            pass
        lots_out.append(lo)

    # ---- заказчик
    org_recent = [i for i in org_ids if (_date(items[i]["date"]) or datetime(2000, 1, 1)) >= cutoff]
    groups = {}
    for i in org_recent:
        tp = _topic(items[i]["name"], items[i]["org"])
        gk = " ".join(w[:6] for w in tp.split())   # «медоборудования» и «медоборудование» — одна группа
        g = groups.setdefault(gk, {"name": tp, "n": 0, "sum": 0, "w": {}})
        g["n"] += 1
        g["sum"] += items[i]["total"]
        for wn in {short_name(x["n"]) for x in won(i)}:   # победы считаем по тендерам, не по лотам
            g["w"][wn] = g["w"].get(wn, 0) + 1
    cats = sorted(({"name": v["name"], "n": v["n"], "sum": round(v["sum"]),
                    "top": (lambda w: f"{_short(w[0], 40)} ({w[1]})" if w else "—")(max(v["w"].items(), key=lambda z: z[1]) if v["w"] else None)}
                   for k, v in groups.items()), key=lambda c: (-c["n"], -c["sum"]))[:10]

    # ---- компании у заказчика + в похожих
    comp = {}

    def key(n):
        return results.norm_name(n) or n.lower()

    for scope, ids in (("org", org_ids), ("sim", [i for i in sim_ids if i not in org_ids])):
        for i in ids:
            winners = {key(x["n"]) for x in won(i)}
            plan = items[i]["total"]
            for p in parts(i):
                k = key(p["n"])
                c = comp.setdefault(k, {"name": p["n"], "org_n": 0, "org_w": 0, "sim_n": 0, "sim_w": 0, "r": [], "on": {}, "me": results.is_me(p["n"], mine), "inn": ""})
                c["inn"] = c["inn"] or p.get("inn") or ""
                c[scope + "_n"] += 1
                if k in winners:
                    c[scope + "_w"] += 1
                    if scope == "org":
                        t = _topic(items[i]["name"], items[i]["org"])
                        c["on"][t] = c["on"].get(t, 0) + 1
                if plan > 0 and p["p"] > 0 and 0.15 < p["p"] / plan <= 1.3:
                    c["r"].append(p["p"] / plan)
    companies = []
    for c in comp.values():
        if not c["org_n"] and not c["me"]:
            continue
        companies.append({"name": short_name(c["name"]), "org_n": c["org_n"], "org_w": c["org_w"],
                          "pct": round(100 * c["org_w"] / c["org_n"]) if c["org_n"] else None,
                          "disc": _pct(_median(c["r"])), "on": ", ".join(k for k, _ in sorted(c["on"].items(), key=lambda z: -z[1])[:3]),
                          "sim_n": c["sim_n"], "sim_w": c["sim_w"], "me": c["me"], "inn": c["inn"]})
    companies.sort(key=lambda c: (-c["org_n"], -c["org_w"]))
    companies = companies[:15]
    sim_comp = sorted((c for c in comp.values() if c["sim_n"] + c["org_n"] >= 2),
                      key=lambda c: -(c["sim_w"] + c["org_w"]))[:5]

    # ---- вы у этого заказчика
    me_items, me_r, me_w = [], [], 0
    for i in org_ids:
        ps = parts(i)
        mp = next((p for p in ps if results.is_me(p["n"], mine)), None)
        if not mp:
            continue
        w = won(i)
        iw = any(results.is_me(x["n"], mine) for x in w)
        me_w += iw
        plan = items[i]["total"]
        if plan and mp["p"]:
            me_r.append(mp["p"] / plan)
        if iw:
            res = f"выиграли, {fm(mp['p'])} сом"
        elif w:
            wp = sum(x["p"] for x in w)
            diff = f" на {round(100 * (mp['p'] - wp) / mp['p'])}% дешевле" if mp["p"] and wp and wp < mp["p"] else ""
            res = f"победил {_short(w[0]['n'], 40)}{diff}"
        else:
            res = "итогов нет"
        me_items.append({"date": items[i]["date"], "name": _short(items[i]["name"], 70), "won": iw, "res": res, "url": egz.view_url(i)})
    me = {"n": len(me_items), "won": me_w, "disc": _pct(_median(me_r)), "items": me_items[:10]}

    # ---- похожие прошедшие
    similar = []
    for i in sim_ids:
        if not won(i) and not parts(i):
            continue
        w = won(i)
        similar.append({"date": items[i]["date"], "org": _short(items[i]["org"], 50), "name": _short(items[i]["name"], 70),
                        "plan": items[i]["total"], "winner": _short(w[0]["n"], 40) if w else "",
                        "price": round(sum(x["p"] for x in w)) if w else None, "parts": len(parts(i)), "url": egz.view_url(i)})
        if len(similar) >= 15:
            break
    similar.sort(key=lambda s: s["date"], reverse=True)

    stats = {"n_sim": len(sim_ids), "n_dec": len(ratios), "win_avg": round(statistics.mean(win_amounts)) if win_amounts else None,
             "disc": _pct(r_all), "disc_min": _pct(min(ratios)) if ratios else None, "disc_max": _pct(max(ratios)) if ratios else None,
             "parts": round(_median(np_)) if np_ else None, "parts_min": min(np_) if np_ else None, "parts_max": max(np_) if np_ else None,
             "failed": len(nofail), "org_n": len(org_recent), "org_sum": round(sum(items[i]["total"] for i in org_recent))}

    # ---- вывод
    s = []
    if org_recent:
        s.append(f"Заказчик провёл на Портале ЭГЗ {len(org_recent)} тендеров за год на {fm(stats['org_sum'])} сом.")
    else:
        s.append("Прошлых тендеров этого заказчика на Портале ЭГЗ не нашлось — анализ по похожим тендерам других заказчиков.")
    if stats["parts"]:
        s.append(f"В похожих тендерах обычно участников: {stats['parts']}.")
    pl_sum = sum(l["plan"] for l in lots_out if l["advice"])
    lot_disc = _pct(sum(l["advice"] for l in lots_out if l["advice"]) / pl_sum) if pl_sum else None
    if lot_disc is not None and any(l["n"] for l in lots_out):
        s.append(f"По таким же товарам побеждают в среднем на {abs(lot_disc)}% ниже плановой цены.")
    elif stats["disc"] is not None:
        s.append(f"Побеждают в среднем на {abs(stats['disc'])}% ниже плановой цены.")
    top = next((c for c in companies if c["org_w"] and not c["me"]), None)
    if top:
        s.append(f"У этого заказчика чаще всех выигрывает {short_name(top['name'])} ({top['org_w']} из {top['org_n']}).")
    elif sim_comp and (sim_comp[0]["sim_w"] + sim_comp[0]["org_w"]):
        c = sim_comp[0]
        s.append(f"В похожих тендерах чаще всех выигрывает {short_name(c['name'])} (побед: {c['sim_w'] + c['org_w']}).")
    adv = sum(l["advice"] or 0 for l in lots_out)
    if adv and all(l["advice"] for l in lots_out):
        lo, hi = round(adv * 0.97, -3), round(adv * 1.02, -3)
        s.append(f"Чтобы пройти, цена около {fm(lo)}–{fm(hi)} сом.")
    if me["n"]:
        s.append(f"Вы участвовали у него: {me['n']}, выиграли: {me['won']}.")
    if not sim_ids and not org_ids:
        s = ["Похожих прошедших тендеров на Портале ЭГЗ не нашлось — сравнить не с чем. Проверьте название: анализ ищет по словам из названия и лотов."]

    return {"ok": True, "time": _now(), "checked": len(items), "summary": " ".join(s), "stats": stats, "lots": lots_out,
            "org": {"name": tender.get("org", ""), "n": len(org_recent), "sum": stats["org_sum"], "cats": cats},
            "me": me, "companies": companies, "similar": similar,
            "source": "Открытые итоги Портала ЭГЗ (goszakupki.okmot.kg): участники, цены и победители прошедших тендеров."}


# ---------------------------------------------------------------- фоновая работа
JOBS: dict = {}


class Stopped(Exception):
    """Анализ остановлен по кнопке «Остановить»."""


def stop(tid: str) -> dict:
    j = JOBS.get(tid)
    if j and j.get("busy"):
        j.update(stop=True, log="Останавливаю…")
    return j or {"busy": False}


def start(tid: str, tender: dict, data_dir: str, mine: list, store: str, force=False):
    j = JOBS.get(tid)
    if j and j.get("busy"):
        return j
    saved = _load(store, {}).get(tid)
    if saved and not force:
        JOBS[tid] = {"busy": False, "log": "", "res": saved}
        return JOBS[tid]
    j = JOBS[tid] = {"busy": True, "log": "Начинаю анализ…", "res": saved}

    def say(m):
        if j.get("stop"):
            raise Stopped()
        j.update(log=m)

    def work():
        try:
            res = analyze(tender, data_dir, mine, say=say)
            if j.get("stop"):
                raise Stopped()
            with _lock:
                all_ = _load(store, {})
                all_[tid] = res
                if len(all_) > 300:
                    for k in sorted(all_, key=lambda k: all_[k].get("time", ""))[:len(all_) - 300]:
                        all_.pop(k, None)
                _save(store, all_)
            j.update(res=res, error="")
        except Stopped:
            j.update(error="", stopped=True, log="Анализ остановлен")
        except Exception as e:  # noqa: BLE001
            j.update(error=f"Анализ не получился: {e}")
        finally:
            j["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    return j
