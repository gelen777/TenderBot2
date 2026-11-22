"""Чтение «Официального информационного письма по банковскому реквизиту».

Порядок: текстовый слой PDF → если его нет, распознавание текста средствами Windows
(встроенный OCR, без интернета) → поиск БИК, расчётного счёта, банка, ИНН, получателя.
Сканеры путают «1» с «\\», «|», «l», «I», «0» с «О» — номера исправляются и проверяются:
первые 3 цифры счёта в Кыргызстане совпадают с началом БИК банка.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile

BANKS_BY_WORD = [
    (r"казначейств", "Центральное казначейство Министерства финансов КР"),
    (r"р\s*с\s*к|rsk", "ОАО «РСК Банк»"),
    (r"айыл", "ОАО «Айыл Банк»"),
    (r"оптима|optima", "ОАО «Оптима Банк»"),
    (r"бакай|bakai", "ОАО «Бакай Банк»"),
    (r"демир|demir", "ЗАО «Демир Кыргыз Интернэшнл Банк»"),
    (r"инвестиционно|kicb|кикб", "ЗАО «Кыргызский Инвестиционно-Кредитный Банк»"),
    (r"халык|halyk", "ОАО «Халык Банк Кыргызстан»"),
    (r"керемет", "ОАО «Керемет Банк»"),
    (r"евразийск|есб", "ОАО «Евразийский Сберегательный Банк»"),
    (r"капитал", "ОАО «Капитал Банк»"),
    (r"компаньон", "ЗАО «Банк Компаньон»"),
    (r"дос.?кредо", "ОАО «Дос-Кредобанк»"),
    (r"бай.?тушум", "ЗАО «Банк Бай-Тушум»"),
    (r"элдик", "ОАО «Элдик Банк»"),
    (r"финка|finca", "ЗАО «ФИНКА Банк»"),
    (r"банк\s+азии|bank of asia", "ЗАО «Банк Азии»"),
    (r"mbank|мбанк|кыргызстан", "ОАО «Мбанк»"),
]
# подтверждённые соответствия начала БИК и банка
BANKS_BY_BIK = {"109": "ОАО «Оптима Банк»", "129": "ОАО «РСК Банк»", "135": "ОАО «Айыл Банк»",
                "440": "Центральное казначейство Министерства финансов КР"}

_TO_DIGIT = str.maketrans({"\\": "1", "|": "1", "l": "1", "I": "1", "!": "1", "]": "1", "[": "1",
                           "O": "0", "o": "0", "О": "0", "о": "0", "D": "0",
                           "З": "3", "з": "3", "б": "6", "S": "5", "B": "8", "В": "8"})


# ---------------------------------------------------------------- текст из файла
def text_from_file(path: str) -> tuple[str, str]:
    """Возвращает (текст, способ)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        t = ""
        try:
            from pypdf import PdfReader
            t = "\n".join((p.extract_text() or "") for p in PdfReader(path).pages[:4])
        except Exception:
            pass
        if len(re.findall(r"[А-Яа-яA-Za-z]", t)) > 40:
            return t, "текстовый слой PDF"
        o = ocr_pdf(path)
        return (o, "скан, " + (LAST_OCR_NOTE or "распознавание Windows")) if o else (t, "скан не распознан: " + (LAST_OCR_NOTE or "нет текста"))
    if ext == ".docx":
        try:
            from docx import Document
            d = Document(path)
            parts = [p.text for p in d.paragraphs]
            for tb in d.tables:
                for row in tb.rows:
                    parts.append(" ".join(c.text for c in row.cells))
            return "\n".join(parts), "Word"
        except Exception:
            return "", "нет текста"
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            return "\n".join(" ".join(str(c) for c in row if c is not None) for ws in wb for row in ws.iter_rows(values_only=True)), "Excel"
        except Exception:
            return "", "нет текста"
    if ext == ".doc":
        return "", "старый формат Word (.doc) — откройте письмо и впишите реквизиты вручную"
    if ext in (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"):
        o = ocr_image(path)
        return o, "распознавание Windows" if o else "нет текста"
    return "", "формат не поддерживается"


def ocr_pdf(path: str) -> str:
    try:
        import pypdfium2 as pdfium
    except Exception:
        return ""
    def pass_(scale):
        out = []
        pdf = pdfium.PdfDocument(path)
        for i in range(min(len(pdf), 3)):
            img = pdf[i].render(scale=scale).to_pil().convert("RGB")
            tmp = os.path.join(tempfile.gettempdir(), f"tb_ocr_{os.getpid()}_{i}.png")
            img.save(tmp)
            out.append(ocr_image(tmp))
            try:
                os.remove(tmp)
            except OSError:
                pass
        return "\n".join(x for x in out if x)
    try:
        t = pass_(2.5)
        if len(re.findall(r"\d", t)) < 12:  # цифр почти нет — пробуем крупнее (мелкий шрифт в сканах)
            t2 = pass_(4.0)
            if len(re.findall(r"\d", t2)) > len(re.findall(r"\d", t)):
                t = t2
        return t
    except Exception as e:  # noqa: BLE001
        global LAST_OCR_NOTE
        LAST_OCR_NOTE = f"не удалось открыть PDF как картинку: {e.__class__.__name__}"
        return ""


LAST_OCR_NOTE = ""


def ocr_image(path: str) -> str:
    """Распознавание текста встроенным в Windows 10/11 механизмом (без интернета)."""
    global LAST_OCR_NOTE
    if not sys.platform.startswith("win"):
        LAST_OCR_NOTE = "распознавание сканов работает только на Windows"
        return ""
    try:
        import asyncio
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapDecoder, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage import FileAccessMode, StorageFile
    except Exception as e:  # noqa: BLE001
        LAST_OCR_NOTE = f"модуль распознавания Windows недоступен ({e.__class__.__name__})"
        return ""

    async def run():
        global LAST_OCR_NOTE
        f = await StorageFile.get_file_from_path_async(os.path.abspath(path))
        stream = await f.open_async(FileAccessMode.READ)
        dec = await BitmapDecoder.create_async(stream)
        bmp = await dec.get_software_bitmap_async()
        try:  # OCR надёжнее всего работает с BGRA8
            if bmp.bitmap_pixel_format != BitmapPixelFormat.BGRA8:
                bmp = SoftwareBitmap.convert(bmp, BitmapPixelFormat.BGRA8, BitmapAlphaMode.PREMULTIPLIED)
        except Exception:
            pass
        eng, used = None, ""
        for lang in ("ru", "ru-RU"):
            try:
                if OcrEngine.is_language_supported(Language(lang)):
                    eng, used = OcrEngine.try_create_from_language(Language(lang)), "русский"
                    break
            except Exception:
                pass
        if eng is None:
            eng = OcrEngine.try_create_from_user_profile_languages()
            used = "язык Windows по умолчанию (русский пакет распознавания не установлен — цифры читаются, название банка определяется по БИК)"
        if eng is None:
            LAST_OCR_NOTE = "в Windows не установлен ни один язык распознавания текста"
            return ""
        res = await eng.recognize_async(bmp)
        LAST_OCR_NOTE = f"распознавание: {used}"
        return "\n".join(line.text for line in res.lines) if res.lines else (res.text or "")
    try:
        return asyncio.run(run())
    except Exception as e:  # noqa: BLE001
        LAST_OCR_NOTE = f"ошибка распознавания: {e.__class__.__name__}: {str(e)[:80]}"
        return ""


# ---------------------------------------------------------------- разбор реквизитов
def _digits(token: str) -> str:
    return re.sub(r"\D", "", token.translate(_TO_DIGIT))


def parse_requisites(text: str, org: str = "") -> dict:
    t = text or ""
    low = t.lower()
    res = {"bik": "", "account": "", "bank": "", "inn": "", "recipient": "", "found": False}
    # БИК
    m = re.search(r"(?:бик|bik|в[iі]к|6ик|мфо)[^\w]{0,6}([\d\\|lIOoОоЗ!\]\s]{6,12})", t, re.I)
    if m:
        d = _digits(m.group(1))
        if len(d) >= 6:
            res["bik"] = d[:6]
    # кандидаты счетов: «кусочки», похожие на 16 цифр
    cands = []
    for mm in re.finditer(r"[\d\\|lIOoОоЗ!\]\s-]{14,30}", t):
        d = _digits(mm.group(0))
        if len(d) == 16:
            near = low[max(0, mm.start() - 60):mm.start()]
            score = 2 if re.search(r"р\s*/\s*с|р/сч|расч|сч[её]т|счет|iban|лицев", near) else 0
            if res["bik"] and d[:3] == res["bik"][:3]:
                score += 3
            cands.append((score, d))
    if cands:
        cands.sort(reverse=True)
        res["account"] = cands[0][1]
    if not res["bik"] and res["account"]:
        # БИК без подписи: 6 цифр, начинающиеся как счёт
        for mm in re.finditer(r"(?<!\d)(\d{6})(?!\d)", t):
            if mm.group(1)[:3] == res["account"][:3]:
                res["bik"] = mm.group(1)
                break
    # ИНН (14 цифр)
    m = re.search(r"инн[^\w]{0,6}([\d\\|lIOoОо\s]{14,20})", t, re.I)
    if m:
        d = _digits(m.group(1))
        if len(d) >= 14:
            res["inn"] = d[:14]
    # банк
    for pat, name in BANKS_BY_WORD:
        if re.search(pat, low):
            res["bank"] = name
            break
    if not res["bank"] and res["bik"][:3] in BANKS_BY_BIK:
        res["bank"] = BANKS_BY_BIK[res["bik"][:3]]
    if res["bik"][:3] in BANKS_BY_BIK and res["bank"] != BANKS_BY_BIK[res["bik"][:3]]:
        res["bank"] = BANKS_BY_BIK[res["bik"][:3]]  # БИК надёжнее распознанного названия
    # получатель
    m = re.search(r"получател[ья][:\s]+([^\n]{5,120})", t, re.I)
    res["recipient"] = (m.group(1).strip(" .,:") if m else "") or org
    res["found"] = bool(res["account"] or res["bik"])
    return res
