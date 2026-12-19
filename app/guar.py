"""Гарантийное обеспечение в объявлениях.

ГОКЗ — гарантийное обеспечение конкурсной заявки (иногда ГОПП — предложения):
деньги, которые вносят при подаче заявки и которые потом возвращают. Если его нет —
подаётся «Декларация о гарантии конкурсной заявки».
ГОИД — гарантийное обеспечение исполнения контракта (договора): вносит победитель
при подписании договора, возвращается после исполнения.

parse(detail) читает карточку объявления (поля и текст) и возвращает
{"gokz": G | None, "goik": G | None}, где G = {"kind": "pct"|"sum"|"decl", "pct", "sum", "text", "guess"}.
"""
from __future__ import annotations

import re

_N = r"(\d{1,2}(?:[.,]\d{1,2})?)"
GOKZ_KEY = re.compile(
    r"гарантийн\w*\s+обеспечени\w*\s+(?:конкурсн|предложени|заявк|тендерн)|\bГОКЗ\b|\bГОПП\b|\bGOKZ\b|\bGOPP\b"
    r"|margin\s+competitive\s+application|bid\s+(?:security|guarantee)|обеспечени\w*\s+(?:конкурсной\s+)?заявки", re.I)
GOIK_KEY = re.compile(
    r"обеспечени\w*\s+исполнени\w*\s+(?:договор|контракт)|\bГОИК\b|\bГОИД\b|\bGOIK\b|\bGOID\b"
    r"|performance\s+(?:security|guarantee)|margin\w*\s+(?:of\s+)?(?:contract|performance)", re.I)
NONE_VAL = re.compile(r"^\s*(?:не\s+(?:требуется|предусмотрен\w*|установлен\w*|применяется)|отсутству\w*|нет|-|—|0(?:[.,]0+)?\s*%?"
                      r"|not\s+required|none|no)\s*\.?\s*$", re.I)
DECL = re.compile(r"деклараци\w*(?:\s+о)?\s+гаранти|гарантийн\w*\s+деклараци|деклараци\w*\s+(?:вместо|взамен)\s+(?:ГОКЗ|гарантийн)"
                  r"|^\s*декларац|(?:ГОПП|ГОКЗ)\)?\s*:\s*декларац", re.I)
GOKZ_TXT = re.compile(r"(?:ГОКЗ|ГОПП|гарантийн\w*\s+обеспечени\w*\s+(?:конкурсн\w*\s+заявк\w*|предложени\w*))"
                      r"[^%\n]{0,70}?" + _N + r"\s*%", re.I)
GOIK_TXT = re.compile(r"(?:ГОИК|ГОИД|гарантийн\w*\s+обеспечени\w*\s+исполнени\w*\s+(?:договор|контракт)\w*)"
                      r"[^%\n]{0,70}?" + _N + r"\s*%", re.I)


def _num(s):
    try:
        v = float(s.replace(",", "."))
        return v if 0 < v <= 30 else None
    except (ValueError, AttributeError):
        return None


def _value(v: str):
    """Значение поля «ГОКЗ: …» → описание."""
    v = (v or "").strip()
    if not v:
        return None
    if DECL.search(v):
        return {"kind": "decl", "text": v[:120]}
    m = re.search(_N + r"\s*%", v)
    if m and _num(m.group(1)):
        return {"kind": "pct", "pct": _num(m.group(1)), "text": v[:120]}
    if NONE_VAL.match(v):
        return {"kind": "decl", "text": v[:120]}
    digits = re.sub(r"[^\d.,]", "", v)
    try:
        amount = float(digits.replace(" ", "").replace(",", ".")) if digits else 0
    except ValueError:
        amount = 0
    if amount >= 100:
        return {"kind": "sum", "sum": amount, "text": v[:120]}
    return None


def _from_fields(fields: dict, key_rx):
    for k, v in fields.items():
        if k.startswith("_"):
            continue
        if key_rx.search(k):
            if re.search(r"%|процент", k, re.I) and re.fullmatch(r"\s*" + _N + r"\s*", v or "") and _num(v.strip()):
                return {"kind": "pct", "pct": _num(v.strip()), "text": f"{v.strip()}%"}
            g = _value(v)
            if g:
                return g
    return None


def _text(detail: dict) -> str:
    parts = []
    for k, v in (detail.get("fields") or {}).items():
        if not k.startswith("_"):
            parts.append(f"{k}: {v}")
    parts += [str(r) for r in detail.get("requirements") or []]
    for l in detail.get("lots") or []:
        parts.append(" ".join(str(l.get(x, "")) for x in ("name", "terms", "place")))
    return "\n".join(parts)


def parse(detail: dict, can_guess=True) -> dict:
    """can_guess — если про ГОКЗ ничего не сказано, считать, что его нет (декларация).
    Для госпорталов так и есть; для частных сайтов — не гадаем."""
    fields = detail.get("fields") or {}
    gokz = _from_fields(fields, GOKZ_KEY)
    if not gokz and fields.get("_gopp"):
        gokz = _value(fields["_gopp"])
    goik = _from_fields(fields, GOIK_KEY)
    txt = _text(detail)
    if not gokz:
        m = GOKZ_TXT.search(txt)
        if m and _num(m.group(1)):
            gokz = {"kind": "pct", "pct": _num(m.group(1)), "text": m.group(0)[:120]}
        elif re.search(r"деклараци\w*(?:\s+о)?\s+гарантии\s+(?:конкурсн|заявк|предложени)", txt, re.I):
            gokz = {"kind": "decl", "text": "в объявлении — декларация о гарантии заявки"}
    if not goik:
        m = GOIK_TXT.search(txt)
        if m and _num(m.group(1)):
            goik = {"kind": "pct", "pct": _num(m.group(1)), "text": m.group(0)[:120]}
    if not gokz and can_guess and (fields or detail.get("lots")):
        gokz = {"kind": "decl", "guess": True, "text": "в объявлении ГОКЗ не указано"}
    if goik and goik["kind"] == "decl":   # «нет ГОИД» — просто не показываем
        goik = None
    return {"gokz": gokz, "goik": goik}


def amount(g: dict | None, base: float) -> float:
    """Сумма гарантии в сомах (процент от суммы)."""
    if not g:
        return 0.0
    if g.get("kind") == "sum":
        return float(g.get("sum") or 0)
    if g.get("kind") == "pct" and base:
        return round(base * g["pct"] / 100, 2)
    return 0.0
