"""Приведение значений из документов к сравнимому виду.

Здесь живёт большая часть ложных срабатываний: «45 500,00» и «45,500.00»,
«Ltd» и «Limited», «Тошкент» и «Toshkent», «Чукурсай» и «Tashkent».
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher

# ---------- числа ----------

def parse_number(x) -> float | None:
    """«45 500,00», «45,500.00», «45.500,00», «USD46000,00» → float.

    Неоднозначный «45.500» (одна точка, три знака после) читается как тысячи:
    в денежных суммах три знака после запятой почти не встречаются.
    """
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace(" ", " ").replace(" ", " ")
    s = re.sub(r"[^\d,.\-' ]", "", s).replace(" ", "").replace("'", "").strip("-.,")
    if not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        elif all(len(p) == 3 for p in parts[1:]):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.split(".")[1]) == 3):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


# ---------- даты ----------

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7,
    "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}


def parse_date(x) -> date | None:
    """ISO, dd.mm.yyyy, dd/mm/yyyy (американский mm/dd не поддерживаем намеренно),
    YYMMDD из MT700, «22 SEP 2026», «22 сентября 2026»."""
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    s = str(x).strip().lower()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y.%m.%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    if re.fullmatch(r"\d{6}", s):
        return date(2000 + int(s[:2]), int(s[2:4]), int(s[4:6]))
    m = re.fullmatch(r"(\d{1,2})[\s\-]+([a-zа-яё]+)\.?[\s\-,]+(\d{4})(?:\s*г\.?)?", s)
    if m and m.group(2)[:3] in _MONTHS:
        return date(int(m.group(3)), _MONTHS[m.group(2)[:3]], int(m.group(1)))
    m = re.fullmatch(r"([a-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", s)
    if m and m.group(1)[:3] in _MONTHS:
        return date(int(m.group(3)), _MONTHS[m.group(1)[:3]], int(m.group(2)))
    return None


def ddmm(d) -> str:
    d = parse_date(d)
    return d.strftime("%d.%m.%Y") if d else "?"


# ---------- текст, имена ----------

_TR = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh",
    "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h",
})


def translit(s: str) -> str:
    """Кириллица (рус./узб.) → латиница по узбекской норме: «Тошкент» → «toshkent»."""
    s = unicodedata.normalize("NFKC", s).lower().translate(_TR)
    return s.replace("o'", "o").replace("g'", "g").replace("oʻ", "o").replace("gʻ", "g")


_LEGAL = {
    "llc", "ooo", "mchj", "xk", "ltd", "limited", "co", "company", "corp", "corporation", "inc",
    "jsc", "ao", "oao", "zao", "pao", "aj", "qk", "plc", "gmbh", "ag", "sa", "as", "fze", "fzco",
    "fz", "e", "liability", "the", "ip", "chp", "llp", "sanayi", "ve", "ticaret",
}
_ABBR = {"intl": "international", "mfg": "manufacturing", "tech": "technology", "&": "and"}


def norm_company(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"['`’ʻ]", "", translit(s)).replace("&", " and ")
    s = re.sub(r"[«»\"“”„.,()/\\\-]", " ", s)
    tokens = [_ABBR.get(t, t) for t in s.split()]
    return " ".join(t for t in tokens if t not in _LEGAL and len(t) > 1)


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / len(ta | tb)
    return max(seq, jac)


def company_similarity(a, b) -> float:
    return similarity(norm_company(a), norm_company(b))


# ---------- справочники ----------

_COUNTRIES = {
    "CN": ["cn", "china", "китай", "кнр", "中国", "prc", "peoples republic of china",
           "people s republic of china", "китайская народная республика", "xitoy"],
    "UZ": ["uz", "uzbekistan", "узбекистан", "ozbekiston", "republic of uzbekistan", "республика узбекистан"],
    "TR": ["tr", "turkey", "turkiye", "türkiye", "турция"],
    "RU": ["ru", "russia", "russian federation", "россия", "российская федерация", "rossiya"],
    "KZ": ["kz", "kazakhstan", "казахстан", "qozogiston"],
    "DE": ["de", "germany", "германия"],
    "KR": ["kr", "korea", "republic of korea", "south korea", "корея", "республика корея"],
    "IN": ["in", "india", "индия"],
    "AE": ["ae", "uae", "united arab emirates", "оаэ"],
}
_COUNTRY_IDX = {re.sub(r"[^\w ]", " ", n).strip(): code for code, names in _COUNTRIES.items() for n in names}


def norm_country(s) -> str | None:
    if not s:
        return None
    key = re.sub(r"\s+", " ", re.sub(r"[^\w ]", " ", str(s).lower())).strip()
    return _COUNTRY_IDX.get(key) or _COUNTRY_IDX.get(key.replace("ё", "е"))


_CURRENCIES = {
    "USD": ["usd", "us$", "$", "us dollar", "us dollars", "доллар сша", "долл сша", "доллары сша", "840"],
    "EUR": ["eur", "€", "euro", "евро", "978"],
    "CNY": ["cny", "rmb", "yuan", "юань", "китайский юань", "156"],
    "RUB": ["rub", "руб", "рубль", "российский рубль", "643"],
    "UZS": ["uzs", "сум", "som", "so'm", "узбекский сум", "860"],
}
_CUR_IDX = {n: code for code, names in _CURRENCIES.items() for n in names}


def norm_currency(s) -> str | None:
    if not s:
        return None
    key = re.sub(r"[.\s]+", " ", str(s).lower()).strip()
    return _CUR_IDX.get(key) or (key.upper() if re.fullmatch(r"[a-z]{3}", key) else None)


def hs_digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


_DOCNO_PREFIX = re.compile(r"^(smgs|cmr|b l|bl|no|nr|n|№)\s*", re.I)


def norm_docno(s) -> str:
    """«СМГС № 024081577» и «SMGS 24081577» → «24081577»."""
    s = translit(str(s or "")).replace("№", " ")
    s = re.sub(r"[^\w]+", " ", s).strip()
    while True:
        t = _DOCNO_PREFIX.sub("", s)
        if t == s:
            break
        s = t
    s = re.sub(r"\s+", "", s).upper()
    return s.lstrip("0") if s.isdigit() else s


COUNTABLE_UNITS = {"pcs", "pc", "units", "unit", "sets", "set", "шт", "штук", "компл", "u", "nos", "pieces"}


def norm_unit(s) -> str:
    s = translit(str(s or "")).strip(". ").lower()
    return {"sht": "pcs", "pieces": "pcs", "piece": "pcs", "kgs": "kg", "kilograms": "kg", "kg": "kg",
            "mt": "t", "tons": "t", "tonnes": "t", "tn": "t"}.get(s, s)


def is_countable(unit) -> bool:
    u = norm_unit(unit)
    return u in COUNTABLE_UNITS or u == "pcs"


# ---------- сумма прописью ----------

_EN = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_RU = {
    "ноль": 0, "один": 1, "одна": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
    "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
    "восемнадцать": 18, "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500, "шестьсот": 600,
    "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
}
_HUNDRED = {"hundred"}
_THOUSAND = {"thousand", "тысяча", "тысячи", "тысяч"}
_MILLION = {"million", "millions", "миллион", "миллиона", "миллионов"}
_CENT = re.compile(r"^(cent|cents|цент|центов|цента|коп|копеек|копейки|tiyin|тийин)")
_SEP = {"and", "и"}


def _is_numword(t: str) -> bool:
    return t in _EN or t in _RU or t in _HUNDRED or t in _THOUSAND or t in _MILLION


def _words_int(tokens: list[str]) -> int | None:
    total, cur, seen = 0, 0, False
    for t in tokens:
        if t in _EN or t in _RU:
            cur += _EN.get(t, _RU.get(t, 0))
            seen = True
        elif t in _HUNDRED:
            cur = max(cur, 1) * 100
            seen = True
        elif t in _THOUSAND:
            total += max(cur, 1) * 1000
            cur, seen = 0, True
        elif t in _MILLION:
            total += max(cur, 1) * 1_000_000
            cur, seen = 0, True
    return total + cur if seen else None


def words_to_number(s: str | None) -> float | None:
    """«SAY US DOLLARS FORTY FIVE THOUSAND FIVE HUNDRED AND CENTS FIFTY ONLY» → 45500.5;
    «Сорок пять тысяч пятьсот долларов США 00 центов» → 45500.0."""
    if not s:
        return None
    low = s.lower().replace("-", " ")
    m = re.search(r"(\d{1,2})\s*/\s*100", low)
    frac = int(m.group(1)) / 100 if m else None
    tokens = re.findall(r"[a-zа-яё]+|\d+", low)
    c = next((i for i, t in enumerate(tokens) if _CENT.match(t)), None)
    int_tokens = tokens
    if c is not None:
        after = [t for t in tokens[c + 1:] if _is_numword(t) or t.isdigit()]
        if after:
            frac = (_words_int(after) if not after[0].isdigit() else int(after[0])) / 100
            int_tokens = tokens[:c]
        else:
            j = c - 1
            if j >= 0 and tokens[j].isdigit():
                frac, int_tokens = int(tokens[j]) / 100, tokens[:j]
            else:
                while j >= 0 and _is_numword(tokens[j]):
                    j -= 1
                run = tokens[j + 1:c]
                if run and j >= 0 and tokens[j] not in _THOUSAND | _MILLION | _HUNDRED:
                    frac, int_tokens = (_words_int(run) or 0) / 100, tokens[:j + 1]
    whole = _words_int([t for t in int_tokens if t not in _SEP])
    if whole is None:
        return None
    return whole + (frac or 0)


# ---------- описание товара ----------

# Русские основы → английские слова (для сравнения инвойса с :45A:). Расширяется под товары пакета.
_GLOSSARY = [
    ("насос", "pump"), ("гидравлич", "hydraulic"), ("запасн", "spare"), ("запчаст", "spare part"),
    ("част", "part"), ("ноутбук", "laptop computer"), ("дюйм", "inch"), ("корпус", "housing"), ("шестер", "gear"), ("портативн", "laptop"), ("компьютер", "computer"),
    ("труб", "pipe"), ("стальн", "steel"), ("бесшовн", "seamless"), ("клапан", "valve"),
    ("модел", "model"), ("б/у", "used"), ("бывш", "used"), ("лом", "scrap"), ("аксессуар", "accessory"),
    ("комплектующ", "component"), ("гост", "gost"),
]
_STOP = {"model", "pcs", "pc", "units", "unit", "of", "for", "the", "and", "with", "qty", "quantity",
         "kg", "mm", "inch", "set", "sets", "в", "для", "и", "шт", "мм", "к", "по", "x", "type", "new",
         "about", "approximately", "circa", "ca", "mt", "ton", "tons", "kgs", "only"}
# Слова, которые меняют сам товар: «насосы» → «запчасти к насосам», «новые» → «б/у».
NATURE_WORDS = {"spare", "part", "accessory", "used", "scrap", "component", "refurbished", "sample", "service"}


def _stem_en(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def goods_tokens(s: str | None) -> tuple[set[str], set[str]]:
    """→ (слова-понятия на английском, коды моделей вроде hp200 / 219x8)."""
    if not s:
        return set(), set()
    low = unicodedata.normalize("NFKC", s).lower()
    models = set()
    for raw in re.findall(r"[\w\-/]+", low):
        t = translit(raw).replace("-", "").replace("/", "")
        if re.search(r"\d", t) and re.search(r"[a-z]", t):
            models.add(t)
    words = set()
    for raw in re.findall(r"[a-zа-яё/]+", low):
        if re.fullmatch(r"[a-z]+", raw):
            words.add(_stem_en(raw))
            continue
        for stem, en in _GLOSSARY:
            if raw.startswith(stem) or raw == stem:
                words.update(en.split())
                break
    return {w for w in words if w not in _STOP and len(w) > 1}, models
