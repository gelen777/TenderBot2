"""Новый портал электронных госзакупок goszakupki.okmot.kg («Портал ЭГЗ»).

Раздел /supplier требует входа, но объявления открыты всем через «канал данных» сайта (JSON).
Проверено вручную 24.11.2026:
  список свежих  /api/public_tender/published?first=<страница>&rows=<сколько>   (first — номер страницы с 0)
  поиск по слову /api/public_search/search/published?first=<страница>&rows=<сколько>&q=<слово>
  карточка       /api/public_tender/get/<id>
  организация    /api/main/public/company/get/<companyId>  (адрес, телефон, БИК, счёт, письмо с реквизитами)
  файл           /api/file/c/<fileId>
  ссылка для людей  /public/order/view/<id>
Ничего не подаём и не подписываем — только читаем открытые данные.
"""
from __future__ import annotations

import re
from urllib.parse import quote, urlparse

import requests

HOST = "goszakupki.okmot.kg"
BASE = "https://" + HOST

TYPE_RU = {"PRODUCT": "Товары", "WORK": "Работы", "SERVICE": "Услуги", "CONSULTING": "Консультационные услуги"}
METHOD_RU = {
    "REQUEST_FOR_QUOTATION": "Запрос котировок",
    "TWO_PACKAGE_UNLIMITED": "Неограниченный двухпакетный",
    "ONE_PACKAGE_UNLIMITED": "Неограниченный однопакетный",
    "UNLIMITED": "Неограниченный",
    "SIMPLIFIED": "Упрощённый",
    "SINGLE_SOURCE": "Прямое заключение",
    "LIMITED": "Ограниченный",
}
STATUS_RU = {"VERIFIED_PUBLISHED": "Приём заявок", "PUBLISHED": "Приём заявок", "PROTOCOL_OPENED": "Вскрытие проведено",
             "EVALUATION_COMPLETED": "Оценка завершена", "EVALUATION_COMPLATED": "Оценка завершена",
             "CONTRACT_SIGNED": "Договор подписан", "CANCELLED": "Отменён", "CANCELED": "Отменён", "INCOMPLETE": "Не состоялся"}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9",
}


def is_egz(url: str) -> bool:
    return (urlparse((url or "").lower()).hostname or "").replace("www.", "") == HOST


def _dt(s) -> str:
    """'2026-11-24 19:03' / '2026-11-24T16:43:43.654' → '24.11.2026 19:03'."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", str(s or ""))
    if not m:
        return ""
    y, mo, d, h, mi = m.groups()
    return f"{d}.{mo}.{y}" + (f" {h}:{mi}" if h else "")


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _pct(v) -> str:
    v = _num(v)
    return (f"{v:g}" if v else "")


def view_url(tid: str) -> str:
    return f"{BASE}/public/order/view/{tid}"


def file_url(fid: str) -> str:
    return f"{BASE}/api/file/c/{fid}"


def record(r: dict) -> dict:
    """Строка списка/поиска → запись TenderBot."""
    tid = str(r.get("id") or "")
    return {
        "id": tid, "number": str(r.get("number") or tid), "name": (r.get("name") or "").strip(),
        "org": (r.get("companyName") or "").strip(),
        "type": TYPE_RU.get(r.get("type"), r.get("type") or ""),
        "method": r.get("method") or "", "method_ru": METHOD_RU.get(r.get("method"), r.get("method") or ""),
        "category": "", "region": ((r.get("ate") or {}).get("name") or "") if isinstance(r.get("ate"), dict) else "",
        "amount": _num(r.get("amount") if r.get("amount") is not None else r.get("total")),
        "published": _dt(r.get("datePublished")), "deadline": _dt(r.get("dateContest")),
        "status": STATUS_RU.get(r.get("status"), r.get("status") or ""),
        "url": view_url(tid),
    }


_CA = []


def ca_bundle():
    """Сертификат портала выдан Sectigo R36 — его корня (R46) нет в старых списках, и обычный запрос падает
    «unable to get local issuer». Добавляем к обычному списку (certifi) вшитые корни из списка Mozilla (portal_roots.crt).
    Проверка сертификата при этом не отключается."""
    if _CA:
        return _CA[0]
    import os
    import tempfile
    try:
        import certifi
        base = open(certifi.where(), "rb").read()
        extra = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "portal_roots.crt"), "rb").read()
        f = os.path.join(tempfile.gettempdir(), "tenderbot_ca.pem")
        with open(f, "wb") as fh:
            fh.write(base + b"\n" + extra)
        _CA.append(f)
    except Exception:
        _CA.append(True)
    return _CA[0]


class Egz:
    def __init__(self, page=None, base=BASE):
        self.base = base.rstrip("/")
        self.page = page          # запасной путь: запрос из браузера, если обычный не прошёл
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        self.s.verify = ca_bundle()
        self.s.headers["Referer"] = self.base + "/public/home"

    def get(self, path):
        url = self.base + path
        try:
            r = self.s.get(url, timeout=45)
            r.raise_for_status()
            return r.json()
        except Exception:
            if self.page is None:
                raise
            if not (self.page.url or "").startswith(self.base):
                self.page.goto(self.base + "/public/home", wait_until="domcontentloaded")
            return self.page.evaluate("async u => { const r = await fetch(u); if (!r.ok) throw new Error('HTTP ' + r.status);"
                                      " return r.json() }", url)

    def _pages(self, path_tpl, pages, rows):
        out, seen = [], set()
        for pg in range(max(1, pages)):
            j = self.get(path_tpl.format(pg=pg, rows=rows)) or {}
            items = j.get("content") or []
            for r in items:
                rec = record(r)
                if rec["id"] and rec["id"] not in seen:
                    seen.add(rec["id"])
                    out.append(rec)
            if j.get("last", True) or len(items) < rows:
                break
        return out

    def latest_page(self, pg, rows=100):
        j = self.get(f"/api/public_tender/published?first={pg}&rows={rows}") or {}
        return [record(r) for r in (j.get("content") or [])]

    def latest(self, pages=2, rows=100):
        return self._pages("/api/public_tender/published?first={pg}&rows={rows}", pages, rows)

    def search(self, term, pages=2, rows=50):
        return self._pages("/api/public_search/search/published?first={pg}&rows={rows}&q=" + quote(term), pages, rows)

    # ---------------------------------------------------------- карточка
    def detail(self, tender: dict) -> dict:
        tid = str(tender.get("id") or "").split(":")[-1]
        if not tid:
            m = re.search(r"/view/([0-9a-f]{16,})", tender.get("url", ""))
            tid = m.group(1) if m else ""
        j = self.get(f"/api/public_tender/get/{tid}") or {}
        comp = {}
        if j.get("companyId"):
            try:
                comp = self.get(f"/api/main/public/company/get/{j['companyId']}") or {}
            except Exception:
                comp = {}
        return parse_detail(j, comp, tender)


def parse_detail(j: dict, comp: dict | None = None, tender: dict | None = None) -> dict:
    comp = comp or {}
    tender = tender or {}
    f = {}

    def put(k, v):
        if v not in (None, "", [], {}):
            f[k] = str(v)

    put("Номер", j.get("number"))
    put("Наименование", j.get("name"))
    put("Вид закупок", TYPE_RU.get(j.get("view"), j.get("view")))
    put("Метод закупок", METHOD_RU.get(j.get("method"), j.get("method")))
    put("Закупающая организация", j.get("companyName"))
    put("Планируемая сумма", f"{_num(j.get('total')):,.0f}".replace(",", " ") if j.get("total") else "")
    put("Дата публикации", _dt(j.get("datePublished")))
    put("Срок подачи предложений поставщиков", _dt(j.get("dateContest")))
    put("Срок действия предложений поставщиков (дней)", j.get("validnessPeriodOfBid"))
    # ГОПП / ГОКЗ — гарантийное обеспечение предложения
    if j.get("warrantyProvisionForm") == "DECLARATION" or j.get("bidWarranty") is False:
        put("Гарантийное обеспечение предложения поставщика (ГОПП)", "Декларация о гарантии предложения")
    elif j.get("bidSecurityAmount"):
        if j.get("allowMonetaryValue") == "MONETARY_VALUE":
            put("Гарантийное обеспечение предложения поставщика (ГОПП)", f"{_num(j['bidSecurityAmount']):,.0f} сом".replace(",", " "))
        else:
            put("Гарантийное обеспечение предложения поставщика (ГОПП)", _pct(j["bidSecurityAmount"]) + "%")
        put("Форма ГОПП", "Денежные средства или банковская гарантия")
    put("Срок действия ГОПП (дней)", j.get("validnessPeriodOfGOTZ"))
    # ГОИД — обеспечение исполнения контракта
    if j.get("guaranteeProvision"):
        put("Гарантийное обеспечение исполнения контракта (ГОИД)", _pct(j["guaranteeProvision"]) + "%")
    else:
        put("Гарантийное обеспечение исполнения контракта (ГОИД)", "Декларация")
    if j.get("relatedServiceBool"):
        put("Сопутствующие услуги", j.get("relatedService"))
    put("Упаковка", j.get("packaging"))
    if j.get("allowInsurance"):
        put("Страхование", j.get("insurance"))
    if j.get("paymentAdvanceBool"):
        put("Авансовый платёж (%)", j.get("paymentAdvance"))
    if j.get("paymentAfterAcceptanceBool"):
        put("После приёмки (%)", j.get("paymentAfterAcceptance"))
    put("Срок оплаты", _dt(j.get("paymentMaturity")))
    if j.get("allowGuarantee"):
        put("Гарантийный период", j.get("guaranteePeriod"))
    if j.get("allowTechnicalControl"):
        put("Технический контроль и испытания", j.get("controlTitle"))
    docs = [d.get("title") for d in j.get("documents") or [] if d.get("title")]
    put("Документы при поставке", "; ".join(docs))
    # организация
    put("Фактический адрес", comp.get("factAddress") or comp.get("legalAddress"))
    put("Рабочий телефон", comp.get("workPhone"))
    put("Сайт / почта", comp.get("website"))
    put("ИНН организации", comp.get("inn"))

    lots = []
    for i, L in enumerate(j.get("lots") or [], 1):
        prods = []
        for p in L.get("products") or []:
            pd = p.get("planningDetail") or p
            okgz = pd.get("okgz") or {}
            unit = (pd.get("measurementUnit") or {}).get("shortNameRU") or (pd.get("measurementUnit") or {}).get("fullName") or ""
            spec = (pd.get("description") or p.get("description") or okgz.get("name") or "").strip()
            prods.append({"name": (spec or okgz.get("name") or "")[:160], "spec": spec,
                          "okgz": f"{okgz.get('codeName', '')}: {okgz.get('name', '')}".strip(": "),
                          "unit": unit, "qty": _num(p.get("amount") or pd.get("amount"))})
        lot = {"number": L.get("number") or str(i), "name": L.get("name") or "", "amount": _num(L.get("lotAmount")),
               "place": L.get("deliveryDetail") or "", "delivery": L.get("deliveryPeriod") or "",
               "terms": " / ".join(x for x in [L.get("deliveryCondition"), (L.get("incoterm") or {}).get("title")] if x),
               "products": prods}
        if len(prods) == 1:
            lot["unit"], lot["qty"] = prods[0]["unit"], prods[0]["qty"]
        elif prods:
            lot["unit"], lot["qty"] = "лот", 1
        lots.append(lot)
    if not lots:
        lots = [{"number": "1", "name": tender.get("name") or j.get("name", ""), "amount": _num(j.get("total")),
                 "place": "", "terms": ""}]

    reqs = []
    for q in j.get("qualifiers") or []:
        t = " — ".join(x.strip() for x in [q.get("title") or "", q.get("template") or ""] if x and x.strip())
        if t:
            reqs.append(t)
    for c in j.get("criterias") or []:
        t = c.get("title") if isinstance(c, dict) else str(c)
        if t:
            reqs.append("Критерий оценки — " + t)

    atts, seen = [], set()
    for key, label in (("instructionForPreparingBid", "Инструкции по подготовке предложений"), ("projectFile", "Проект договора")):
        a = j.get(key) or {}
        if a.get("file") and a["file"] not in seen:
            seen.add(a["file"])
            atts.append({"name": a.get("fileName") or label, "url": file_url(a["file"])})
    for L in j.get("lots") or []:
        for a in ([L.get("file")] if isinstance(L.get("file"), dict) else []) + list(L.get("documents") or []):
            if isinstance(a, dict) and a.get("file") and a["file"] not in seen:
                seen.add(a["file"])
                atts.append({"name": a.get("fileName") or "файл лота", "url": file_url(a["file"])})

    _dl = sorted((l["delivery"] for l in lots if l.get("delivery")), key=len)
    f["_deadline"] = _dt(j.get("dateContest")) or tender.get("deadline", "")
    f["_validity"] = str(j.get("validnessPeriodOfBid") or "")
    f["_gopp"] = f.get("Гарантийное обеспечение предложения поставщика (ГОПП)", "")
    f["_warranty"] = f.get("Гарантийный период", "")
    f["_delivery"] = _dl[0] if _dl and len(_dl[0]) <= 60 else ""
    det = {"fields": f, "lots": lots, "requirements": reqs, "attachments": atts,
           "org_info": {"address": f.get("Фактический адрес", ""), "phone": f.get("Рабочий телефон", "")}}
    a = comp.get("attachment") or {}
    if a.get("file"):
        det["bank_letter"] = {"name": a.get("fileName") or "реквизиты", "url": file_url(a["file"])}
    if comp.get("bic") or comp.get("checkingAccount"):
        det["org_card"] = {"bik": str(comp.get("bic") or ""), "account": str(comp.get("checkingAccount") or ""),
                           "bank": (comp.get("bank") or {}).get("name", ""), "inn": str(comp.get("inn") or "")}
    return det


# ---------------------------------------------------------- вскрытие и итоги (с 1.27.6)
def parse_opening(subs) -> dict:
    """/api/public_submission/getSubmissionsbyTenderId → протокол вскрытия в формате results.parse_opening."""
    parts = []
    for s in subs or []:
        lots = []
        for L in s.get("lots") or []:
            d = L.get("lotDetail") or {}
            price = L.get("totalAmount")
            lots.append({"lot": d.get("number") or "", "lot_name": (d.get("name") or "").strip(),
                         "price": float(price) if price not in (None, "") and not L.get("priceHidden") else 0.0})
        prov = s.get("provision") or {}
        g = "декларация" if (prov.get("attachments") and not prov.get("rate")) else (f"{prov.get('rate')}%" if prov.get("rate") else "")
        parts.append({"n": len(parts) + 1, "name": (s.get("companyName") or s.get("creatorFullName") or "").strip(),
                      "inn": str(s.get("companyInn") or ""), "lots": lots,
                      "currency": "сом" if (s.get("currency") in (None, "", "KGS")) else str(s.get("currency")),
                      "guarantee": g, "tax_debt": "", "social_debt": "", "status": s.get("status") or ""})
    date = _dt((subs or [{}])[0].get("dateContest")) if subs else ""
    return {"date": date, "participants": parts}


def parse_evaluation(ev) -> dict:
    """/api/public_evaluation/evaluationDetailByTenderId → итоги в формате results.parse_evaluation."""
    lots = {}
    for d in (ev or {}).get("evaluationDetails") or []:
        k = d.get("lotNumber") or d.get("lotId") or ""
        L = lots.setdefault(k, {"lot": k, "name": (d.get("lotName") or "").strip(), "winners": [], "price": 0.0,
                                "cancel": "", "plan": float(d.get("amount") or 0)})
        place = int(d.get("position") or 0)
        win = place == 1 and d.get("took") is not False
        L["winners"].append({"name": (d.get("companyName") or "").strip(), "place": place, "win": win,
                             "mark": "Подтверждено" if win else (f"{place} место" if place else (d.get("note") or ""))})
        if win:
            L["price"] = float(d.get("submissionAmount") or 0)
    for L in lots.values():
        L["winners"].sort(key=lambda w: w["place"] or 99)
    files = [{"name": f.get("fileName") or "протокол", "url": file_url(f["file"])}
             for f in ((ev or {}).get("protocolOfProcedures") or []) if f.get("file")]
    return {"published": "", "lots": list(lots.values()), "files": files}


def fetch_results(tender: dict) -> dict:
    tid = str(tender.get("id") or "").split(":")[-1]
    if not re.fullmatch(r"[0-9a-f]{16,}", tid):
        m = re.search(r"/view/([0-9a-f]{16,})", tender.get("url", ""))
        tid = m.group(1) if m else ""
    e = Egz()
    out = {"opening": None, "evaluation": None, "status": "", "error": ""}
    try:
        subs = e.get(f"/api/public_submission/getSubmissionsbyTenderId?tenderId={tid}")
        if isinstance(subs, list) and subs:
            out["opening"] = parse_opening(subs)
    except Exception as ex:
        out["error"] = f"протокол вскрытия не прочитан: {ex}"
    try:
        ev = e.get(f"/api/public_evaluation/evaluationDetailByTenderId?id={tid}")
        if ev and ev.get("evaluationDetails"):
            out["evaluation"] = parse_evaluation(ev)
    except Exception:
        pass
    try:
        j = e.get(f"/api/public_tender/get/{tid}") or {}
        out["status"] = STATUS_RU.get(j.get("status"), j.get("status") or "")
    except Exception:
        pass
    return out
