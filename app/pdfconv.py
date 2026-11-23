"""PDF-копии документов пакета: рядом с каждым Word/Excel — такой же PDF.

Чем делаем PDF (что найдётся на компьютере):
1) Microsoft Word и Excel — лучший вид, один в один как на экране;
2) LibreOffice (бесплатный) — если Office не установлен.
Оригиналы Word/Excel не трогаем.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

WORD_EXT = (".docx", ".doc", ".rtf", ".odt")
EXCEL_EXT = (".xlsx", ".xls", ".ods")
SKIP_DIRS = ("Документация_заказчика",)     # файлы заказчика не трогаем
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _has_com(progid):
    if os.name != "nt":
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + r"\CLSID"))
        return True
    except OSError:
        return False


def _soffice():
    cands = [shutil.which("soffice"), shutil.which("libreoffice")]
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def engines():
    """Что есть для преобразования."""
    return {"word": _has_com("Word.Application"), "excel": _has_com("Excel.Application"), "soffice": _soffice()}


def engine_name(e=None):
    e = e or engines()
    if e["word"] and e["excel"]:
        return "Microsoft Word и Excel"
    if e["word"]:
        return "Microsoft Word" + (" + LibreOffice для Excel" if e["soffice"] else "")
    if e["soffice"]:
        return "LibreOffice"
    return ""


def files_to_convert(folder, only_missing=False):
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in sorted(files):
            if fn.startswith(("~$", ".")):
                continue
            if fn.lower().endswith(WORD_EXT + EXCEL_EXT):
                src = os.path.join(root, fn)
                pdf = os.path.splitext(src)[0] + ".pdf"
                if only_missing and os.path.isfile(pdf) and os.path.getmtime(pdf) >= os.path.getmtime(src):
                    continue
                out.append(src)
    return out


_PS = r"""
$ErrorActionPreference = 'Stop'
$job = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0] | ConvertFrom-Json
$res = @()
$word = $null; $excel = $null
try {
  foreach ($f in $job.files) {
    $pdf = [IO.Path]::ChangeExtension($f, '.pdf')
    try {
      $ext = [IO.Path]::GetExtension($f).ToLower()
      if ($ext -in '.xlsx','.xls','.ods') {
        if (-not $excel) { $excel = New-Object -ComObject Excel.Application; $excel.Visible = $false; $excel.DisplayAlerts = $false }
        $wb = $excel.Workbooks.Open($f, 0, $true)
        $wb.ExportAsFixedFormat(0, $pdf)
        $wb.Close($false)
      } else {
        if (-not $word) { $word = New-Object -ComObject Word.Application; $word.Visible = $false; $word.DisplayAlerts = 0 }
        $doc = $word.Documents.Open($f, $false, $true, $false)
        $doc.ExportAsFixedFormat($pdf, 17)
        $doc.Close(0)
      }
      $res += @{ src = $f; ok = $true }
    } catch { $res += @{ src = $f; ok = $false; err = $_.Exception.Message } }
  }
} finally {
  if ($word) { try { $word.Quit() } catch {}; [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) }
  if ($excel) { try { $excel.Quit() } catch {}; [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel) }
}
$res | ConvertTo-Json -Depth 3 | Out-File -Encoding UTF8 -LiteralPath $job.out
"""


def _via_office(files):
    tmp = tempfile.mkdtemp(prefix="tb_pdf_")
    try:
        job, out, script = (os.path.join(tmp, n) for n in ("job.json", "out.json", "conv.ps1"))
        with open(job, "w", encoding="utf-8") as f:
            json.dump({"files": [os.path.abspath(x) for x in files], "out": out}, f, ensure_ascii=False)
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(_PS)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, job],
                       capture_output=True, timeout=90 + 25 * len(files), creationflags=NO_WINDOW)
        try:
            with open(out, encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        data = data if isinstance(data, list) else [data]
        return {os.path.abspath(r["src"]): (bool(r.get("ok")), r.get("err") or "") for r in data}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _via_soffice(files, exe):
    res = {}
    prof = tempfile.mkdtemp(prefix="tb_lo_")    # своя «установка», чтобы не мешать открытому LibreOffice
    try:
        by_dir = {}
        for f in files:
            by_dir.setdefault(os.path.dirname(os.path.abspath(f)), []).append(os.path.abspath(f))
        uri = "file:///" + prof.replace("\\", "/").lstrip("/")
        for d, fs in by_dir.items():
            try:
                subprocess.run([exe, f"-env:UserInstallation={uri}", "--headless", "--norestore", "--convert-to", "pdf",
                                "--outdir", d] + fs, capture_output=True, timeout=120 + 30 * len(fs),
                               creationflags=NO_WINDOW)
            except subprocess.TimeoutExpired:
                pass
            for f in fs:
                ok = os.path.isfile(os.path.splitext(f)[0] + ".pdf")
                res[f] = (ok, "" if ok else "LibreOffice не смог преобразовать файл")
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    return res


def convert(files):
    """Делает PDF рядом с каждым файлом. Возвращает {"done": n, "failed": [(имя, причина)], "engine": "…"}."""
    files = [os.path.abspath(f) for f in files]
    if not files:
        return {"done": 0, "failed": [], "engine": engine_name()}
    e = engines()
    if not (e["word"] or e["excel"] or e["soffice"]):
        raise RuntimeError("Для PDF нужен Microsoft Word или бесплатный LibreOffice — на компьютере не найдено ни того, ни другого.")
    started = time.time()
    res = {}
    words = [f for f in files if f.lower().endswith(WORD_EXT)]
    excels = [f for f in files if f.lower().endswith(EXCEL_EXT)]
    office = [f for f in words if e["word"]] + [f for f in excels if e["excel"]]
    if office:
        try:
            res.update(_via_office(office))
        except Exception as ex:   # Office сломан/заблокирован — пробуем LibreOffice
            res.update({f: (False, str(ex)) for f in office})
    rest = [f for f in files if not res.get(f, (False,))[0]]
    if rest and e["soffice"]:
        res.update(_via_soffice(rest, e["soffice"]))
    failed = []
    done = 0
    for f in files:
        pdf = os.path.splitext(f)[0] + ".pdf"
        ok = os.path.isfile(pdf) and os.path.getmtime(pdf) >= started - 2
        if ok:
            done += 1
        else:
            failed.append((os.path.basename(f), (res.get(f) or (False, "не получилось"))[1] or "не получилось"))
    return {"done": done, "failed": failed, "engine": engine_name(e)}
