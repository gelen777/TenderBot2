"""Папка «Документы компании»: распознавание файлов и подбор под требования тендера."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

# тип: (название, ключевые слова, срок годности в днях или 0, нужен почти всегда)
DOC_TYPES = {
    "registration": ("Свидетельство о гос. регистрации", ["свидетельств", "регистрац", "минюст", "каттоо", "registration"], 0, True),
    "ustav": ("Устав", ["устав", "уставн", "charter"], 0, True),
    "order": ("Приказ / решение о назначении руководителя", ["приказ", "назначен", "решение учредит", "протокол собран", "буйрук"], 0, True),
    "tax": ("Справка ГНС об отсутствии задолженности", ["гнс", "налог", "салык", "налогов"], 30, True),
    "social": ("Справка Соцфонда об отсутствии задолженности", ["соцфонд", "социальн", "страхов", "социалдык", "сф кр"], 30, True),
    "beneficiary": ("Сведения о бенефициарах", ["бенефициар", "аффил"], 0, False),
    "license": ("Лицензии / разрешения", ["лиценз", "разрешен", "уруксат"], 0, False),
    "certificate": ("Сертификаты", ["сертификат", "соответств", "iso", "декларация о соответствии"], 0, False),
    "bank": ("Банковская справка / реквизиты", ["банк", "реквизит", "расчетн", "расчётн"], 0, False),
    "contract": ("Договоры (опыт)", ["договор", "контракт", "келишим", "contract"], 0, False),
    "act": ("Акты, накладные, ЭСФ", ["акт ", "акт_", "акт-", "акты", "накладн", "счет-фактур", "счёт-фактур", "эсф", "приема-передач"], 0, False),
    "reference": ("Отзывы и рекомендательные письма", ["отзыв", "рекомендат", "благодарств", "ыраазычылык"], 0, False),
    "staff": ("Персонал: дипломы, удостоверения", ["диплом", "удостоверен", "персонал", "штатн", "резюме", "квалификац"], 0, False),
    "equipment": ("Техника и оборудование", ["техпаспорт", "тех паспорт", "техник", "оборудован", "автомобил", "спецтехн"], 0, False),
    "catalog": ("Каталоги, спецификации, фото товара", ["каталог", "буклет", "спецификац", "фото", "брошюр", "datasheet"], 0, False),
    "financial": ("Финансовая отчётность", ["баланс", "отчет о прибыл", "отчёт о прибыл", "финансов", "аудит"], 0, False),
}

FOLDERS = {
    "01_Регистрация_и_устав": "Свидетельство о регистрации, устав, приказ о назначении директора, сведения о бенефициарах",
    "02_Справки": "Справки ГНС и Соцфонда об отсутствии задолженности, банковская справка. Обновляйте раз в месяц!",
    "03_Лицензии_и_сертификаты": "Лицензии, разрешения, сертификаты соответствия, ISO",
    "04_Договоры_и_акты": "Выполненные договоры, акты, накладные, ЭСФ — для подтверждения опыта",
    "05_Отзывы": "Отзывы и благодарственные письма заказчиков",
    "06_Персонал_и_техника": "Дипломы и удостоверения сотрудников, техпаспорта техники",
    "07_Каталоги_и_фото": "Каталоги, спецификации, фото товаров",
    "08_Прочее": "Всё остальное — программа сама попробует понять, что это",
}

TEXT_EXT = (".docx", ".pdf", ".txt")
SKIP = ("~$", ".", "Что сюда класть")


def ensure_folder(root: str):
    os.makedirs(root, exist_ok=True)
    for name, desc in FOLDERS.items():
        os.makedirs(os.path.join(root, name), exist_ok=True)
    readme = os.path.join(root, "Что сюда класть.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8-sig") as f:
            f.write("ДОКУМЕНТЫ КОМПАНИИ — TenderBot\n" + "=" * 40 + "\n\n"
                    "Кладите сюда сканы и файлы (PDF, Word, Excel, фото). Можно в любую подпапку\n"
                    "или просто в эту папку — программа сама определит, что это за документ,\n"
                    "по названию файла и его тексту, и подберёт нужные под каждый тендер.\n\n"
                    "Совет: называйте файлы понятно, например «Справка ГНС 15.11.2026.pdf»,\n"
                    "«Договор Мэрия Ош камеры 2025.pdf» — так подбор будет точнее.\n\n")
            for name, desc in FOLDERS.items():
                f.write(f"{name}\n    {desc}\n\n")


def _norm(s: str) -> str:
    return (s or "").lower().replace("ё", "е")


def extract_text(path: str, limit=4000) -> str:
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".docx":
            from docx import Document
            d = Document(path)
            return " ".join(p.text for p in d.paragraphs)[:limit]
        if ext == ".pdf":
            from pypdf import PdfReader
            r = PdfReader(path)
            out = ""
            for pg in r.pages[:3]:
                out += (pg.extract_text() or "") + " "
                if len(out) > limit:
                    break
            return out[:limit]
        if ext == ".txt":
            with open(path, encoding="utf-8", errors="ignore") as f:
                return f.read(limit)
    except Exception:
        return ""
    return ""


RE_DATE = re.compile(r"(\d{1,2})[._-](\d{1,2})[._-](20\d{2})")


def doc_date(path: str, text: str = "") -> datetime:
    m = RE_DATE.search(os.path.basename(path))
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return datetime.fromtimestamp(os.path.getmtime(path))


def classify(path: str, rel: str, text: str) -> tuple[str, int]:
    parts = _norm(rel.replace("\\", "/")).split("/")
    name, folder = " " + parts[-1].replace("_", " ") + " ", " ".join(parts[:-1]).replace("_", " ") + " "
    body = _norm(text)
    best, score = "other", 0
    for key, (_, kws, _, _) in DOC_TYPES.items():
        s = 0
        for kw in kws:
            if kw in name:
                s += 6
            if kw in folder:
                s += 3
            if body and kw in body[:1500]:
                s += 2
            elif body and kw in body:
                s += 1
        if s > score:
            best, score = key, s
    return best, score


def scan(root: str, cache_file: str) -> list[dict]:
    """Индексирует все файлы папки. Тексты кэшируются по дате изменения файла."""
    ensure_folder(root)
    try:
        with open(cache_file, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    items, new_cache = [], {}
    for dirpath, _, files in os.walk(root):
        for fn in files:
            if fn.startswith(SKIP):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root)
            mtime = os.path.getmtime(path)
            c = cache.get(rel)
            if c and c.get("mtime") == mtime:
                text = c.get("text", "")
            else:
                text = extract_text(path) if fn.lower().endswith(TEXT_EXT) else ""
            new_cache[rel] = {"mtime": mtime, "text": text}
            dtype, sc = classify(path, rel, text)
            d = doc_date(path, text)
            name, _, max_age, _ = DOC_TYPES.get(dtype, ("Не распознан", [], 0, False))
            age = (datetime.now() - d).days
            items.append({
                "path": path, "rel": rel, "file": fn, "type": dtype, "type_name": name,
                "confidence": sc, "date": d.strftime("%d.%m.%Y"), "age_days": age,
                "expired": bool(max_age and age > max_age), "max_age": max_age,
                "size": os.path.getsize(path), "text": text[:2000],
            })
    try:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(new_cache, f, ensure_ascii=False)
    except Exception:
        pass
    items.sort(key=lambda x: (list(DOC_TYPES).index(x["type"]) if x["type"] in DOC_TYPES else 99, x["file"]))
    return items


def summary(items: list[dict]) -> dict:
    have = {i["type"] for i in items}
    missing = [{"type": k, "name": v[0]} for k, v in DOC_TYPES.items() if v[3] and k not in have]
    expired = [i for i in items if i["expired"]]
    by_type = {}
    for i in items:
        by_type.setdefault(i["type"], 0)
        by_type[i["type"]] += 1
    return {"missing": missing, "expired": expired, "by_type": by_type, "total": len(items)}


# ---------------------------------------------------------------- подбор под тендер
REQ_RULES = [
    (r"опыт|аналогич|тажрыйба|similar|выполненн", ["contract", "act", "reference"]),
    (r"налог|салык|гнс", ["tax"]),
    (r"страх|социал|соцфонд", ["social"]),
    (r"конфликт|аффил|бенефиц", ["beneficiary"]),
    (r"лиценз|разрешен|уруксат", ["license"]),
    (r"сертиф|соответств|iso", ["certificate"]),
    (r"персонал|специалист|сотрудник|квалификац|диплом", ["staff"]),
    (r"техник|оборудован|механизм|транспорт", ["equipment"]),
    (r"каталог|фото|сурөт|спецификац|описан|образц", ["catalog"]),
    (r"финанс|баланс|оборот|аудит", ["financial"]),
    (r"банк", ["bank"]),
    (r"регистрац|устав|учредит", ["registration", "ustav"]),
]


def _stems(text: str) -> set[str]:
    words = re.findall(r"[а-яёa-zөүң]{5,}", _norm(text))
    stop = {"приобретение", "закупка", "сатып", "алуу", "услуги", "работы", "поставка", "товаров", "учреждение", "поставк", "приобр", "оказан", "выполн", "закупк",
            "школы", "района", "города", "айылн", "окмоту", "мэрии"}
    return {w[:6] for w in words if w not in stop and w[:6] not in stop}


def select_for_tender(items: list[dict], tender: dict, requirements: list[str]) -> dict:
    """Возвращает {"files": [...], "notes": {требование: текст}, "missing": [...]}."""
    need = {k for k, v in DOC_TYPES.items() if v[3]}  # базовый набор
    req_map = {}
    for r in requirements or []:
        types = []
        low = _norm(r)
        for pat, ts in REQ_RULES:
            if re.search(pat, low):
                types += ts
        req_map[r] = types
        need.update(types)

    stems = _stems(tender.get("name", ""))
    chosen, missing = [], []
    for t in need:
        cand = [i for i in items if i["type"] == t]
        if not cand:
            if t in DOC_TYPES:
                missing.append(DOC_TYPES[t][0])
            continue
        if t in ("contract", "act", "reference", "catalog"):
            def rel_score(i):
                txt = _norm(i["file"] + " " + i.get("text", ""))
                return sum(1 for s in stems if s in txt)
            ranked = sorted(cand, key=lambda i: (rel_score(i), -i["age_days"]), reverse=True)
            top = [i for i in ranked if rel_score(i) > 0][:4] or ranked[:2]
            for i in top:
                chosen.append({**i, "why": "похож на предмет закупки" if rel_score(i) else "похожих не нашлось — проверьте"})
        else:
            newest = sorted(cand, key=lambda i: i["age_days"])[0]
            why = "свежий" if not newest["expired"] else f"⚠ старше {newest['max_age']} дней — обновите"
            chosen.append({**newest, "why": why})

    notes = {}
    for r, types in req_map.items():
        got = [c["file"] for c in chosen if c["type"] in types]
        if got:
            notes[r] = "Приложено: " + ", ".join(got[:3])
        elif types:
            notes[r] = "НЕ НАЙДЕНО — положите в папку: " + ", ".join(DOC_TYPES[t][0] for t in types if t in DOC_TYPES)
    # без дублей
    seen, files = set(), []
    for c in chosen:
        if c["path"] not in seen:
            seen.add(c["path"])
            files.append(c)
    return {"files": files, "notes": notes, "missing": missing}
