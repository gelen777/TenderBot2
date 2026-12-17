"""Умный поиск «как в Google»: любые формы слова (рус./кырг.), опечатки,
поиск по названию, заказчику и номеру, ранжирование по релевантности."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

RU_END = sorted("""ировать ировал ирования ование ования ованный ованная ованного
ться ется ются ение ения ений ению ением ениях ость ости остей
ами ями ого его ому ему ыми ими ах ях ов ев ей ий ый ой ая яя ое ее ые ие ую юю ом ем ам ям ых их
ка ки ку кой ок ть ия ии ию а я ы и у ю е о ь""".split(), key=len, reverse=True)
KY_END = sorted("""лардын лердин дардын дердин тардын тердин ларды лерди дарды дерди тарды терди
лары лери дары дери тары тери лар лер дар дер тар тер нын нин дын дин тын тин
ны ни ды ди ты ти га ге ка ке да де та те дан ден тан тен ын ин ун үн""".split(), key=len, reverse=True)
STOP = {"и", "в", "на", "для", "по", "с", "к", "о", "из", "у", "а", "же", "или", "не", "до", "от", "за", "при",
        "жана", "үчүн", "менен"}
SYN = {  # частые синонимы / переводы
    "камер": ["видеокамер", "видеонаблюден"], "видеонаблюден": ["камер"],
    "компьютер": ["пк", "ноутбук", "моноблок"], "ноутбук": ["компьютер"],
    "мебел": ["стол", "стул", "шкаф"], "ремонт": ["оңдо", "капитальн"],
    "продукт": ["азык", "питан"], "питан": ["продукт", "азык"],
    "топлив": ["бензин", "дизел", "гсм"], "гсм": ["топлив", "бензин"],
    "канц": ["канцеляр", "бумаг"], "канцеляр": ["канц", "бумаг"],
    "строител": ["курулуш"], "курулуш": ["строител"],
    "крыш": ["кровл"], "кровл": ["крыш"], "авто": ["автомобил", "машин", "унаа"],
    "автомобил": ["машин", "унаа"], "уголь": ["көмүр"], "көмүр": ["уголь", "угл"],
    "лекарств": ["медикамент", "препарат", "дары"], "медикамент": ["лекарств", "препарат"],
    "принтер": ["мфу", "картридж"], "картридж": ["принтер", "тонер"],
    "моноблок": ["компьютер"], "мфу": ["принтер"], "оргтехник": ["компьютер", "принтер", "мфу"],
    "бензин": ["гсм", "топлив"], "дизел": ["гсм", "топлив", "солярк"], "солярк": ["дизел"],
    "медицин": ["медикамент", "лекарств", "дары"], "дары": ["лекарств", "медикамент"],
    "одежд": ["спецодежд", "униформ", "кийим"], "кийим": ["одежд", "спецодежд"], "обув": ["сапог", "ботин"],
    "нан": ["хлеб"], "молок": ["сүт"], "сүт": ["молок"],
    "дорог": ["асфальт", "жол"], "жол": ["дорог"], "асфальт": ["дорог"],
    "окн": ["стеклопакет", "терезе"], "терезе": ["окн"], "двер": ["эшик"], "эшик": ["двер"],
    "отоплен": ["котел", "жылуу"], "котел": ["отоплен"], "электр": ["кабел", "светильник"],
    "уборк": ["клининг", "тазала"], "клининг": ["уборк"], "охран": ["кайтоо"], "кайтоо": ["охран"],
    "транспорт": ["перевоз", "автобус"], "перевоз": ["транспорт"], "учебник": ["книг", "китеп"], "китеп": ["книг", "учебник"],
    "интернет": ["связ", "сеть"], "сервер": ["компьютер"], "программн": ["лиценз", "софт"],
}


def _syn(qs: str) -> list[str]:
    out = []
    for k, v in SYN.items():
        if qs.startswith(k) or (len(qs) >= 4 and k.startswith(qs)):
            out += v
    return [x for x in dict.fromkeys(out) if x != qs]


def norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    return re.sub(r"[«»\"'(),.;:!?/\\\-–—_№#]+", " ", s)


def stem(w: str) -> str:
    if len(w) <= 4 or w.isdigit():
        return w
    for suf in KY_END + RU_END:
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[:-len(suf)]
    return w


LAT = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и", "j": "ж", "k": "к",
       "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в",
       "w": "в", "x": "кс", "y": "ы", "z": "з"}


def translit(w: str) -> str:
    """mbank → мбанк (название организации латиницей)."""
    return "".join(LAT.get(ch, ch) for ch in w)


from functools import lru_cache


def tokens(text: str, lat: bool = True) -> list[str]:
    out = []
    for w in norm(text).split():
        if not w or w in STOP:
            continue
        out.append(w)
        if lat and re.search(r"[a-z]", w):
            out.append(translit(w))
    return out


def org_tokens(text: str) -> list[str]:
    """Слова названия организации + склеенные соседние («М Банк» → «мбанк») + латиница по-русски."""
    t = tokens(text)
    raw = [w for w in norm(text).split() if w]
    glued = [raw[i] + raw[i + 1] for i in range(len(raw) - 1)]
    glued += [translit(g) for g in glued if re.search(r"[a-z]", g)]
    return t + glued


class Query:
    def __init__(self, text: str):
        self.raw = text.strip()
        self.words = [w for w in tokens(text, lat=False)]
        self.stems = [stem(w) for w in self.words]

    def __bool__(self):
        return bool(self.words)


def fleeting(w: str) -> str:
    """Беглая гласная: уголь → угл (угля, углем), ремень → ремн, замок → замк. Нет — пустая строка."""
    b = re.sub(r"[ое]([^аеиоуыэюяь])ь?$", r"\1", w)
    return b if b != w and len(b) >= 3 else ""


@lru_cache(maxsize=20000)
def _prep(text: str, org: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Слова и основы текста — считаются один раз на объявление (поиск при наборе не тормозит)."""
    toks = tuple(org_tokens(text) if org else tokens(text))
    return toks, tuple(stem(x) for x in toks)


@lru_cache(maxsize=200000)
def _word_match(qs: str, qw: str, toks: tuple, stems_: tuple) -> tuple[float, str, str]:
    """(оценка, как найдено, каким словом объявления). Как: exact / syn / typo."""
    best, kind, word = 0.0, "", ""
    alts = [qs] + _syn(qs)
    fl = fleeting(qw)

    def put(sc, k, w):
        nonlocal best, kind, word
        if sc > best:
            best, kind, word = sc, k, w

    for t, ts in zip(toks, stems_):
        if fl and t.startswith(fl) and len(t) - len(fl) <= 3:   # «угля», но не «угловой»
            put(3.0, "exact", t)
        for i, a in enumerate(alts):
            k, kk = (1.0, "exact") if i == 0 else (0.7, "syn")
            if ts == a or t == qw:
                put(3 * k, kk, t)
            elif len(a) >= 3 and (t.startswith(a) or ts.startswith(a)):
                put(2.5 * k, kk, t)
            elif len(a) >= 4 and a in t:
                put(2 * k, kk, t)        # «камер» в «видеокамеры»
            elif len(a) >= 5 and len(ts) >= 5 and max(SequenceMatcher(None, a, ts).ratio(),
                                                       SequenceMatcher(None, a, ts[:len(a) + 1]).ratio()) >= 0.8:
                put(1.2 * k, "typo", t)      # опечатка
        if best >= 3:
            break
    return best, kind, word


def _word_score(qs: str, qw: str, toks, stems_) -> float:
    return _word_match(qs, qw, tuple(toks), tuple(stems_))[0]


def _analyze(t: dict, q: Query):
    """Оценка + объяснение по каждому слову запроса: [(слово, как, где, слово объявления)]."""
    name, num = t.get("name", ""), str(t.get("number", ""))
    org = " ".join(filter(None, [t.get("org", ""), t.get("category", "")]))
    ntoks, nst = _prep(name, False)
    otoks, ost = _prep(org, True)
    total, hits, found, why = 0.0, [], 0, []
    for qw, qs in zip(q.words, q.stems):
        if qw.isdigit() and len(qw) >= 4 and qw in num:
            total += 5; hits.append(qw); found += 1; why.append((qw, "number", "number", qw))
            continue
        sn, kn, wn = _word_match(qs, qw, ntoks, nst)
        so, ko, wo = _word_match(qs, qw, otoks, ost)
        so *= 0.6
        s, k, w, where = (sn, kn, wn, "name") if sn >= so else (so, ko, wo, "org")
        if not s and re.search(r"[a-z]", qw):        # mbank → мбанк
            tq = translit(qw)
            sn, kn, wn = _word_match(stem(tq), tq, ntoks, nst)
            so, ko, wo = _word_match(stem(tq), tq, otoks, ost)
            so *= 0.6
            s, k, w, where = (sn, "translit", wn, "name") if sn >= so else (so, "translit", wo, "org")
        if s > 0:
            total += s; hits.append(qw); found += 1; why.append((qw, k, where, w))
    if q.raw and norm(q.raw).strip() in norm(name):
        total += 3  # фраза целиком
    return total, hits, found, why


def score(t: dict, q: Query) -> tuple[float, list[str], int]:
    """Возвращает (оценка, найденные слова, сколько слов запроса найдено)."""
    total, hits, found, _ = _analyze(t, q)
    return total, hits, found


def explain(t: dict, q: Query) -> tuple[list[str], list[str]]:
    """Почему тендер найден — короткие подписи для карточки, и какие слова объявления подсветить."""
    labels, extra = [], []
    for qw, kind, where, word in _analyze(t, q)[3]:
        tail = " (в заказчике)" if where == "org" else ""
        if kind == "syn":
            labels.append(f"{word} — синоним «{qw}»{tail}")
        elif kind == "typo":
            labels.append(f"«{qw}» → {word} (опечатка){tail}")
        elif kind == "number":
            labels.append(f"номер {qw}")
        elif kind == "translit":
            labels.append(f"«{qw}» латиницей → {word}{tail}")
        else:
            labels.append(f"«{qw}»{tail}")
        if word and kind in ("syn", "typo", "translit"):
            extra.append(word)
    return labels, extra


def matches(t: dict, q: Query, mode="all") -> tuple[float, list[str]]:
    s, hits, found = score(t, q)
    if mode == "all" and found < len(q.words):
        return 0.0, []
    return (s, hits) if found else (0.0, [])


def site_terms(text: str) -> list[str]:
    """Что вписывать в поиск самого сайта: основы слов (чтобы найти все формы)."""
    q = Query(text)
    if not q:
        return []
    # по самому «узкому» слову фразы (не «ремонт», «поставка»…) — остальное отфильтруем у себя
    generic = ("ремонт", "приобрет", "поставк", "закупк", "услуг", "работ", "товар", "сатып", "алуу", "оказан",
               "выполн", "изготов", "строит", "для")
    words = [w for w in q.words if not w.isdigit() or len(w) >= 6]
    specific = [w for w in words if not any(stem(w).startswith(g) or g.startswith(stem(w)) for g in generic)] or words
    w = max(specific, key=len)
    s = stem(w)
    out = [s if len(s) >= 4 else w]
    fl = fleeting(w)                 # сайт ищет подстроку: «угол» не найдёт «угля», поэтому спрашиваем и «угл»
    if fl and fl not in out:
        out.append(fl)
    return out


def highlight_terms(q: Query) -> list[str]:
    return list(dict.fromkeys(q.stems + q.words))
