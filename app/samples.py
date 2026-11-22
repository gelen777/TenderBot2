"""Анализ требований заказчика и образцы недостающих документов.

Для каждого требования определяем, какой документ нужен, и проверяем, есть ли он:
в папке «Документы компании», среди ваших шаблонов или в стандартном пакете.
• Документы, которые пишет сам поставщик (письма, декларации, таблицы), — если их нет,
  программа готовит 2–3 варианта образца, уже заполненных данными компании и тендера.
• Официальные документы (справки ГНС и Соцфонда, лицензии, сертификаты, регистрация)
  программа не составляет — только подсказывает, где их получить.
"""
from __future__ import annotations

import os
import re
from datetime import datetime

from documents import (MONTHS_GEN, money, new_doc, p, right, safe_name, signature, table, title)

# ключ: (название, тип, шаблоны-регулярки по тексту требования, типы библиотеки, где получить / пояснение)
KINDS = {
    "tax": ("Справка ГНС об отсутствии задолженности", "official", r"налог|салык|гнс",
            ["tax"], "Личный кабинет налогоплательщика (salyk.kg) или налоговая служба по месту учёта. Обычно действует 30 дней."),
    "social": ("Справка Соцфонда об отсутствии задолженности", "official", r"страхов|социал|соцфонд",
               ["social"], "Отделение Социального фонда КР по месту регистрации или портал госуслуг."),
    "registration": ("Свидетельство о регистрации / устав", "official", r"регистрац|устав|учредит|свидетельств",
                     ["registration", "ustav"], "Копии ваших учредительных документов (Минюст / патент ИП)."),
    "license": ("Лицензия / разрешение", "official", r"лиценз|разрешени|уруксат",
                ["license"], "Орган, выдавший лицензию; приложите скан действующей лицензии."),
    "certificate": ("Сертификат соответствия / качества", "official", r"сертифик|соответстви[яе] (товара|стандарт)|iso|гост",
                    ["certificate"], "У производителя или поставщика товара, либо в органе по сертификации."),
    "bankref": ("Справка из банка", "official", r"справк\w* (из )?банк|банковск\w* справк",
                ["bank"], "В вашем обслуживающем банке."),
    "experience": ("Сведения об опыте аналогичных договоров", "draft", r"опыт|аналогич|тажрыйба|выполненн\w* договор",
                   ["contract", "act", "reference"], ""),
    "conflict": ("Декларация об отсутствии конфликта интересов / аффилированности", "draft",
                 r"конфликт|аффил|бенефиц", ["beneficiary"], ""),
    "warranty": ("Гарантийное письмо (гарантия, обслуживание)", "draft", r"гарант|кепилд|оңдоп|обслужив|тейлөө",
                 [], ""),
    "service": ("Письмо о наличии сервисного центра", "draft", r"сервис|борбор|радиус|центр\w* обслуж", [], ""),
    "techspec": ("Техническое предложение / соответствие спецификации", "draft",
                 r"техническ\w* (спецификац|предложен|характерист|описан)|соответств\w* требован|описа\w* кажд|деталь",
                 ["catalog"], ""),
    "estimate": ("Смета / калькуляция", "draft", r"смет|калькуляц", [], ""),
    "photos": ("Фототаблица товара", "draft", r"фото|сүрөт|образ(ец|цы)|каталог", ["catalog"], ""),
    "staff": ("Сведения о квалификации персонала", "draft", r"персонал|специалист|сотрудник|квалифицированн|диплом",
              ["staff"], ""),
    "equipment": ("Сведения о материально-технической базе", "draft", r"техник\w*|оборудован|транспорт|склад|механизм",
                  ["equipment"], ""),
    "contract": ("Согласие с условиями проекта договора", "draft", r"проект\w* (договор|контракт)|услови\w* договор", [], ""),
}
# какие ваши шаблоны что закрывают (по названию файла)
TEMPLATE_COVERS = [
    (r"аффил|конфликт|бенефиц", "conflict"), (r"гарант", "warranty"), (r"опыт", "experience"),
    (r"смет|калькул", "estimate"), (r"техническ|спецификац", "techspec"), (r"сервис", "service"),
]


def _norm(s):
    return (s or "").lower().replace("ё", "е")


def analyze(requirements, lib_items, template_files, std_docs=False):
    have_lib = {}
    for it in lib_items or []:
        have_lib.setdefault(it["type"], []).append(it)
    covered_tpl = {}
    for fn in template_files or []:
        for pat, k in TEMPLATE_COVERS:
            if re.search(pat, _norm(fn)):
                covered_tpl.setdefault(k, fn)
    if std_docs:  # стандартный пакет программы содержит опыт, декларацию и гарантийное письмо
        for k, fn in (("experience", "04_Опыт_аналогичных_договоров.docx"), ("conflict", "05_Декларация.docx"),
                      ("warranty", "06_Гарантийное_письмо.docx")):
            covered_tpl.setdefault(k, fn)
    rows, need = [], []
    for req in requirements or []:
        low = _norm(req)
        found = []
        for key, (name, kind, pat, libtypes, hint) in KINDS.items():
            if not re.search(r"(?<![а-яёa-zөүң])(?:" + pat + ")", low):
                continue
            if key == "equipment" and re.search(r"техническ\w* (спецификац|предлож|характер)", low) \
                    and not re.search(r"оборудован|транспорт|склад|механизм", low):
                continue
            files = [x for t_ in libtypes for x in have_lib.get(t_, [])]
            if kind == "official":
                expired = [x for x in files if x.get("expired")]
                if files and not all(x.get("expired") for x in files):
                    st, note = "have", "Есть: " + ", ".join(x["file"] for x in files if not x.get("expired"))[:120]
                elif expired:
                    st, note = "expired", f"Устарела: {expired[0]['file']}. {hint}"
                else:
                    st, note = "get", hint
            else:
                if key in covered_tpl:
                    st, note = "have", f"Ваш шаблон: {covered_tpl[key]}"
                elif files and key in ("experience",):
                    st, note = "sample", "Копии договоров есть в папке; таблица-сведения будет подготовлена"
                else:
                    st, note = "sample", "Подготовим образцы (2–3 варианта)"
                if st == "sample" and key not in need:
                    need.append(key)
            found.append({"key": key, "name": name, "kind": kind, "status": st, "note": note})
        rows.append({"req": req, "docs": found})
    return {"rows": rows, "samples": need}


# ================================================================ образцы
def _d(now=None):
    now = now or datetime.now()
    return f"«{now.day:02d}» {MONTHS_GEN[now.month - 1]} {now.year} г."


def _head(d, c, t, kind_title, to_org=True):
    hp = d.add_paragraph()
    r = hp.add_run(f'{p(c, "legal_form", "")} {p(c, "company_name")}'.strip())
    r.bold = True
    d.add_paragraph(f'ИНН {p(c, "inn")} · {p(c, "legal_address")} · тел. {p(c, "phone")}')
    d.add_paragraph(f"Исх.№ ______ от {_d()}")
    if to_org:
        right(d, "Кому: " + (t.get("org") or "________________"))
    d.add_paragraph()
    title(d, kind_title)
    d.add_paragraph(f'Закупка № {t.get("number", "")} «{t.get("name", "")}»')


def _products(det, offer):
    """Список позиций: из состава выбранных лотов, иначе — сами лоты."""
    chosen = {l.get("number") for l in offer.get("lots", [])}
    out = []
    for l in det.get("lots", []):
        if chosen and l.get("number") not in chosen:
            continue
        for pr in l.get("products") or []:
            out.append({"lot": l.get("number", ""), "name": pr["name"], "spec": pr.get("spec", ""),
                        "unit": pr.get("unit", ""), "qty": pr.get("qty", "")})
    if not out:
        for l in offer.get("lots", []):
            out.append({"lot": l.get("number", ""), "name": l.get("name", ""), "spec": l.get("name", ""),
                        "unit": l.get("unit", ""), "qty": l.get("qty", "")})
    return out


def _save(d, folder, base, variant):
    path = os.path.join(folder, safe_name(f"{base} — вариант {variant}", 120).replace("_", " ") + ".docx")
    d.save(path)
    return path


def gen_experience(t, det, c, offer, folder):
    exp = [e for e in (c.get("experience") or []) if any(str(v).strip() for v in e.values())]
    files = []
    d = new_doc(); _head(d, c, t, "СВЕДЕНИЯ ОБ ОПЫТЕ ВЫПОЛНЕНИЯ АНАЛОГИЧНЫХ ДОГОВОРОВ")
    rows = [[i, e.get("customer", ""), e.get("subject", ""), e.get("year", ""),
             money(e["amount"]) if e.get("amount") else "", e.get("contact", "")] for i, e in enumerate(exp, 1)]
    rows += [[len(rows) + k, "", "", "", "", ""] for k in range(1, 4 - min(len(rows), 2))]
    table(d, ["№", "Заказчик", "Предмет договора", "Год", "Сумма, сом", "Контакты заказчика"], rows, [0.8, 4, 5, 1.3, 2.4, 3])
    d.add_paragraph("Копии договоров и актов выполненных работ (накладных) прилагаются.")
    signature(d, c); files.append(_save(d, folder, "Опыт аналогичных договоров (таблица)", 1))

    d = new_doc(); _head(d, c, t, "СПРАВКА ОБ ОПЫТЕ")
    d.add_paragraph(f'{p(c, "legal_form", "")} «{p(c, "company_name")}» на рынке {p(c, "years", "___")} лет и имеет опыт '
                    f'поставки аналогичных товаров (выполнения аналогичных работ, услуг). За последние годы исполнены договоры:')
    for e in exp or [{}, {}]:
        d.add_paragraph(f'— {e.get("subject") or "________________"} для {e.get("customer") or "________________"}, '
                        f'{e.get("year") or "____"} г., на сумму {money(e["amount"]) if e.get("amount") else "________"} сом;',
                        style="List Bullet")
    d.add_paragraph("Все договоры исполнены в полном объёме и в установленные сроки, претензий со стороны заказчиков не имеется. "
                    "Подтверждающие документы (копии договоров, актов, отзывов) прилагаются.")
    signature(d, c); files.append(_save(d, folder, "Опыт аналогичных договоров (письмо)", 2))

    d = new_doc(); _head(d, c, t, "ПЕРЕЧЕНЬ ПРИЛАГАЕМЫХ ДОКУМЕНТОВ, ПОДТВЕРЖДАЮЩИХ ОПЫТ")
    rows = [[i, e.get("customer", ""), "№ ____ от ______", "№ ____ от ______", money(e["amount"]) if e.get("amount") else ""]
            for i, e in enumerate(exp or [{}, {}], 1)]
    table(d, ["№", "Заказчик", "Договор (№, дата)", "Акт / накладная (№, дата)", "Сумма, сом"], rows, [0.8, 5, 3.5, 4, 3])
    signature(d, c); files.append(_save(d, folder, "Опыт аналогичных договоров (перечень документов)", 3))
    return files


def gen_conflict(t, det, c, offer, folder):
    org, files = t.get("org", "________________"), []
    who = f'{p(c, "legal_form", "")} «{p(c, "company_name")}»'.strip()
    d = new_doc(); _head(d, c, t, "ДЕКЛАРАЦИЯ ОБ ОТСУТСТВИИ КОНФЛИКТА ИНТЕРЕСОВ")
    d.add_paragraph(f"{who} (ИНН {p(c, 'inn')}) настоящим подтверждает, что между участником и закупающей организацией "
                    f"{org}, её должностными лицами и членами конкурсной комиссии отсутствует конфликт интересов, "
                    "участник не является аффилированным лицом закупающей организации.")
    d.add_paragraph(f"Бенефициарные владельцы участника: {p(c, 'beneficiaries')}.")
    d.add_paragraph("Участник осведомлён, что предоставление недостоверных сведений является основанием для отклонения заявки "
                    "и ответственности в соответствии с Законом Кыргызской Республики «О государственных закупках».")
    signature(d, c); files.append(_save(d, folder, "Декларация о конфликте интересов", 1))

    d = new_doc(); _head(d, c, t, "ИНФОРМАЦИЯ ОБ АФФИЛИРОВАННОСТИ")
    d.add_paragraph(f"Настоящим сообщаем, что в соответствии с частью 4 статьи 6 Закона Кыргызской Республики "
                    f"«О государственных закупках» у {who} на {datetime.now():%d.%m.%Y} отсутствует состояние "
                    f"аффилированности с {org}.")
    d.add_paragraph("Список бенефициарных владельцев:")
    for b in [x.strip() for x in re.split(r"[;\n]", c.get("beneficiaries") or "") if x.strip()] or ["________________"]:
        d.add_paragraph(f"- {b}")
    signature(d, c); files.append(_save(d, folder, "Информация об аффилированности", 2))

    d = new_doc(); _head(d, c, t, "СВЕДЕНИЯ О БЕНЕФИЦИАРНЫХ ВЛАДЕЛЬЦАХ")
    bl = [x.strip() for x in re.split(r"[;\n]", c.get("beneficiaries") or "") if x.strip()] or [""]
    table(d, ["№", "ФИО", "Гражданство", "Доля участия, %", "Адрес проживания"], [[i, b, "", "", ""] for i, b in enumerate(bl, 1)],
          [0.8, 5.5, 3, 2.7, 5])
    signature(d, c); files.append(_save(d, folder, "Сведения о бенефициарах", 3))
    return files


def gen_warranty(t, det, c, offer, folder):
    files, who = [], f'{p(c, "legal_form", "")} «{p(c, "company_name")}»'.strip()
    dl = offer.get("delivery") or "____ календарных дней"
    wr = offer.get("warranty") or (det.get("fields") or {}).get("_warranty") or "____ месяцев"
    d = new_doc(); _head(d, c, t, "ГАРАНТИЙНОЕ ПИСЬМО")
    d.add_paragraph(f"{who} гарантирует в случае признания победителем поставку товара в течение {dl} "
                    "после заключения договора, в полном объёме, надлежащего качества, новым и не бывшим в употреблении.")
    signature(d, c); files.append(_save(d, folder, "Гарантийное письмо о сроках поставки", 1))
    d = new_doc(); _head(d, c, t, "ГАРАНТИЙНОЕ ПИСЬМО О ГАРАНТИЙНОМ ОБСЛУЖИВАНИИ")
    d.add_paragraph(f"{who} гарантирует, что на поставляемый товар предоставляется гарантия сроком {wr} с даты подписания "
                    "акта приёма-передачи. В гарантийный период выявленные дефекты устраняются за счёт поставщика "
                    "в течение ___ рабочих дней с момента получения уведомления, неисправный товар заменяется новым.")
    signature(d, c); files.append(_save(d, folder, "Гарантийное письмо о гарантии и обслуживании", 2))
    d = new_doc(); _head(d, c, t, "ГАРАНТИЙНОЕ ПИСЬМО")
    d.add_paragraph(f"{who} настоящим гарантирует:")
    for x in [f"поставку товара в течение {dl} после заключения договора;", f"гарантийный срок — {wr};",
              "соответствие товара технической спецификации конкурсной документации;",
              "доставку, погрузку и разгрузку за счёт поставщика до места, указанного заказчиком;",
              "внесение гарантийного обеспечения исполнения договора, если это требуется."]:
        d.add_paragraph(x, style="List Bullet")
    signature(d, c); files.append(_save(d, folder, "Гарантийное письмо (общее)", 3))
    return files


def gen_service(t, det, c, offer, folder):
    files, who = [], f'{p(c, "legal_form", "")} «{p(c, "company_name")}»'.strip()
    sc = c.get("service_center") or "________________ (адрес)"
    for i, (head, text) in enumerate([
        ("ПИСЬМО О НАЛИЧИИ СЕРВИСНОГО ЦЕНТРА", f"{who} сообщает, что располагает сервисным центром по адресу: {sc}. "
         "Сервисный центр обеспечивает гарантийное и послегарантийное обслуживание поставляемого товара."),
        ("ГАРАНТИЙНОЕ ПИСЬМО О СЕРВИСНОМ ОБСЛУЖИВАНИИ", f"{who} гарантирует сервисное обслуживание поставленного товара "
         f"силами собственного сервисного центра ({sc}) / по договору с авторизованным сервисным центром "
         "______________ (наименование, адрес). Выезд специалиста — в течение ___ часов после заявки."),
    ], 1):
        d = new_doc(); _head(d, c, t, head); d.add_paragraph(text)
        signature(d, c); files.append(_save(d, folder, "Сервисный центр", i))
    return files


def gen_techspec(t, det, c, offer, folder):
    files, items = [], _products(det, offer)
    d = new_doc(); _head(d, c, t, "ТЕХНИЧЕСКОЕ ПРЕДЛОЖЕНИЕ")
    d.add_paragraph("Таблица соответствия предлагаемого товара технической спецификации заказчика:")
    table(d, ["№", "Лот", "Требование заказчика", "Предлагаемый товар (марка, модель, характеристики)", "Производитель, страна", "Соответствие"],
          [[i, x["lot"], x["spec"] or x["name"], "", "", "Да"] for i, x in enumerate(items, 1)], [0.7, 1.6, 5.2, 5, 2.5, 1.8])
    signature(d, c); files.append(_save(d, folder, "Техническое предложение (таблица соответствия)", 1))
    d = new_doc(); _head(d, c, t, "ПИСЬМО О СООТВЕТСТВИИ ТЕХНИЧЕСКОЙ СПЕЦИФИКАЦИИ")
    d.add_paragraph(f'{p(c, "legal_form", "")} «{p(c, "company_name")}» подтверждает, что предлагаемый товар полностью '
                    "соответствует требованиям технической спецификации конкурсной документации, является новым, "
                    "не бывшим в употреблении, и поставляется с документами, подтверждающими качество.")
    for x in items:
        d.add_paragraph(f"{x['lot']} — {x['name']}: {x['qty']} {x['unit']}", style="List Bullet")
    signature(d, c); files.append(_save(d, folder, "Письмо о соответствии спецификации", 2))
    d = new_doc(); _head(d, c, t, "СПЕЦИФИКАЦИЯ ПОСТАВЛЯЕМОГО ТОВАРА")
    table(d, ["№", "Наименование", "Характеристики", "Ед.", "Кол-во", "Срок поставки"],
          [[i, x["name"], x["spec"], x["unit"], x["qty"], offer.get("delivery", "")] for i, x in enumerate(items, 1)],
          [0.7, 4, 6.3, 1.5, 1.8, 2.5])
    signature(d, c); files.append(_save(d, folder, "Спецификация товара", 3))
    return files


def gen_estimate(t, det, c, offer, folder):
    files, items = [], _products(det, offer)
    lots = offer.get("lots", [])
    d = new_doc(); _head(d, c, t, "СМЕТА")
    rows, total = [], 0.0
    for i, l in enumerate(lots, 1):
        q = float(l.get("qty") or 1) or 1
        rows.append([i, l.get("name", ""), l.get("unit", ""), f"{q:g}", money(l["price"] / q), money(l["price"])])
        total += l["price"]
    rows.append(["", "ИТОГО", "", "", "", money(total)])
    table(d, ["№", "Наименование", "Ед.", "Кол-во", "Цена, сом", "Сумма, сом"], rows, [0.8, 7, 1.5, 2, 2.6, 3])
    d.add_paragraph("Цены указаны с учётом всех налогов, доставки, погрузки-разгрузки.")
    signature(d, c); files.append(_save(d, folder, "Смета по лотам", 1))
    d = new_doc(); _head(d, c, t, "СМЕТА (ДЕТАЛЬНАЯ)")
    table(d, ["№", "Наименование и описание", "Ед.", "Кол-во", "Цена, сом", "Сумма, сом"],
          [[i, f"{x['name']}. {x['spec']}"[:400], x["unit"], x["qty"], "", ""] for i, x in enumerate(items, 1)]
          + [["", "ИТОГО", "", "", "", money(total)]], [0.8, 8, 1.4, 1.8, 2.2, 2.7])
    d.add_paragraph("Цены за единицу впишите по каждой позиции; итог должен совпадать с ценовым предложением.")
    signature(d, c); files.append(_save(d, folder, "Смета детальная по товарам", 2))
    d = new_doc(); _head(d, c, t, "КАЛЬКУЛЯЦИЯ СТОИМОСТИ")
    table(d, ["Статья затрат", "Сумма, сом"], [["Стоимость товара", ""], ["Доставка до места поставки", ""],
                                              ["Погрузка-разгрузка", ""], ["Налоги и сборы", ""], ["ИТОГО", money(total)]], [10, 6])
    signature(d, c); files.append(_save(d, folder, "Калькуляция стоимости", 3))
    return files


def gen_photos(t, det, c, offer, folder):
    files, items = [], _products(det, offer)
    d = new_doc(); _head(d, c, t, "ФОТОТАБЛИЦА ПРЕДЛАГАЕМОГО ТОВАРА")
    table(d, ["№", "Наименование и характеристики", "Фото (вставьте изображение)"],
          [[i, f"{x['name']}\n{x['spec']}"[:300], "\n\n\n\n\n"] for i, x in enumerate(items, 1)], [0.8, 7, 9])
    signature(d, c); files.append(_save(d, folder, "Фототаблица", 1))
    d = new_doc(); _head(d, c, t, "ОПИСАНИЕ ПРЕДЛАГАЕМОГО ТОВАРА")
    for i, x in enumerate(items, 1):
        d.add_paragraph().add_run(f"{i}. {x['name']}").bold = True
        d.add_paragraph(f"Характеристики: {x['spec']}")
        d.add_paragraph("Производитель / страна: ______________   Фото: (вставьте)\n")
    signature(d, c); files.append(_save(d, folder, "Описание с фото", 2))
    return files


def gen_staff(t, det, c, offer, folder):
    files = []
    d = new_doc(); _head(d, c, t, "СВЕДЕНИЯ О КВАЛИФИКАЦИИ ПЕРСОНАЛА")
    table(d, ["№", "ФИО", "Должность", "Образование, специальность", "Стаж, лет", "Документы (диплом, удостоверение)"],
          [[i, "", "", "", "", ""] for i in range(1, 6)], [0.8, 4, 3, 4, 1.6, 4])
    signature(d, c); files.append(_save(d, folder, "Сведения о персонале (таблица)", 1))
    d = new_doc(); _head(d, c, t, "ПИСЬМО О НАЛИЧИИ ПЕРСОНАЛА")
    d.add_paragraph(f'{p(c, "legal_form", "")} «{p(c, "company_name")}» располагает квалифицированным персоналом в количестве '
                    f'{p(c, "staff", "___")} человек, необходимым для исполнения договора. Копии дипломов и удостоверений прилагаются.')
    signature(d, c); files.append(_save(d, folder, "Письмо о наличии персонала", 2))
    return files


def gen_equipment(t, det, c, offer, folder):
    files = []
    d = new_doc(); _head(d, c, t, "СВЕДЕНИЯ О МАТЕРИАЛЬНО-ТЕХНИЧЕСКОЙ БАЗЕ")
    table(d, ["№", "Наименование (транспорт, оборудование, склад)", "Кол-во", "Собственность / аренда", "Документ"],
          [[i, "", "", "", ""] for i in range(1, 6)], [0.8, 7, 1.8, 3.5, 4])
    signature(d, c); files.append(_save(d, folder, "Материально-техническая база (таблица)", 1))
    d = new_doc(); _head(d, c, t, "ПИСЬМО О НАЛИЧИИ ТРАНСПОРТА И СКЛАДА")
    d.add_paragraph(f'{p(c, "legal_form", "")} «{p(c, "company_name")}» располагает транспортом для доставки товара и складским '
                    "помещением по адресу: ________________. Копии техпаспортов / договоров аренды прилагаются.")
    signature(d, c); files.append(_save(d, folder, "Письмо о транспорте и складе", 2))
    return files


def gen_contract(t, det, c, offer, folder):
    files = []
    d = new_doc(); _head(d, c, t, "ПИСЬМО О СОГЛАСИИ С УСЛОВИЯМИ ПРОЕКТА ДОГОВОРА")
    d.add_paragraph(f'{p(c, "legal_form", "")} «{p(c, "company_name")}» ознакомлен(о) с проектом договора, входящим в состав '
                    "конкурсной документации, и согласен(на) со всеми его условиями. В случае признания победителем "
                    "обязуемся подписать договор в установленный срок.")
    signature(d, c); files.append(_save(d, folder, "Согласие с проектом договора", 1))
    d = new_doc(); _head(d, c, t, "ПРОТОКОЛ РАЗНОГЛАСИЙ К ПРОЕКТУ ДОГОВОРА")
    table(d, ["№", "Пункт договора", "Редакция заказчика", "Предлагаемая редакция", "Обоснование"],
          [[i, "", "", "", ""] for i in range(1, 4)], [0.8, 2.2, 5, 5, 4])
    signature(d, c); files.append(_save(d, folder, "Протокол разногласий (если нужен)", 2))
    return files


GENERATORS = {"experience": gen_experience, "conflict": gen_conflict, "warranty": gen_warranty, "service": gen_service,
              "techspec": gen_techspec, "estimate": gen_estimate, "photos": gen_photos, "staff": gen_staff,
              "equipment": gen_equipment, "contract": gen_contract}


def generate(keys, t, det, company, offer, folder):
    os.makedirs(folder, exist_ok=True)
    out = []
    for k in keys:
        g = GENERATORS.get(k)
        if g:
            try:
                out += g(t, det, company, offer, folder)
            except Exception as e:
                out.append(f"ошибка: {k}: {e}")
    return out
