"""PDF с текстовым слоем → документ пакета {"type", "fields"} с координатами каждого поля.

Без ИИ: текст берётся из PDF как есть. Поле находится по подписи (всё до двоеточия), а не по
координатам, поэтому сдвиг вёрстки не ломает извлечение. Каждое значение получает:
  v    — приведённое значение (число или строка),
  raw  — как напечатано,
  conf — 0.99, если значение разобралось; 0.5, если число не читается (тогда правило даст только «проверить»),
  src  — {"file", "page", "bbox": [x0, top, x1, bottom], "page_size": [w, h]} — для подсветки на странице.
Сканы (без текстового слоя) сюда не подходят: для них OCR, см. README.
"""
from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path

import pdfplumber

from .normalize import parse_number
from .pdfgen import EMPTY, LAYOUT

TITLES = [  # порядок важен: «ГТД» раньше общего «декларация», СМГС раньше инвойса
    (r"CUSTOMS\s+DECLARATION|ГТД|BOJXONA", "customs"),
    (r"SMGS|СМГС|CONSIGNMENT\s+NOTE|НАКЛАДНАЯ", "rail_waybill"),
    (r"CERTIFICATE\s+OF\s+ORIGIN|СЕРТИФИКАТ\s+ПРОИСХОЖДЕНИЯ", "origin_cert"),
    (r"PACKING\s+LIST|УПАКОВОЧН", "packing"),
    (r"COMMERCIAL\s+INVOICE|ИНВОЙС|СЧЁТ|СЧЕТ", "invoice"),
    (r"^CONTRACT|КОНТРАКТ", "contract"),
]
NUMERIC = {"qty", "net_kg", "gross_kg", "places", "total", "unit_price", "amount", "invoice_value_42",
           "customs_value_45", "tolerance_pct", "price"}
EXTRA_LABELS = {"invoice": [("total", "total"), ("total_words", "amount in words")]}


def _key(label: str) -> str:
    """«Invoice No. / № инвойса:» → «invoice no.»"""
    return label.rstrip(":").split(" / ")[0].strip().lower()


def _labels(doc_type: str) -> dict[str, str]:
    m = {_key(lbl): name for name, lbl in LAYOUT[doc_type][1]}
    m.update({k: n for n, k in EXTRA_LABELS.get(doc_type, [])})
    return m


def _lines(words: list[dict], tol: float = 3.0) -> list[list[dict]]:
    """Группируем по центру строки: длинное значение, напечатанное мельче, остаётся в строке своей подписи."""
    mid = lambda w: (w["top"] + w["bottom"]) / 2  # noqa: E731
    out: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(mid(w)), w["x0"])):
        if out and abs(mid(out[-1][0]) - mid(w)) <= tol:
            out[-1].append(w)
        else:
            out.append([w])
    return [sorted(ln, key=lambda w: w["x0"]) for ln in out]


def _bbox(ws: list[dict]) -> list[float]:
    return [round(min(w["x0"] for w in ws), 1), round(min(w["top"] for w in ws), 1),
            round(max(w["x1"] for w in ws), 1), round(max(w["bottom"] for w in ws), 1)]


def _value(name: str, ws: list[dict], file: str, page) -> dict | None:
    raw = " ".join(w["text"] for w in ws).strip()
    if not raw or raw == EMPTY:
        return None
    v, conf = raw, 0.99
    if name in NUMERIC:
        n = parse_number(raw)
        v, conf = (n, 0.99) if n is not None else (raw, 0.5)
    return {"v": v, "raw": raw, "conf": conf,
            "src": {"file": file, "page": 1, "bbox": _bbox(ws), "page_size": [page.width, page.height]}}


def detect_type(title: str) -> str | None:
    for pat, t in TITLES:
        if re.search(pat, title, re.I):
            return t
    return None


def extract_pdf(data: bytes, file: str = "document.pdf", doc_id: str | None = None) -> dict:
    try:
        pdf = pdfplumber.open(BytesIO(data))
    except Exception as e:
        raise ValueError(f"{file}: файл повреждён или это не PDF ({type(e).__name__})") from e
    with pdf:
        page = pdf.pages[0]
        words = page.extract_words(keep_blank_chars=False, x_tolerance=1.5)
        lines = _lines(words)
        if not lines:
            raise ValueError(f"{file}: в PDF нет текстового слоя — это скан, нужен OCR")
        title = " ".join(w["text"] for w in lines[0])
        t = detect_type(title)
        if not t:
            raise ValueError(f"{file}: не удалось определить тип документа по заголовку «{title}»")
        labels = _labels(t)
        fields: dict = {}
        header, rows, in_table = None, [], False
        for ln in lines[1:]:
            texts = [w["text"] for w in ln]
            if t == "invoice" and "HS" in texts and "Qty" in texts:
                header, in_table = ln, True
                continue
            i = next((k for k, w in enumerate(ln) if w["text"].endswith(":")), None)
            if i is not None:
                in_table = False
                name = labels.get(_key(" ".join(texts[:i + 1])))
                if name and name not in fields:
                    val = _value(name, ln[i + 1:], file, page)
                    if val:
                        fields[name] = val
            elif in_table:
                rows.append(ln)
        if header:
            fields["lines"] = _table(header, rows, file, page)
    return {"id": doc_id or Path(file).stem, "type": t, "fields": fields}


def _table(header: list[dict], rows: list[list[dict]], file: str, page) -> dict:
    starts = {w["text"]: w["x0"] for w in header}
    cols = [("goods", starts.get("Description", 0)), ("hs", starts["HS"]), ("qty", starts["Qty"]),
            ("unit", starts["Unit"]), ("price", starts["Price"]), ("amount", starts["Amount"])]
    out, conf, boxes = [], 0.99, []
    for ln in rows:
        cells: dict[str, list] = {}
        for w in ln:
            col = [c for c, x in cols if x <= w["x0"] + 1]
            cells.setdefault(col[-1] if col else "goods", []).append(w)
        item = {}
        for c, ws in cells.items():
            raw = " ".join(w["text"] for w in ws)
            if c in NUMERIC:
                n = parse_number(raw)
                if n is None:
                    conf = 0.5
                item[c] = n if n is not None else raw
            else:
                item[c] = raw
        out.append(item)
        boxes.extend(ln)
    src = {"file": file, "page": 1, "bbox": _bbox(boxes) if boxes else None, "page_size": [page.width, page.height]}
    return {"v": out, "conf": conf, "src": src}


def package_from_files(files: dict[str, bytes], mt700: str | None = None, **extra) -> dict:
    """Файлы пакета → пакет для проверки. extra: package_id, presented, check_date, ledger, mode."""
    from .extract import parse_mt700
    docs = [extract_pdf(data, name) for name, data in files.items()]
    if mt700:
        docs.insert(0, parse_mt700(mt700))
    return {"package_id": extra.get("package_id", "UPLOAD"), "mode": extra.get("mode", "lc"),
            "presented": extra.get("presented"), "check_date": extra.get("check_date"),
            "ledger": extra.get("ledger", []), "docs": docs}
