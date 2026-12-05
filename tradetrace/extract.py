"""Извлечение полей из документов.

MT700 — структурированный формат SWIFT: разбирается кодом, ИИ не нужен.
Текстовые PDF (инвойс, упаковочный лист и т.д.) — pdfplumber + подписи полей;
сканы — OCR / визуальная модель (см. llm.py), каждое значение с conf и src.
"""
from __future__ import annotations

import re

from .normalize import parse_date, parse_number

_DOCS_46A = [
    (r"COMMERCIAL\s+INVOICE|ИНВОЙС|СЧЕТ-ФАКТУР", "invoice"),
    (r"PACKING\s+LIST|УПАКОВОЧН", "packing"),
    (r"RAIL|SMGS|СМГС|RAILWAY|CIM", "rail_waybill"),
    (r"CMR|ROAD", "road_cmr"),
    (r"BILL\s+OF\s+LADING|B/L", "bill_of_lading"),
    (r"CERTIFICATE\s+OF\s+ORIGIN|СЕРТИФИКАТ\s+ПРОИСХОЖДЕНИЯ|FORM\s+A|CT-1", "origin_cert"),
    (r"INSURANCE", "insurance"),
]


def parse_mt700(text: str) -> dict:
    """Текст MT700 → документ {"type": "lc", "fields": {...}} с src = номер строки."""
    tags: dict[str, tuple[str, int]] = {}
    cur, line_no = None, 0
    for i, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^:(\d{2}[A-Z]?):(.*)$", line.strip())
        if m:
            cur, line_no = m.group(1), i
            tags[cur] = (m.group(2).strip(), line_no)
        elif cur and line.strip() and line.strip() != "-}":
            v, n = tags[cur]
            tags[cur] = (v + "\n" + line.strip(), n)

    f: dict = {}

    def put(name, value, tag):
        if value is not None and value != "":
            f[name] = {"v": value, "conf": 1.0, "src": {"tag": f":{tag}:", "line": tags[tag][1]}}

    def t(tag):
        return tags.get(tag, ("", 0))[0]

    if "20" in tags:
        put("no", t("20"), "20")
    if "31C" in tags:
        put("issued", str(parse_date(t("31C"))), "31C")
    if "31D" in tags:
        m = re.match(r"(\d{6})\s*(.*)", t("31D"))
        if m:
            put("expiry", str(parse_date(m.group(1))), "31D")
            put("expiry_place", m.group(2).strip(), "31D")
    if "32B" in tags:
        m = re.match(r"([A-Z]{3})\s*([\d.,]+)", t("32B"))
        if m:
            put("currency", m.group(1), "32B")
            put("amount", parse_number(m.group(2)), "32B")
    if "39A" in tags:
        a, _, b = t("39A").partition("/")
        put("tolerance", [parse_number(a) or 0, parse_number(b) or 0], "39A")
    for tag, name in (("50", "applicant"), ("59", "beneficiary")):
        if tag in tags:
            lines = [x for x in t(tag).splitlines() if not x.startswith("/")]
            if lines:
                put(name, lines[0], tag)
                put(f"{name}_address", ", ".join(lines[1:]), tag)
    for tag, name in (("44A", "from"), ("44E", "from"), ("44B", "to"), ("44F", "to")):
        if tag in tags and name not in f:
            put(name, t(tag), tag)
    if "44C" in tags:
        put("latest_ship", str(parse_date(t("44C"))), "44C")
    if "43P" in tags:
        put("partial", t("43P").upper(), "43P")
    if "43T" in tags:
        put("transship", t("43T").upper(), "43T")
    if "45A" in tags:
        g = " ".join(t("45A").split())
        put("goods", g, "45A")
        qty_re = r"(ABOUT|APPROXIMATELY|CIRCA)?\s*(\d[\d\s]*(?:[.,]\d+)?)\s*(PCS|PIECES|UNITS|SETS|KGS?|MT|TONS?)\b"
        found = list(re.finditer(qty_re, g, re.I))  # последнее «число + единица» — количество, а не модель
        m = found[-1] if found else None
        if m:
            put("qty", parse_number(m.group(2)), "45A")
            put("qty_unit", m.group(3).lower().rstrip("s") if m.group(3).lower() != "pcs" else "pcs", "45A")
            put("qty_about", bool(m.group(1)), "45A")
    if "46A" in tags:
        req = []
        for pat, kind in _DOCS_46A:
            if re.search(pat, t("46A"), re.I) and kind not in req:
                req.append(kind)
        put("docs_required", req, "46A")
    if "48" in tags:
        m = re.match(r"(\d+)", t("48"))
        if m:
            put("presentation_days", int(m.group(1)), "48")
    return {"id": "lc", "type": "lc", "fields": f}


def render_mt700(lc: dict) -> str:
    """Поля аккредитива → текст MT700 (для демо и для проверки парсера туда-обратно)."""
    f = {k: (v["v"] if isinstance(v, dict) and "v" in v else v) for k, v in lc.items()}
    d = lambda s: parse_date(s).strftime("%y%m%d")  # noqa: E731
    amount = f"{parse_number(f['amount']):.2f}".replace(".", ",")
    docs = {"invoice": "SIGNED COMMERCIAL INVOICE IN 3 ORIGINALS",
            "packing": "PACKING LIST IN 3 ORIGINALS",
            "rail_waybill": "RAILWAY BILL (SMGS) CONSIGNED TO APPLICANT",
            "origin_cert": "CERTIFICATE OF ORIGIN ISSUED BY CCPIT",
            "bill_of_lading": "FULL SET OF CLEAN ON BOARD BILLS OF LADING"}
    tol = f.get("tolerance") or [0, 0]
    rows = [
        ":27:1/1", ":40A:IRREVOCABLE", f":20:{f['no']}", f":31C:{d(f['issued'])}",
        f":40E:UCP LATEST VERSION", f":31D:{d(f['expiry'])}TASHKENT",
        f":50:{f['applicant']}\nTASHKENT, UZBEKISTAN", f":59:/CN00112233\n{f['beneficiary']}\nCHINA",
        f":32B:{f['currency']}{amount}",
    ]
    if tol[0] or tol[1]:
        rows.append(f":39A:{int(tol[0]):02d}/{int(tol[1]):02d}")
    rows += [":41D:ANY BANK BY NEGOTIATION", f":43P:{f['partial']}", f":43T:{f['transship']}",
             f":44A:{f['from']}", f":44B:{f['to']}", f":44C:{d(f['latest_ship'])}",
             f":45A:{f['goods']}", ":46A:" + "\n".join(f"+{docs.get(x, x.upper())}" for x in f["docs_required"])]
    if f.get("presentation_days"):
        rows.append(f":48:{f['presentation_days']}/DAYS AFTER THE DATE OF SHIPMENT")
    rows.append(":49:WITHOUT")
    return "\n".join(rows)
