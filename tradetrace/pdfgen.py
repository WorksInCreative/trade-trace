"""Пакет (JSON) → PDF-документы с текстовым слоем. Для демо и для проверки извлечения туда-обратно.

Вёрстка одна на тип документа: «подпись / перевод:» слева, значение справа, у инвойса — таблица строк.
Значения печатаются как есть (строка «45 500,00» остаётся строкой), числа — в английском формате.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
pdfmetrics.registerFont(TTFont("DV", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DVB", str(FONT_DIR / "DejaVuSans-Bold.ttf")))

W, H = A4
LABEL_X, VALUE_X = 40, 230
EMPTY = "—"

# Подписи полей. Английская часть до « / » — ключ, по которому извлечение находит поле.
LAYOUT = {
    "invoice": ("COMMERCIAL INVOICE / ИНВОЙС", [
        ("no", "Invoice No. / № инвойса"), ("date", "Invoice date / Дата"),
        ("contract_no", "Contract No. / № контракта"), ("idn", "IDN (E-kontrakt) / ИДН"),
        ("seller", "Seller / Продавец"), ("seller_country", "Seller country / Страна продавца"),
        ("buyer", "Buyer / Покупатель"), ("origin", "Country of origin / Страна происхождения"),
        ("currency", "Currency / Валюта")]),
    "packing": ("PACKING LIST / УПАКОВОЧНЫЙ ЛИСТ", [
        ("date", "Date / Дата"), ("qty", "Quantity / Количество"), ("unit", "Unit / Ед. изм."),
        ("net_kg", "Net weight, kg / Нетто, кг"), ("gross_kg", "Gross weight, kg / Брутто, кг"),
        ("places", "Packages / Мест")]),
    "rail_waybill": ("RAILWAY CONSIGNMENT NOTE SMGS / НАКЛАДНАЯ СМГС", [
        ("no", "Waybill No. / № накладной"), ("copy", "Sheet / Лист"),
        ("issue_date", "Date of issue / Дата составления"), ("stamp_date", "Station stamp / Штемпель станции"),
        ("from", "Station of departure / Станция отправления"), ("to", "Station of destination / Станция назначения"),
        ("transship", "Transshipment / Перегрузка"), ("carrier", "Carrier / Перевозчик"),
        ("gross_kg", "Gross weight, kg / Масса брутто, кг"), ("places", "Packages / Мест")]),
    "origin_cert": ("CERTIFICATE OF ORIGIN / СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ", [
        ("no", "Certificate No. / № сертификата"), ("date", "Date / Дата"), ("exporter", "Exporter / Экспортёр"),
        ("country", "Country of origin / Страна происхождения"), ("qty", "Quantity / Количество")]),
    "customs": ("CUSTOMS DECLARATION / ГТД", [
        ("no", "Declaration No. / № ГТД"), ("date", "Date / Дата"), ("idn", "IDN / ИДН"),
        ("hs10", "Box 33 HS code / Гр. 33 код ТН ВЭД"), ("currency", "Box 22 currency / Гр. 22 валюта"),
        ("invoice_value_42", "Box 42 invoice value / Гр. 42 фактурная стоимость"),
        ("customs_value_45", "Box 45 customs value / Гр. 45 таможенная стоимость")]),
    "contract": ("CONTRACT / КОНТРАКТ", [
        ("no", "Contract No. / № контракта"), ("date", "Date / Дата"), ("idn", "IDN (E-kontrakt) / ИДН"),
        ("seller", "Seller / Продавец"), ("buyer", "Buyer / Покупатель"), ("goods", "Goods / Товар"),
        ("qty", "Quantity / Количество"), ("unit_price", "Unit price / Цена за единицу"),
        ("currency", "Currency / Валюта"), ("amount", "Contract amount / Сумма контракта"),
        ("tolerance_pct", "Tolerance, % / Допуск, %")]),
}
COLUMNS = [("goods", "Description / Описание", 40), ("hs", "HS code", 300), ("qty", "Qty", 362),
           ("unit", "Unit", 412), ("price", "Price", 448), ("amount", "Amount", 505)]
MONEY = {"total", "unit_price", "amount", "invoice_value_42", "customs_value_45", "price"}


def draw_fit(c, x: float, y: float, text: str, font: str, size: float, max_x: float):
    """Длинное значение уменьшаем, а не переносим: иначе слово заедет в соседнюю колонку."""
    while size > 5 and pdfmetrics.stringWidth(text, font, size) > max_x - x - 4:
        size -= 0.5
    c.setFont(font, size)
    c.drawString(x, y, text)


def fmt(name: str, v) -> str:
    if v is None or v == "":
        return EMPTY
    if isinstance(v, dict) and "v" in v:
        v = v["v"]
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        if name in MONEY:
            return f"{v:,.2f}"
        return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"
    return str(v)


def render(doc: dict) -> bytes:
    """Один документ пакета → PDF (bytes)."""
    title, rows = LAYOUT[doc["type"]]
    f = doc["fields"]
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(title)
    c.setFont("DVB", 14)
    c.drawString(LABEL_X, H - 60, title)
    y = H - 100
    for name, label in rows:
        draw_fit(c, LABEL_X, y, label + ":", "DV", 9, VALUE_X)
        draw_fit(c, VALUE_X, y, fmt(name, f.get(name)), "DVB" if name == "no" else "DV", 10, W - 30)
        y -= 20
    if doc["type"] == "invoice":
        y -= 10
        c.setFont("DVB", 8.5)
        for _, head, x in COLUMNS:
            c.drawString(x, y, head)
        c.line(LABEL_X, y - 4, W - 40, y - 4)
        y -= 18
        for ln in f.get("lines") or []:
            for i, (name, _, x) in enumerate(COLUMNS):
                nxt = COLUMNS[i + 1][2] if i + 1 < len(COLUMNS) else W - 30
                draw_fit(c, x, y, fmt(name, ln.get(name)), "DV", 8.5, nxt)
            y -= 16
        c.line(LABEL_X, y + 8, W - 40, y + 8)
        y -= 12
        c.setFont("DV", 9)
        c.drawString(LABEL_X, y, "Total / Итого:")
        draw_fit(c, VALUE_X, y, fmt("total", f.get("total")), "DVB", 10, W - 30)
        y -= 20
        c.setFont("DV", 9)
        c.drawString(LABEL_X, y, "Amount in words / Сумма прописью:")
        draw_fit(c, VALUE_X, y, fmt("total_words", f.get("total_words")), "DV", 9, W - 30)
    c.setFont("DV", 7)
    c.drawString(LABEL_X, 30, "SYNTHETIC DOCUMENT FOR DEMO · ВЫМЫШЛЕННЫЙ ДОКУМЕНТ ДЛЯ ДЕМО")
    c.showPage()
    c.save()
    return buf.getvalue()


def render_package(pkg: dict) -> dict[str, bytes]:
    """→ {"invoice.pdf": bytes, ...} для всех документов, кроме аккредитива (он приходит как MT700)."""
    out = {}
    for d in pkg["docs"]:
        if d["type"] in LAYOUT:
            out[f"{d['id']}.pdf"] = render(d)
    return out
