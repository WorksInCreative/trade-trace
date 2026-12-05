"""Фиксированные сценарии для демо — те же, что в макете (пакет UZ-2026-0412, насосы HP-200)."""
from __future__ import annotations

import random
from datetime import date

from .generator import CATALOG, DESTS, MUT, ORIGINS, SANCTIONED_VARIANT, build, doc, make_params
from .reference import Reference

ARCHIVED_WAYBILL = "23990412"


def base_params() -> dict:
    p = make_params(random.Random(1), "UZ-2026-0412")
    p.update(
        goods=CATALOG[0], model="HP-200", qty=100, lc_qty=100, contract_qty=100, price=455, kgpu=23, per_place=5,
        seller="Xi'an Hydro Machinery Co., Ltd.", buyer="OOO «Toshkent Nasos Servis»",
        buyer_inv="OOO «Toshkent Nasos Servis»", origin=ORIGINS[0], dest=DESTS[0],
        wb_from=ORIGINS[0][1], wb_to=DESTS[0][1],
        contract_date=date(2026, 8, 12), prepay_date=date(2026, 8, 22), lc_issued=date(2026, 8, 20),
        latest_ship=date(2026, 9, 25), ship=date(2026, 9, 22), invoice_date=date(2026, 9, 23),
        cert_date=date(2026, 9, 22), customs_date=date(2026, 10, 2), presented=date(2026, 10, 6),
        expiry=date(2026, 10, 31), idn="20260812000118", contract_no="UZ-K-2026/118", lc_no="ILC-7741",
        inv_no="INV-0931", wb_no="24081577", cert_no="C26110012345", gtd_no="26001/021026/0001234",
        _archive_wb=ARCHIVED_WAYBILL, _archive_inv={},
    )
    return p


def _apply(pre=None, post=None, muts=()):
    def make():
        rng = random.Random(0)
        p = base_params()
        for m in muts:
            if MUT[m].pre:
                MUT[m].pre(p, rng)
        if pre:
            pre(p)
        pkg = build(p)
        for m in muts:
            if MUT[m].post:
                MUT[m].post(pkg, p, rng, None)
        if post:
            post(pkg, p)
        return pkg, p
    return make


def _late(p):
    p.update(ship=date(2026, 9, 28), presented=date(2026, 10, 24), invoice_date=date(2026, 9, 28),
             cert_date=date(2026, 9, 28), customs_date=date(2026, 10, 6))


def _swap(pkg, p):
    doc(pkg, "invoice")["lines"][0]["goods"] = "Spare parts for hydraulic pumps model HP-200"
    doc(pkg, "customs")["hs10"] = "8413910000"
    doc(pkg, "packing")["gross_kg"] = 1180


def _lowconf(pkg, p):
    inv = doc(pkg, "invoice")
    inv["total"] = {"v": 455000, "conf": 0.58, "raw": "455 000,00",
                    "src": {"file": "invoice_scan.pdf", "page": 1, "bbox": [412, 530, 520, 548]}}


def _advance(pkg, p):
    pkg["ledger"] = [e for e in pkg["ledger"] if e["kind"] != "customs"]
    pkg["check_date"] = "2027-03-10"


SCENARIOS = [
    ("clean", "Чистый пакет", "всё сходится", _apply()),
    ("tolerant", "Допустимые отличия", "кириллица, перевалка в Хоргосе, дубликат СМГС — правила молчат",
     _apply(muts=["b_buyer_cyr", "b_invoice_ru", "b_transship", "b_duplicate", "b_stations", "b_name_forms",
                  "b_numbers", "b_dates"])),
    ("late", "Опоздание отгрузки", "дата в накладной позже :44C:", _apply(pre=_late)),
    ("tbml", "Завышение цены", "документы идеальны, цена нет", _apply(pre=lambda p: p.update(price=1180))),
    ("swap", "Подмена товара", "запчасти вместо насосов", _apply(post=_swap)),
    ("dup", "Повторная накладная", "одна отгрузка, два платежа", _apply(muts=["t_dup_waybill_fmt"])),
    ("sanctions", "Санкционный контрагент", "другая форма записи имени (F.Z.E.)",
     _apply(pre=lambda p: p.update(seller=SANCTIONED_VARIANT))),
    ("advance", "Аванс без поставки", "валютный контроль: предоплата не закрыта ГТД", _apply(post=_advance)),
    ("lowconf", "Сомнительное распознавание", "OCR прочитал сумму ×10 с низкой уверенностью",
     _apply(post=_lowconf)),
]


def demo_reference() -> Reference:
    ref = Reference.load()
    ref.remember(ref.waybill_key(ARCHIVED_WAYBILL), "UZ-2026-0388")
    ref.ekontrakt["20260812000118"] = {"contract_no": "UZ-K-2026/118", "seller": "Xi'an Hydro Machinery Co., Ltd."}
    return ref
