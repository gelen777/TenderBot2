"""Формирование пакета документов для участия в тендере."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Cm
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

try:
    from num2words import num2words
except ImportError:  # пакет необязателен
    num2words = None

def _free(path, wait=6.0):
    """Файл открыт в Word/Excel или его держит OneDrive: ждём несколько секунд; если так и не освободился —
    пишем рядом под другим именем («… (2).docx»), чтобы пакет всё равно собрался."""
    if not os.path.exists(path):
        return path
    t0 = time.time()
    while True:
        try:
            with open(path, "r+b"):
                return path
        except PermissionError:
            if time.time() - t0 > wait:
                break
            time.sleep(0.5)
        except OSError:
            return path
    base, ext = os.path.splitext(path)
    for i in range(2, 50):
        alt = f"{base} ({i}){ext}"
        if not os.path.exists(alt):
            return alt
    return f"{base} ({int(time.time())}){ext}"



# ---------------------------------------------------------------- утилиты
def money(x) -> str:
    try:
        return f"{float(x):,.2f}".replace(",", " ").replace(".", ",")
    except (TypeError, ValueError):
        return str(x)


def money_words(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return ""
    som, tyiyn = int(x), int(round((x - int(x)) * 100))
    words = num2words(som, lang="ru") if num2words else str(som)
    return f"{words} сом {tyiyn:02d} тыйын"


def safe_name(s: str, n=60) -> str:
    s = re.sub(r'[\\/:*?"<>|\n\r\t]', " ", s or "")
    return re.sub(r"\s+", "_", s.strip())[:n] or "tender"


def p(c: dict, key: str, default="________________") -> str:
    v = (c.get(key) or "").strip() if isinstance(c.get(key), str) else c.get(key)
    return v if v else default


def new_doc() -> Document:
    d = Document()
    st = d.styles["Normal"]
    st.font.name = "Times New Roman"
    st.font.size = Pt(12)
    for s in d.sections:
        s.left_margin, s.right_margin = Cm(2.5), Cm(1.5)
        s.top_margin, s.bottom_margin = Cm(2), Cm(2)
    return d


def title(d, text, size=14):
    para = d.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = para.add_run(text)
    r.bold = True
    r.font.size = Pt(size)
    return para


def right(d, text):
    para = d.add_paragraph(text)
    para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    return para


def table(d, header, rows, widths=None):
    t = d.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(h))
        run.bold = True
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
    if widths:
        t.autofit = False
        for i, w in enumerate(widths):
            t.columns[i].width = Cm(w)
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    return t


def signature(d, c):
    d.add_paragraph()
    d.add_paragraph(f'{p(c, "director_position", "Руководитель")}  ____________________  {p(c, "director_name")}')
    d.add_paragraph("М.П.                                   «___» ____________ 20___ г.")


# ---------------------------------------------------------------- документы
def doc_application(t, det, c, offer, folder):
    d = new_doc()
    right(d, "Кому: " + t.get("org", ""))
    title(d, "КОНКУРСНАЯ ЗАЯВКА")
    title(d, f'на участие в закупке № {t.get("number")}', 12)
    d.add_paragraph(f'Наименование закупки: «{t.get("name", "")}»')
    d.add_paragraph(
        f'Изучив конкурсную документацию, мы, {p(c, "legal_form", "")} «{p(c, "company_name")}» '
        f'(ИНН {p(c, "inn")}), в лице {p(c, "director_position", "руководителя").lower()} '
        f'{p(c, "director_name")}, действующего на основании {p(c, "basis", "Устава")}, '
        f'предлагаем выполнить поставку/работы/услуги в соответствии с условиями '
        f'конкурсной документации на общую сумму {money(offer["total"])} сом '
        f'({money_words(offer["total"])}), {"включая НДС и все налоги" if c.get("vat_payer") else "включая все налоги и сборы"}.')
    d.add_paragraph("Настоящим подтверждаем, что:")
    items = [
        f'срок поставки/выполнения: {offer.get("delivery") or "согласно конкурсной документации"};',
        f'гарантийный срок: {offer.get("warranty") or "согласно конкурсной документации"};',
        f'заявка действительна в течение {det["fields"].get("_validity") or det["fields"].get("bidValidnessPeriod") or "срока, установленного документацией"} дней с даты вскрытия;',
        "мы не находимся в процессе ликвидации или банкротства, наше имущество не арестовано;",
        "у нас нет задолженности по налогам и страховым взносам;",
        "мы не являемся аффилированными лицами закупающей организации;",
        "в случае признания победителем обязуемся внести гарантийное обеспечение исполнения договора и подписать договор в установленный срок.",
    ]
    for it in items:
        d.add_paragraph(it, style="List Bullet")
    d.add_paragraph("Приложения: ценовое предложение, сведения о квалификации, опыт аналогичных договоров, "
                    "декларация, документы согласно перечню требований.")
    d.add_paragraph(f'Контакты: {p(c, "phone")}, {p(c, "email")}. Адрес: {p(c, "legal_address")}.')
    signature(d, c)
    path = os.path.join(folder, "01_Заявка_на_участие.docx")
    path = _free(path)
    d.save(path)
    return path


def doc_price(t, det, c, offer, folder):
    d = new_doc()
    title(d, "ЦЕНОВОЕ ПРЕДЛОЖЕНИЕ")
    title(d, f'Закупка № {t.get("number")} — «{t.get("name", "")}»', 11)
    d.add_paragraph(f'Участник: {p(c, "legal_form", "")} «{p(c, "company_name")}», ИНН {p(c, "inn")}')
    rows = []
    for i, l in enumerate(offer["lots"], 1):
        rows.append([i, l["number"], l["name"], l.get("qty", 1), l.get("unit", "компл."),
                     money(l["price"] / max(float(l.get("qty", 1) or 1), 1e-9)), money(l["price"])])
    rows.append(["", "", "ИТОГО", "", "", "", money(offer["total"])])
    table(d, ["№", "Лот", "Наименование", "Кол-во", "Ед.", "Цена за ед., сом", "Сумма, сом"], rows,
          [0.8, 2.2, 5.6, 1.4, 1.3, 2.4, 2.4])
    d.add_paragraph()
    d.add_paragraph(f'Общая сумма предложения: {money(offer["total"])} сом ({money_words(offer["total"])}).')
    d.add_paragraph("Цена включает стоимость товара/работ, доставку, разгрузку, монтаж (если требуется), "
                    "все налоги, сборы и прочие расходы участника.")
    if offer.get("delivery"):
        d.add_paragraph(f'Срок поставки/выполнения: {offer["delivery"]}.')
    if offer.get("warranty"):
        d.add_paragraph(f'Гарантия: {offer["warranty"]}.')
    signature(d, c)
    path = os.path.join(folder, "02_Ценовое_предложение.docx")
    path = _free(path)
    d.save(path)

    # Excel с формулами — удобно править цены
    wb = Workbook()
    ws = wb.active
    ws.title = "Ценовое предложение"
    bold = Font(bold=True)
    thin = Side(style="thin", color="999999")
    ws["A1"] = f'Ценовое предложение по закупке № {t.get("number")}'
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = t.get("name", "")
    ws["A3"] = f'Участник: {p(c, "company_name")}, ИНН {p(c, "inn")}'
    head = ["№", "Лот", "Наименование", "Кол-во", "Ед.", "Цена за ед., сом", "Сумма, сом", "Планируемая сумма заказчика"]
    ws.append([])
    ws.append(head)
    hr = ws.max_row
    for col in range(1, len(head) + 1):
        cell = ws.cell(hr, col)
        cell.font = bold
        cell.fill = PatternFill("solid", fgColor="DDE7F0")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for i, l in enumerate(offer["lots"], 1):
        r = hr + i
        qty = float(l.get("qty", 1) or 1)
        ws.append([i, l["number"], l["name"], qty, l.get("unit", "компл."),
                   round(l["price"] / qty, 2), f"=D{r}*F{r}", l.get("planned", 0)])
        ws.cell(r, 6).number_format = ws.cell(r, 8).number_format = "#,##0.00"
        ws.cell(r, 7).number_format = "#,##0.00"
    last = hr + len(offer["lots"])
    ws.cell(last + 1, 3, "ИТОГО").font = bold
    ws.cell(last + 1, 7, f"=SUM(G{hr + 1}:G{last})").font = bold
    ws.cell(last + 1, 8, f"=SUM(H{hr + 1}:H{last})").font = bold
    ws.cell(last + 2, 3, "Снижение от планируемой суммы, %")
    ws.cell(last + 2, 7, f"=IF(H{last + 1}=0,0,1-G{last + 1}/H{last + 1})").number_format = "0.0%"
    for col in (7, 8):
        ws.cell(last + 1, col).number_format = "#,##0.00"
    for row in ws.iter_rows(min_row=hr, max_row=last + 1, max_col=len(head)):
        for cell in row:
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
    for col, w in zip("ABCDEFGH", (5, 10, 50, 9, 8, 16, 16, 18)):
        ws.column_dimensions[col].width = w
    ws.column_dimensions["C"].width = 50
    for r in range(hr + 1, last + 1):
        ws.cell(r, 3).alignment = Alignment(wrap_text=True, vertical="top")
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    xpath = os.path.join(folder, "02_Ценовое_предложение.xlsx")
    xpath = _free(xpath)
    wb.save(xpath)
    return [path, xpath]


def doc_qualification(t, det, c, folder):
    d = new_doc()
    title(d, "СВЕДЕНИЯ О КВАЛИФИКАЦИИ УЧАСТНИКА")
    title(d, f'(анкета участника) — закупка № {t.get("number")}', 11)
    rows = [
        ("Полное наименование", f'{p(c, "legal_form", "")} «{p(c, "company_name")}»'),
        ("ИНН", p(c, "inn")), ("ОКПО", p(c, "okpo")),
        ("Регистрационный номер / дата регистрации", f'{p(c, "reg_number")} от {p(c, "reg_date")}'),
        ("Юридический адрес", p(c, "legal_address")),
        ("Фактический адрес", p(c, "actual_address", p(c, "legal_address"))),
        ("Телефон / e-mail", f'{p(c, "phone")} / {p(c, "email")}'),
        ("Руководитель", f'{p(c, "director_position", "Руководитель")} {p(c, "director_name")}'),
        ("Действует на основании", p(c, "basis", "Устава")),
        ("Банковские реквизиты", f'{p(c, "bank_name")}, БИК {p(c, "bank_bik")}, р/с {p(c, "bank_account")}'),
        ("Плательщик НДС", "Да" if c.get("vat_payer") else "Нет"),
        ("Основной вид деятельности", p(c, "activity")),
        ("Количество сотрудников", p(c, "staff")),
        ("Опыт работы на рынке (лет)", p(c, "years")),
        ("Сервисный центр / склад", p(c, "service_center")),
        ("Бенефициарные владельцы", p(c, "beneficiaries")),
        ("Задолженность по налогам", "Отсутствует (справка ГНС прилагается)"),
        ("Задолженность по страховым взносам", "Отсутствует (справка СФ прилагается)"),
    ]
    table(d, ["Показатель", "Сведения"], rows, [6.5, 10.5])
    signature(d, c)
    path = os.path.join(folder, "03_Сведения_о_квалификации.docx")
    path = _free(path)
    d.save(path)
    return path


def doc_experience(t, det, c, folder):
    d = new_doc()
    title(d, "СВЕДЕНИЯ ОБ ОПЫТЕ ВЫПОЛНЕНИЯ АНАЛОГИЧНЫХ ДОГОВОРОВ")
    title(d, f'закупка № {t.get("number")}', 11)
    exp = [e for e in (c.get("experience") or []) if any(str(v).strip() for v in e.values())]
    rows = [[i, e.get("customer", ""), e.get("subject", ""), e.get("year", ""),
             money(e.get("amount", 0)) if e.get("amount") else "", e.get("contact", "")]
            for i, e in enumerate(exp, 1)] or [["1", "", "", "", "", ""], ["2", "", "", "", "", ""]]
    table(d, ["№", "Заказчик", "Предмет договора", "Год", "Сумма, сом", "Контакт заказчика"], rows,
          [0.8, 4, 5.5, 1.3, 2.4, 3])
    d.add_paragraph()
    d.add_paragraph("Копии договоров и актов выполненных работ (накладных) прилагаются.")
    signature(d, c)
    path = os.path.join(folder, "04_Опыт_аналогичных_договоров.docx")
    path = _free(path)
    d.save(path)
    return path


def doc_declaration(t, det, c, folder):
    d = new_doc()
    right(d, "Кому: " + t.get("org", ""))
    title(d, "ДЕКЛАРАЦИЯ")
    title(d, "об отсутствии конфликта интересов и о соответствии участника", 12)
    d.add_paragraph(
        f'{p(c, "legal_form", "")} «{p(c, "company_name")}» (ИНН {p(c, "inn")}) в лице '
        f'{p(c, "director_name")} настоящим подтверждает, что в связи с участием в закупке '
        f'№ {t.get("number")} «{t.get("name", "")}»:')
    for it in [
        "участник не является аффилированным лицом закупающей организации и её должностных лиц;",
        "между участником и членами конкурсной комиссии отсутствует конфликт интересов;",
        "участник не находится в процессе ликвидации, банкротства, деятельность не приостановлена;",
        "участник не включён в базу данных ненадёжных (недобросовестных) поставщиков;",
        "у участника отсутствует задолженность по налогам и страховым взносам;",
        "сведения о бенефициарных владельцах размещены на портале государственных закупок и актуальны;",
        "вся информация, представленная в конкурсной заявке, является достоверной.",
    ]:
        d.add_paragraph(it, style="List Bullet")
    d.add_paragraph(f'Бенефициарные владельцы: {p(c, "beneficiaries")}')
    d.add_paragraph("Участник осведомлён, что предоставление недостоверных сведений является основанием "
                    "для отклонения конкурсной заявки.")
    signature(d, c)
    path = os.path.join(folder, "05_Декларация.docx")
    path = _free(path)
    d.save(path)
    return path


def doc_guarantee(t, det, c, offer, folder):
    d = new_doc()
    right(d, "Кому: " + t.get("org", ""))
    title(d, "ГАРАНТИЙНОЕ ПИСЬМО")
    d.add_paragraph(
        f'{p(c, "legal_form", "")} «{p(c, "company_name")}» в рамках закупки № {t.get("number")} '
        f'«{t.get("name", "")}» гарантирует:')
    f = det.get("fields", {})
    pts = [
        f'поставку нового, неиспользованного товара надлежащего качества, соответствующего технической спецификации;',
        f'срок поставки/выполнения: {offer.get("delivery") or "согласно документации"};',
        f'гарантийный срок: {offer.get("warranty") or f.get("_warranty") or "согласно документации"};',
        f'устранение дефектов в гарантийный период в срок: {f.get("To ensure the correction of defects under warranty") or "согласно документации"};',
    ]
    if c.get("service_center"):
        pts.append(f'наличие сервисного центра: {c["service_center"]};')
    pts.append("внесение гарантийного обеспечения исполнения договора в форме, установленной документацией.")
    for it in pts:
        d.add_paragraph(it, style="List Bullet")
    signature(d, c)
    path = os.path.join(folder, "06_Гарантийное_письмо.docx")
    path = _free(path)
    d.save(path)
    return path


def doc_checklist(t, det, c, folder, generated, lib=None):
    d = new_doc()
    title(d, "ЧЕК-ЛИСТ ПОДГОТОВКИ ЗАЯВКИ")
    d.add_paragraph(f'Закупка № {t.get("number")} — {t.get("name", "")}')
    d.add_paragraph(f'Заказчик: {t.get("org", "")}')
    d.add_paragraph(f'Планируемая сумма: {money(t.get("amount", 0))} сом. Срок подачи: {t.get("deadline", "")}')
    d.add_paragraph(f'Ссылка: {t.get("url", "")}')
    d.add_paragraph()
    d.add_paragraph().add_run("Требования заказчика (из объявления):").bold = True
    reqs = det.get("requirements") or ["Требования не распознаны — откройте объявление по ссылке и проверьте вручную."]
    table(d, ["№", "Требование", "Чем закрываем", "Готово"],
          [[i, r, ((lib or {}).get("notes") or {}).get(r) or _cover(r), "☐"] for i, r in enumerate(reqs, 1)],
          [0.8, 8, 6.5, 1.5])
    if lib:
        d.add_paragraph()
        d.add_paragraph().add_run("Подобрано из папки «Документы компании»:").bold = True
        if lib.get("files"):
            table(d, ["Документ", "Файл", "Примечание"],
                  [[f["type_name"], f["file"], f.get("why", "")] for f in lib["files"]], [5, 7.5, 4.3])
        else:
            d.add_paragraph("Ничего не подобрано — папка пуста.")
        if lib.get("missing"):
            d.add_paragraph()
            d.add_paragraph().add_run("Не хватает (положите в папку «Документы компании»):").bold = True
            for m in lib["missing"]:
                d.add_paragraph("☐ " + m)
    d.add_paragraph()
    d.add_paragraph().add_run("Сформированные документы:").bold = True
    for g in generated:
        d.add_paragraph(os.path.basename(g), style="List Bullet")
    d.add_paragraph()
    d.add_paragraph().add_run("Не забыть:").bold = True
    for it in ["справка ГНС об отсутствии задолженности (актуальная)",
               "справка Социального фонда об отсутствии задолженности",
               "гарантийное обеспечение конкурсной заявки (ГОКЗ), если требуется: "
               + (det["fields"].get("_gopp") or det["fields"].get("Size Margin competitive application (GOKZ)") or "см. объявление"),
               "подписать заявку ЭЦП и подать на портале до окончания срока",
               "проверить все суммы и реквизиты перед подачей"]:
        d.add_paragraph("☐ " + it)
    path = os.path.join(folder, "00_Чек-лист.docx")
    path = _free(path)
    d.save(path)
    return path


def _cover(req: str) -> str:
    r = req.lower()
    rules = [
        (r"опыт|аналогич|тажрыйба|similar", "04_Опыт + копии договоров"),
        (r"налог|салык|\bгнс", "Справка ГНС"),
        (r"страх|социал", "Справка Социального фонда"),
        (r"конфликт|аффил|бенефиц", "05_Декларация"),
        (r"гарант|кепилд|сервис|тейл", "06_Гарантийное письмо"),
        (r"смет|фото|описан|техн", "Приложить смету / фото / ТХ"),
        (r"лиценз|сертиф", "Копия лицензии/сертификата"),
    ]
    for pat, doc in rules:
        if re.search(r"\b(?:" + pat.replace("\\b", "") + ")", r):
            return doc
    return "Проверить вручную"


# ---------------------------------------------------------------- шаблоны пользователя
def short_fio(fio: str) -> str:
    """«Ибрагимжанов Адилет Ибрагимжанович» → «Ибрагимжанов А.И.»."""
    parts = (fio or "").split()
    if len(parts) < 2:
        return fio or ""
    return parts[0] + " " + "".join(x[0].upper() + "." for x in parts[1:3] if x)


_GEN = {"директор": "директора", "генеральный директор": "генерального директора", "председатель": "председателя",
        "руководитель": "руководителя", "исполнительный директор": "исполнительного директора", "президент": "президента"}


def party_names(c) -> dict:
    """Наименование участника в разных формах — для ИП и для юрлица."""
    lf = (c.get("legal_form") or "").strip()
    name = (c.get("company_name") or "").strip()
    fio = (c.get("director_name") or "").strip()
    sfio = short_fio(fio)
    ip = lf.lower() in ("ип", "индивидуальный предприниматель", "чп") or (not lf and not name and fio)
    pos = (c.get("director_position") or "").strip()
    basis = (c.get("basis") or "").strip()
    if ip:
        who = fio or name
        return {"УчастникКратко": f"ИП {short_fio(who)}", "УчастникПолностью": f"ИП {who}",
                "ПодписантДолжность": pos or "Индивидуальный предприниматель",
                "ПоставщикПреамбула": f"Индивидуальный предприниматель {who}, действующий на основании {basis or 'Патента'}",
                "РуководительКратко": short_fio(who)}
    q = f"«{name}»" if name and not name.startswith(("«", '"')) else name
    return {"УчастникКратко": f"{lf} {q}".strip(), "УчастникПолностью": f"{lf} {q}".strip(),
            "ПодписантДолжность": pos or "Директор",
            "ПоставщикПреамбула": f"{lf} {q}, в лице {_GEN.get((pos or 'директор').lower(), (pos or 'директора').lower())} {fio}, действующего на основании {basis or 'Устава'}".strip(),
            "РуководительКратко": sfio}


def placeholders(t, det, c, offer) -> dict:
    now = datetime.now()
    m = {**party_names(c),
        "Компания": p(c, "company_name", ""), "ОПФ": p(c, "legal_form", ""),
        "ИНН": p(c, "inn", ""), "ОКПО": p(c, "okpo", ""), "РегНомер": p(c, "reg_number", ""),
        "Руководитель": p(c, "director_name", ""), "Должность": p(c, "director_position", ""),
        "Основание": p(c, "basis", "Устава"), "ЮрАдрес": p(c, "legal_address", ""),
        "ФактАдрес": p(c, "actual_address", ""), "Телефон": p(c, "phone", ""),
        "Email": p(c, "email", ""), "Банк": p(c, "bank_name", ""), "БИК": p(c, "bank_bik", ""),
        "Счет": p(c, "bank_account", ""), "Бенефициары": p(c, "beneficiaries", "") or p(c, "director_name", ""),
        "НомерТендера": t.get("number", ""), "НазваниеТендера": t.get("name", ""),
        "Заказчик": t.get("org", ""), "ПланСумма": money(t.get("amount", 0)),
        "СрокПодачи": t.get("deadline", ""), "Метод": t.get("method_ru") or t.get("method", ""),
        "ЦенаПредложения": money(offer["total"]), "ЦенаПрописью": money_words(offer["total"]),
        "ЦенаЧислом": offer["total"],
        "СрокПоставки": offer.get("delivery", ""), "Гарантия": offer.get("warranty", ""),
        "Дата": now.strftime("%d.%m.%Y"), "Год": str(now.year),
        "ДатаПисьма": f"«{now.day:02d}» {MONTHS_GEN[now.month - 1]} {now.year} г.",
        "ДатаПрописью": f"{now.day} {MONTHS_GEN[now.month - 1]} {now.year} года",
        "Лоты": ", ".join(f"({i}) {l.get('name', '')}" for i, l in enumerate(offer.get("lots") or [], 1))
                or (f"(1) {t.get('name', '')}" if t.get("name") else ""),
    }
    g = offer.get("gopp") or {}
    amt = g.get("amount")
    if amt in (None, "") and g.get("percent") not in (None, ""):
        try:
            amt = round(float(t.get("amount", 0) or 0) * float(str(g["percent"]).replace(",", ".")) / 100, 2)
        except ValueError:
            amt = ""
    try:
        amt_f = float(str(amt).replace(" ", "").replace(",", ".")) if amt not in (None, "") else None
    except ValueError:
        amt_f = None
    m.update({
        "ГОПП_Процент": str(g.get("percent", "") or "").rstrip("%").strip(),
        "ГОПП_Сумма": ("" if amt_f is None else (int(amt_f) if amt_f == int(amt_f) else amt_f)),
        "ГОПП_СуммаТекст": "" if amt_f is None else money(amt_f),
        "ГОПП_Прописью": "" if amt_f is None else money_words_cap(amt_f),
        "ГОПП_Счет": g.get("account", ""), "ГОПП_Банк": g.get("bank", ""), "ГОПП_БИК": g.get("bik", ""),
        "ГОПП_Получатель": g.get("recipient") or t.get("org", ""),
    })
    if not m["СрокПоставки"]:
        m["СрокПоставки"] = "3 рабочих дней"
    return m


MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]


def money_words_cap(x) -> str:
    """«Двадцать девять тысяч сто пятьдесят сом, 00 тыйын» — как в платёжных поручениях."""
    x = float(x)
    som, tyiyn = int(x), int(round((x - int(x)) * 100))
    words = num2words(som, lang="ru") if num2words else str(som)
    return f"{words[:1].upper()}{words[1:]} сом, {tyiyn:02d} тыйын"


class OutNumber:
    """Исходящий номер вида 26-001: год + порядковый номер, с новым годом счёт начинается заново."""

    def __init__(self, path):
        self.path = path

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def peek(self):
        d = self._load()
        yy = datetime.now().strftime("%y")
        n = d.get("next", 1) if d.get("yy") == yy else 1
        return f"{yy}-{n:0{int(d.get('pad', 3))}d}"

    def take(self):
        d = self._load()
        yy = datetime.now().strftime("%y")
        if d.get("yy") != yy:
            d.update(yy=yy, next=1)
        n = int(d.get("next", 1))
        d["next"] = n + 1
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        return f"{yy}-{n:0{int(d.get('pad', 3))}d}"

    def set_next(self, n, pad=None):
        d = self._load()
        d.update(yy=datetime.now().strftime("%y"), next=max(1, int(n)))
        if pad is not None:
            d["pad"] = int(pad)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)


PLACEHOLDER_HELP = list(placeholders({}, {"fields": {}}, {}, {"total": 0}).keys()) + ["ИсхНомер"]


def _replace_text(s: str, m: dict) -> str:
    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", lambda x: str(m.get(x.group(1), x.group(0))), s)


def _fill_paragraph(par, m):
    if "{{" not in par.text:
        return
    new = _replace_text(par.text, m)
    if new == par.text:
        return
    runs = par.runs
    if not runs:
        return
    runs[0].text = new
    for r in runs[1:]:
        r.text = ""


def fill_docx_template(src, dst, m):
    d = Document(src)

    def walk(container):
        for par in container.paragraphs:
            _fill_paragraph(par, m)
        for tbl in container.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    walk(cell)
    walk(d)
    for s in d.sections:
        walk(s.header)
        walk(s.footer)
    dst = _free(dst)
    d.save(dst)


def fill_xlsx_template(src, dst, m):
    wb = load_workbook(src)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and "{{" in cell.value:
                    cell.value = _replace_text(cell.value, m)
    dst = _free(dst)
    wb.save(dst)


# ---------------------------------------------------------------- пакет целиком
def build_package(t, det, company, offer, out_root, templates_dir, attachments_func=None, lib=None,
                  std_docs="auto", counter=None, extra_func=None, folder=None):
    import officefill
    folder = folder or os.path.join(out_root, f'{t.get("number")}_{safe_name(t.get("name", ""), 50)}')
    os.makedirs(folder, exist_ok=True)
    generated = []
    tpl_files = [fn for fn in sorted(os.listdir(templates_dir))
                 if not fn.startswith(("~$", ".")) and os.path.isfile(os.path.join(templates_dir, fn))] \
        if os.path.isdir(templates_dir) else []
    make_std = std_docs == "always" or (std_docs == "auto" and not tpl_files)
    if make_std:
        generated.append(doc_application(t, det, company, offer, folder))
        generated += doc_price(t, det, company, offer, folder)
        generated.append(doc_qualification(t, det, company, folder))
        generated.append(doc_experience(t, det, company, folder))
        generated.append(doc_declaration(t, det, company, folder))
        generated.append(doc_guarantee(t, det, company, offer, folder))

    m = placeholders(t, det, company, offer)
    numbers = {}

    def next_value(key):
        if key == "ИсхНомер" and counter is not None:
            return counter.take()
        return None

    for fn in tpl_files:
        src = os.path.join(templates_dir, fn)
        dst = os.path.join(folder, fn)
        dst = _free(dst)
        try:
            if fn.lower().endswith(".docx"):
                officefill.docx_fill(src, dst, m, next_value)
            elif fn.lower().endswith((".xlsx", ".xlsm")):
                officefill.xlsx_fill(src, dst, m, numeric_keys=("ГОПП_Сумма", "ЦенаЧислом"), next_value=next_value)
            else:
                shutil.copy2(src, dst)
            generated.append(dst)
        except Exception as e:
            shutil.copy2(src, dst)
            generated.append(dst)
            numbers.setdefault("_errors", []).append(f"{fn}: {e}")

    # документы, подобранные из папки «Документы компании»
    if lib and lib.get("files"):
        cdir = os.path.join(folder, "Документы_компании")
        os.makedirs(cdir, exist_ok=True)
        for f in lib["files"]:
            dst = os.path.join(cdir, os.path.basename(f["path"]))
            dst = _free(dst)
            try:
                shutil.copy2(f["path"], dst)
                generated.append(dst)
            except Exception:
                pass

    if attachments_func:
        generated += attachments_func(os.path.join(folder, "Документация_заказчика"))
    if extra_func:
        generated += [x for x in extra_func(folder) if os.path.exists(x)]

    generated.insert(0, doc_checklist(t, det, company, folder, generated, lib))

    zpath = folder + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(folder):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, os.path.dirname(folder)))
    return folder, zpath, generated


# ================================================================ после победы: договор и закрывающие
def _parse_d(s):
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime((s or "").strip(), fmt)
        except ValueError:
            pass
    return datetime.now()


def words_cap(x) -> str:
    som = int(float(x))
    w = num2words(som, lang="ru") if num2words else str(som)
    return w[:1].upper() + w[1:]


def deal_values(t, c, deal, items):
    total = round(sum(float(i.get("qty") or 0) * float(i.get("price") or 0) for i in items), 2)
    offer = {"lots": [{"name": i.get("name", "")} for i in items], "total": total,
             "delivery": deal.get("delivery", ""), "warranty": deal.get("warranty", "")}
    v = placeholders(t, {"fields": {}}, c, offer)
    cd = _parse_d(deal.get("contract_date"))
    dd = _parse_d(deal.get("doc_date"))
    mg = MONTHS_GEN
    v.update({
        "НомерДоговора": deal.get("contract_no", ""),
        "ДатаДоговора": f"«{cd.day:02d}» {mg[cd.month - 1]} {cd.year} г.",
        "ДатаДоговораГода": f"«{cd.day:02d}» {mg[cd.month - 1]} {cd.year} года",
        "ДатаДоговораТекст": f"{cd.day} {mg[cd.month - 1]} {cd.year} года",
        "ДатаКавычки": f'"{dd.day:02d}" {mg[dd.month - 1]} {dd.year} г.',
        "ДатаДокумента": dd.strftime("%d.%m.%Y"),
        "НомерДокумента": deal.get("doc_no", ""),
        "Покупатель": deal.get("buyer") or t.get("org", ""),
        "ПокупательАдрес": deal.get("buyer_address", ""), "ПокупательИНН": deal.get("buyer_inn", ""),
        "ПокупательБИК": deal.get("buyer_bik", ""), "ПокупательБанк": deal.get("buyer_bank", ""),
        "ПокупательСчет": deal.get("buyer_account", ""),
        "ПокупательДолжность": deal.get("buyer_position", ""), "ПокупательФИО": deal.get("buyer_fio", ""),
        "ПокупательВЛице": deal.get("buyer_by", "") or "____________________",
        "ПокупательОснование": deal.get("buyer_basis", "") or "Устава",
        "АдресПоставки": deal.get("delivery_address", "") or deal.get("buyer_address", ""),
        "ПредметДоговора": deal.get("subject", "") or t.get("name", ""),
        "ИтогоЧислом": total, "ИтогоТекст": money(total), "ИтогоСловами": words_cap(total),
        "ИтогоПрописью": money_words_cap(total), "КолвоПозиций": len(items),
    })
    return v


def build_after_win(t, company, deal, items, folder, tpl_dir, counter=None):
    import officefill
    os.makedirs(folder, exist_ok=True)
    vals = deal_values(t, company, deal, items)

    def next_value(key):
        if key == "ИсхНомер" and counter is not None:
            return counter.take()
        return None
    out = []
    for fn in sorted(os.listdir(tpl_dir)) if os.path.isdir(tpl_dir) else []:
        if fn.startswith(("~$", ".")):
            continue
        src, dst = os.path.join(tpl_dir, fn), os.path.join(folder, fn)
        dst = _free(dst)
        if fn.lower().endswith(".docx"):
            officefill.docx_fill_full(src, dst, vals, items, next_value)
        elif fn.lower().endswith((".xlsx", ".xlsm")):
            officefill.xlsx_fill_items_openpyxl(src, dst, vals, items, numeric_keys=("ИтогоЧислом",), next_value=next_value)
        else:
            shutil.copy2(src, dst)
        out.append(dst)
    return out, vals
