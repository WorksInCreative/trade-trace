"""Синтетические пакеты документов с известными ошибками и допустимыми отличиями.

Ошибка (kind="error") — должно сработать правило из expect.
Допустимое отличие (kind="benign") — ни одно правило срабатывать не должно:
это форма записи, которую UCP 600 / ISBP разрешают. Именно на них видны ложные срабатывания.
maybe — правила, срабатывание которых при этой ошибке законно (не считается ложным).

Все компании, номера и цены вымышлены.
"""
from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from .reference import Reference

# ---------- каталог ----------

CATALOG = [
    dict(key="pumps", hs="841360", parts_hs="841391", models=["HP-200", "HP-320", "GP-45"], unit="pcs",
         en="Hydraulic gear pumps model {m}", ru="Насосы гидравлические шестерённые, модель {m}",
         swap="Spare parts for hydraulic pumps model {m}", price=(330, 560), kgpu=(18, 26), per_place=(4, 6),
         qty=(40, 200)),
    dict(key="laptops", hs="847130", parts_hs="847330", models=["BW-N14", "BW-P15"], unit="pcs",
         en="Laptop computers {m}, 14 inch", ru="Ноутбуки {m}, 14 дюймов",
         swap="Laptop computer accessories and spare parts for {m}", price=(420, 850), kgpu=(2.2, 3.0),
         per_place=(10, 20), qty=(100, 600)),
    dict(key="pipes", hs="730419", parts_hs="730690", models=["219x8", "159x6", "325x10"], unit="kg",
         en="Seamless steel pipes {m} mm", ru="Трубы стальные бесшовные {m} мм",
         swap="Used steel pipes {m} mm (scrap grade)", price=(0.95, 1.45), kgpu=(1, 1), per_place=(1500, 2500),
         qty=(15000, 60000)),
]

SELLERS = [
    "Xi'an Hydro Machinery Co., Ltd.", "Shenzhen Brightway Electronics Co., Ltd.",
    "Tianjin Huayang Steel Tube Co., Ltd.", "Chengdu Western Pump Industry Co., Ltd.",
]
BUYERS = [  # латиница (как в аккредитиве) и кириллица (как часто в инвойсе)
    ("OOO «Toshkent Nasos Servis»", "ООО «Тошкент Насос Сервис»"),
    ("MChJ «Samarqand Texno Savdo»", "МЧЖ «Самарқанд Техно Савдо»"),
    ("OOO «Andijon Quvur Invest»", "ООО «Андижон Қувур Инвест»"),
]
OTHER_SELLER = "Guangzhou Pearl River Trading Co., Ltd."
SANCTIONED_VARIANT = "NORTHWIND DUAL TRADING F.Z.E."
NEAR_MISS = "Northwind Hydraulics Co., Ltd."
ORIGINS = [("Xi'an", "Xi'an International Port", "Сиань"), ("Urumqi", "Urumqi North", "Урумчи"),
           ("Chengdu", "Chengdu Qingbaijiang", "Чэнду")]
DESTS = [("Tashkent", "Tashkent (Chukursay)", "Чукурсай"), ("Samarkand", "Samarkand", "Самарканд"),
         ("Andijan", "Andijan", "Андижан")]


def _variant_company(s: str) -> str:
    return s.replace("Co., Ltd.", "COMPANY LIMITED").upper()


# ---------- сумма прописью ----------

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_int(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + _en_int(n % 100))
    for div, word in ((1_000_000, "million"), (1000, "thousand")):
        if n >= div:
            return _en_int(n // div) + " " + word + ("" if n % div == 0 else " " + _en_int(n % div))
    return str(n)


def amount_words(x: float, cur: str = "USD") -> str:
    whole, cents = int(x), round((x - int(x)) * 100)
    name = {"USD": "US DOLLARS", "EUR": "EURO", "CNY": "YUAN"}.get(cur, cur)
    s = f"SAY {name} {_en_int(whole).upper()}"
    if cents:
        s += f" AND CENTS {_en_int(cents).upper()}"
    return s + " ONLY"


# ---------- параметры и сборка ----------


def _r(rng, lo, hi, nd=0):
    v = rng.uniform(lo, hi)
    return round(v, nd) if nd else int(round(v))


def make_params(rng: random.Random, pkg_id: str) -> dict:
    g = rng.choice(CATALOG)
    qty = _r(rng, *g["qty"]) if g["unit"] == "pcs" else _r(rng, *g["qty"]) // 100 * 100
    price = _r(rng, *g["price"], 2) if g["unit"] == "kg" else _r(rng, *g["price"])
    o, d, buyer = rng.choice(ORIGINS), rng.choice(DESTS), rng.choice(BUYERS)
    contract = date(2026, 1, 10) + timedelta(days=rng.randint(0, 200))
    lc_issued = contract + timedelta(days=rng.randint(5, 15))
    latest = lc_issued + timedelta(days=rng.randint(30, 50))
    ship = latest - timedelta(days=rng.randint(1, 10))
    presented = ship + timedelta(days=rng.randint(5, 18))
    return dict(
        pkg_id=pkg_id, goods=g, model=rng.choice(g["models"]), qty=qty, lc_qty=qty, contract_qty=qty, price=price,
        kgpu=_r(rng, *g["kgpu"], 2), per_place=_r(rng, *g["per_place"]),
        seller=rng.choice(SELLERS), seller_inv=None, buyer=buyer[0], buyer_inv=buyer[0],
        origin=o, dest=d, wb_from=o[1], wb_to=d[1],
        contract_date=contract, lc_issued=lc_issued, latest_ship=latest, ship=ship,
        invoice_date=ship + timedelta(days=rng.randint(0, 2)), cert_date=ship,
        customs_date=ship + timedelta(days=rng.randint(6, 12)), prepay_date=contract + timedelta(days=10),
        presented=presented, expiry=latest + timedelta(days=rng.randint(21, 40)),
        idn=f"{rng.randint(10**13, 10**14 - 1)}", contract_no=f"UZ-K-2026/{rng.randint(100, 999)}",
        lc_no=f"ILC-{rng.randint(1000, 9999)}", inv_no=f"INV-{rng.randint(1000, 9999)}",
        wb_no=str(rng.randint(10**7, 10**8 - 1)), cert_no=f"C26{rng.randint(10**8, 10**9 - 1)}",
        gtd_no=f"26001/{contract.strftime('%d%m%y')}/{rng.randint(1000000, 9999999)}",
        currency="USD", inv_lang="en", lc_about=False, lc_tol=0, contract_tol=0, presentation_days=None,
        register=True,
    )


def build(p: dict) -> dict:
    g = p["goods"]
    total = round(p["qty"] * p["price"], 2)
    lc_amount = math.ceil(p["lc_qty"] * p["price"] / 1000) * 1000
    contract_amount = round(p["contract_qty"] * p["price"], 2)
    net = round(p["qty"] * p["kgpu"], 1)
    if g["unit"] == "kg":
        places = math.ceil(p["qty"] / p["per_place"])
        gross = round(net + places * 6, 1)
    else:
        places = math.ceil(p["qty"] / p["per_place"])
        gross = round(net * 1.04 + places * 12, 1)
    desc_en = g["en"].format(m=p["model"])
    desc_inv = desc_en if p["inv_lang"] == "en" else g["ru"].format(m=p["model"])
    lc_goods = f"{desc_en}, {'ABOUT ' if p['lc_about'] else ''}{p['lc_qty']:g} {g['unit'].upper()}"
    seller_inv = p["seller_inv"] or p["seller"]
    iso = lambda d: d.isoformat()  # noqa: E731
    docs = [
        {"id": "contract", "type": "contract", "fields": {
            "no": p["contract_no"], "date": iso(p["contract_date"]), "idn": p["idn"], "seller": p["seller"],
            "buyer": p["buyer"], "currency": p["currency"], "unit_price": p["price"], "qty": p["contract_qty"],
            "amount": contract_amount, "tolerance_pct": p["contract_tol"], "goods": g["ru"].format(m=p["model"])}},
        {"id": "lc", "type": "lc", "fields": {
            "no": p["lc_no"], "issued": iso(p["lc_issued"]), "amount": lc_amount, "currency": p["currency"],
            "tolerance": [p["lc_tol"], p["lc_tol"]], "qty": p["lc_qty"], "qty_unit": g["unit"],
            "qty_about": p["lc_about"], "latest_ship": iso(p["latest_ship"]), "expiry": iso(p["expiry"]),
            "presentation_days": p["presentation_days"], "partial": "NOT ALLOWED", "transship": "NOT ALLOWED",
            "from": p["origin"][0], "to": p["dest"][0], "goods": lc_goods,
            "docs_required": ["invoice", "packing", "rail_waybill", "origin_cert"],
            "applicant": p["buyer"], "beneficiary": p["seller"], "applicant_country": "UZ",
            "beneficiary_country": "CN"}},
        {"id": "invoice", "type": "invoice", "fields": {
            "no": p["inv_no"], "date": iso(p["invoice_date"]), "contract_no": p["contract_no"], "idn": p["idn"],
            "seller": seller_inv, "seller_country": "China", "buyer": p["buyer_inv"], "currency": p["currency"],
            "total": total, "total_words": amount_words(total, p["currency"]), "origin": "China",
            "lines": [{"goods": desc_inv, "hs": g["hs"], "qty": p["qty"], "unit": g["unit"], "price": p["price"],
                       "amount": total}]}},
        {"id": "packing", "type": "packing", "fields": {
            "date": iso(p["invoice_date"]), "qty": p["qty"], "unit": g["unit"], "net_kg": net, "gross_kg": gross,
            "places": places}},
        {"id": "waybill", "type": "rail_waybill", "fields": {
            "no": p["wb_no"], "issue_date": iso(p["ship"]), "stamp_date": iso(p["ship"]), "from": p["wb_from"],
            "to": p["wb_to"], "transship": None, "copy": "original", "gross_kg": gross, "places": places,
            "carrier": "China Railway"}},
        {"id": "origin_cert", "type": "origin_cert", "fields": {
            "no": p["cert_no"], "date": iso(p["cert_date"]), "country": "China", "qty": p["qty"],
            "exporter": p["seller"]}},
        {"id": "customs", "type": "customs", "fields": {
            "no": p["gtd_no"], "date": iso(p["customs_date"]), "idn": p["idn"], "hs10": g["hs"] + "0000",
            "invoice_value_42": total, "customs_value_45": round(total * 1.06, 2), "currency": p["currency"]}},
    ]
    return {
        "package_id": p["pkg_id"], "mode": "lc", "presented": iso(p["presented"]),
        "check_date": iso(p.get("check_date") or p["presented"] + timedelta(days=1)), "docs": docs,
        "ledger": [
            {"date": iso(p["prepay_date"]), "kind": "payment", "idn": p["idn"], "currency": p["currency"],
             "amount": round(total * 0.3, 2)},
            {"date": iso(p["customs_date"]), "kind": "customs", "idn": p["idn"], "currency": p["currency"],
             "amount": total, "ref": "customs"},
        ],
    }


# ---------- помощники для мутаций ----------


def doc(pkg: dict, id_: str) -> dict:
    return next(d for d in pkg["docs"] if d["id"] == id_)["fields"]


def _retotal(pkg: dict, price: float):
    """Новая цена в инвойсе; ГТД и движение по ИДН следуют за ней, только если не были изменены другой мутацией."""
    inv, gtd = doc(pkg, "invoice"), doc(pkg, "customs")
    old = inv["total"]
    ln = inv["lines"][0]
    ln["price"] = price
    ln["amount"] = round(ln["qty"] * price, 2)
    inv["total"] = ln["amount"]
    inv["total_words"] = amount_words(inv["total"], inv["currency"])
    if gtd["invoice_value_42"] == old:
        gtd["invoice_value_42"] = inv["total"]
        gtd["customs_value_45"] = round(inv["total"] * 1.06, 2)
    for e in pkg["ledger"]:
        if e["kind"] == "customs" and e["amount"] == old:
            e["amount"] = inv["total"]


def _shift_dates(p: dict, ship: date, presented: date):
    p["ship"], p["presented"] = ship, presented
    p["invoice_date"] = p["cert_date"] = ship
    p["customs_date"] = ship + timedelta(days=8)


@dataclass
class Mut:
    id: str
    kind: str  # error | benign
    group: str
    title: str
    expect: set[str] = field(default_factory=set)
    maybe: set[str] = field(default_factory=set)
    pre: Callable | None = None   # (params, rng) — согласованное изменение до сборки
    post: Callable | None = None  # (pkg, params, rng, ref) — точечное изменение после сборки
    when: Callable = lambda p: True


def _over_amount(pkg, p, rng, ref):
    lc = doc(pkg, "lc")
    limit = lc["amount"] * (1 + lc["tolerance"][0] / 100)
    _retotal(pkg, round(limit * rng.uniform(1.05, 1.2) / p["qty"], 2))


def _expired(p, rng):
    p["presented"] = max(p["presented"], p["latest_ship"] + timedelta(days=3))
    p["expiry"] = p["presented"] - timedelta(days=rng.randint(1, (p["presented"] - p["latest_ship"]).days))


def _late_presentation(p, rng):
    p["presented"] = p["ship"] + timedelta(days=rng.randint(22, 30))
    p["expiry"] = max(p["expiry"], p["presented"] + timedelta(days=3))


def _partial(pkg, p, rng, ref):
    w = next(d for d in pkg["docs"] if d["id"] == "waybill")
    w2 = copy.deepcopy(w)
    f1, f2 = w["fields"], w2["fields"]
    w2["id"], f2["no"] = "waybill2", str(rng.randint(10**7, 10**8 - 1))
    k = max(1, f1["places"] // 2)
    share = round(f1["gross_kg"] * k / f1["places"], 1)
    f2["places"], f2["gross_kg"] = k, share
    f1["places"], f1["gross_kg"] = f1["places"] - k, round(f1["gross_kg"] - share, 1)
    pkg["docs"].append(w2)


def _advance_overdue(pkg, p, rng, ref):
    # ГТД по этому ИДН в ЕЭИСВО не поступила; документ в пакете оставляем, чтобы не ломать другие сценарии
    pkg["ledger"] = [e for e in pkg["ledger"] if e["kind"] != "customs"]
    pkg["check_date"] = (p["prepay_date"] + timedelta(days=ref.advance_days + rng.randint(10, 60))).isoformat()


def _set_seller_everywhere(name):
    def pre(p, rng):
        p["seller"] = name
    return pre


def _number_formats(pkg, p, rng, ref):
    inv, pl, lc = doc(pkg, "invoice"), doc(pkg, "packing"), doc(pkg, "lc")
    inv["total"] = f"{inv['total']:,.2f}".replace(",", " ").replace(".", ",")
    pl["gross_kg"] = f"{pl['gross_kg']:,.1f}".replace(",", " ").replace(".", ",")
    lc["amount"] = f"USD{lc['amount']:.2f}".replace(".", ",")


def _date_formats(pkg, p, rng, ref):
    inv, w, lc = doc(pkg, "invoice"), doc(pkg, "waybill"), doc(pkg, "lc")
    inv["date"] = date.fromisoformat(inv["date"]).strftime("%d.%m.%Y")
    w["issue_date"] = date.fromisoformat(w["issue_date"]).strftime("%d.%m.%Y")
    lc["latest_ship"] = date.fromisoformat(lc["latest_ship"]).strftime("%d %b %Y").upper()


def _about_qty(p, rng):
    p["lc_about"], p["lc_tol"], p["contract_tol"] = True, 10, 10
    p["qty"] = round(p["lc_qty"] * 1.05)


MUTATIONS: list[Mut] = [
    # ---- ошибки ----
    Mut("over_amount", "error", "price", "Инвойс больше аккредитива", {"R01", "R11"}, {"R13"}, post=_over_amount),
    Mut("currency", "error", "currency", "Инвойс в другой валюте", {"R02", "R11"}, {"R13"},
        post=lambda k, p, r, f: (doc(k, "invoice").update(currency="EUR"), doc(k, "customs").update(currency="EUR"))),
    Mut("goods_swap", "error", "goods", "Подмена товара", {"R03", "R12"},
        post=lambda k, p, r, f: (doc(k, "invoice")["lines"][0].update(goods=p["goods"]["swap"].format(m=p["model"])),
                                 doc(k, "customs").update(hs10=p["goods"]["parts_hs"] + "0000"))),
    Mut("weight", "error", "weight", "Вес в накладной не тот", {"R06"},
        post=lambda k, p, r, f: doc(k, "waybill").update(gross_kg=round(doc(k, "waybill")["gross_kg"]
                                                                       + r.uniform(150, 600), 1))),
    Mut("places", "error", "weight", "Число мест не то", {"R06"},
        post=lambda k, p, r, f: doc(k, "waybill").update(places=max(1, doc(k, "waybill")["places"] - r.randint(1, 3))),
        when=lambda p: math.ceil(p["qty"] / p["per_place"]) > 3),
    Mut("qty", "error", "qty", "Количество в упак. листе не то", {"R05"},
        post=lambda k, p, r, f: doc(k, "packing").update(qty=doc(k, "packing")["qty"] - r.randint(1, 5) *
                                                         (1 if p["goods"]["unit"] == "pcs" else 100))),
    Mut("over_qty", "error", "qty", "Отгружено больше, чем в аккредитиве (штучный товар)", {"R23"}, {"R01", "R11"},
        pre=lambda p, r: p.update(qty=p["lc_qty"] + r.randint(1, 5)), when=lambda p: p["goods"]["unit"] == "pcs"),
    Mut("late_ship", "error", "dates", "Отгрузка позже :44C:", {"R07"},
        pre=lambda p, r: _shift_dates(p, s := p["latest_ship"] + timedelta(days=r.randint(1, 6)),
                                      s + timedelta(days=r.randint(5, 15)))),
    Mut("late_presentation", "error", "dates", "Подача позже 21 дня", {"R09"}, pre=_late_presentation),
    Mut("expired", "error", "dates", "Подача после истечения", {"R09"}, pre=_expired),
    Mut("party", "error", "seller", "Продавец ≠ бенефициар", {"R04"},
        pre=lambda p, r: p.update(seller_inv=OTHER_SELLER)),
    Mut("route", "error", "route", "Другой пункт назначения", {"R08"},
        pre=lambda p, r: p.update(wb_to=next(d[1] for d in DESTS if d != p["dest"]))),
    Mut("origin", "error", "origin", "Страна в сертификате другая", {"R10"},
        post=lambda k, p, r, f: doc(k, "origin_cert").update(country="Turkey")),
    Mut("contract_ref", "error", "contract", "Инвойс ссылается на другой контракт", {"R11"},
        post=lambda k, p, r, f: doc(k, "invoice").update(contract_no=f"UZ-K-2025/{r.randint(100, 999)}")),
    Mut("idn_missing", "error", "idn", "Контракт не учтён в E-kontrakt", {"R26"},
        pre=lambda p, r: p.update(register=False)),
    Mut("idn_mismatch", "error", "idn", "Другой ИДН в ГТД", {"R26"},
        post=lambda k, p, r, f: doc(k, "customs").update(idn=str(int(p["idn"]) + r.randint(1, 999)))),
    Mut("customs_value", "error", "customs", "Фактурная стоимость в ГТД занижена", {"R12"},
        post=lambda k, p, r, f: doc(k, "customs").update(
            invoice_value_42=round(doc(k, "invoice")["total"] * r.uniform(0.5, 0.9), 2))),
    Mut("overprice", "error", "price", "Завышение цены (TBML)", {"R13"},
        pre=lambda p, r: p.update(price=round(p["price"] * r.uniform(3, 5), 2))),
    Mut("underprice", "error", "price", "Занижение цены (TBML)", {"R13"},
        pre=lambda p, r: p.update(price=round(p["price"] * r.uniform(0.15, 0.3), 2))),
    Mut("dup_waybill", "error", "dupwb", "Накладная из прошлого пакета", {"R14"},
        pre=lambda p, r: p.update(wb_no=p["_archive_wb"])),
    Mut("dup_invoice", "error", "seller", "Инвойс из прошлого пакета", {"R14"},
        pre=lambda p, r: p.update(inv_no=p["_archive_inv"][p["seller"]])),
    Mut("sanctioned", "error", "seller", "Продавец в санкционном списке", {"R15"},
        pre=_set_seller_everywhere(SANCTIONED_VARIANT)),
    Mut("missing_doc", "error", "origin", "Нет сертификата происхождения", {"R19"},
        post=lambda k, p, r, f: k.update(docs=[d for d in k["docs"] if d["id"] != "origin_cert"])),
    Mut("doc_after", "error", "origin", "Сертификат датирован после подачи", {"R17"},
        post=lambda k, p, r, f: doc(k, "origin_cert").update(
            date=(p["presented"] + timedelta(days=r.randint(1, 5))).isoformat())),
    Mut("partial", "error", "transport", "Две отгрузки при запрете", {"R18"}, post=_partial,
        when=lambda p: math.ceil(p["qty"] / p["per_place"]) >= 2),
    Mut("copy", "error", "copy", "Копия вместо оригинала накладной", {"R20"},
        post=lambda k, p, r, f: doc(k, "waybill").update(copy="copy")),
    Mut("words", "error", "words", "Сумма прописью не совпадает", {"X02"},
        post=lambda k, p, r, f: doc(k, "invoice").update(
            total_words=amount_words(round(doc(k, "invoice")["total"] + r.choice([1000, 10000, 90]), 2)))),
    Mut("arith", "error", "arith", "Ошибка в строке инвойса", {"X01"},
        post=lambda k, p, r, f: doc(k, "invoice")["lines"][0].update(
            amount=round(doc(k, "invoice")["lines"][0]["amount"] + r.choice([-100, 10, 1000]), 2))),
    Mut("gross_lt_net", "error", "weight", "Брутто меньше нетто", {"X03"}, {"R13"},
        post=lambda k, p, r, f: doc(k, "packing").update(net_kg=round(doc(k, "packing")["gross_kg"]
                                                                     + r.uniform(50, 200), 1))),
    # ---- тонкие ошибки: здесь правила имеют право промахнуться, и это нужно показать ----
    Mut("t_over_amount", "error", "price", "Инвойс больше аккредитива на 0,1–0,5%", {"R01", "R11"}, post=lambda k, p, r, f:
        _retotal(k, math.ceil(doc(k, "lc")["amount"] * (1 + doc(k, "lc")["tolerance"][0] / 100)
                              * r.uniform(1.001, 1.005) / p["qty"] * 100) / 100)),
    Mut("t_weight", "error", "weight", "Вес в накладной отличается на 2–5 кг", {"R06"},
        post=lambda k, p, r, f: doc(k, "waybill").update(gross_kg=round(doc(k, "waybill")["gross_kg"]
                                                                       + r.uniform(2, 5), 1))),
    Mut("t_goods_swap", "error", "goods", "Близкая подмена: корпуса насосов вместо насосов", {"R03"},
        post=lambda k, p, r, f: doc(k, "invoice")["lines"][0].update(
            goods=f"Hydraulic pump housings model {p['model']}"),
        when=lambda p: p["goods"]["key"] == "pumps"),
    Mut("t_overprice", "error", "price", "Умеренное завышение цены ×1,6–2,2 (TBML)", {"R13"},
        pre=lambda p, r: p.update(price=round(p["price"] * r.uniform(1.6, 2.2), 2))),
    Mut("t_sanctioned_cyr", "error", "seller", "Санкционное имя кириллицей", {"R15"},
        pre=_set_seller_everywhere("Нортвинд Дуал Трейдинг ФЗЕ")),
    Mut("t_dup_waybill_fmt", "error", "dupwb", "Та же накладная в другой записи («СМГС № 0…»)", {"R14"},
        pre=lambda p, r: p.update(wb_no=f"СМГС № 0{p['_archive_wb']}")),
    Mut("advance", "error", "ledger", "Аванс не закрыт поставкой", {"R25"}, post=_advance_overdue),
    # ---- допустимые отличия (правила должны промолчать) ----
    Mut("b_name_forms", "benign", "seller", "Co., Ltd. ↔ COMPANY LIMITED",
        pre=lambda p, r: p.update(seller_inv=_variant_company(p["seller"]))),
    Mut("b_buyer_cyr", "benign", "buyer", "Покупатель кириллицей",
        pre=lambda p, r: p.update(buyer_inv=next(b[1] for b in BUYERS if b[0] == p["buyer"]))),
    Mut("b_invoice_ru", "benign", "goods", "Инвойс на русском, аккредитив на английском",
        pre=lambda p, r: p.update(inv_lang="ru")),
    Mut("b_transship", "benign", "transship", "Перевалка в Хоргосе при запрете (ст. 24(e)(iii))",
        post=lambda k, p, r, f: doc(k, "waybill").update(transship="Khorgos")),
    Mut("b_duplicate", "benign", "copy", "«Дубликат накладной» СМГС (ст. 24(b)(ii))",
        post=lambda k, p, r, f: doc(k, "waybill").update(copy="duplicate")),
    Mut("b_inv_before_lc", "benign", "invdate", "Инвойс раньше выдачи аккредитива (ст. 14(i))",
        post=lambda k, p, r, f: doc(k, "invoice").update(
            date=(p["lc_issued"] - timedelta(days=r.randint(1, 4))).isoformat())),
    Mut("b_stations", "benign", "route", "Станции вместо городов (Чукурсай / Сиань)",
        pre=lambda p, r: p.update(wb_from=p["origin"][2], wb_to=p["dest"][2])),
    Mut("b_numbers", "benign", "fmt", "Форматы чисел «45 500,00» / «USD46000,00»", post=_number_formats),
    Mut("b_dates", "benign", "fmt2", "Форматы дат «22.09.2026» / «25 SEP 2026»", post=_date_formats),
    Mut("b_about", "benign", "qty", "ABOUT 100 PCS и отгружено 105 (ст. 30(a))", pre=_about_qty,
        when=lambda p: p["goods"]["unit"] == "pcs"),
    Mut("b_bulk", "benign", "qty", "Навалочный товар −3% по весу (ст. 30(b))",
        pre=lambda p, r: p.update(qty=round(p["lc_qty"] * 0.97 / 100) * 100),
        when=lambda p: p["goods"]["unit"] == "kg"),
    Mut("b_country", "benign", "origin", "«КНР» / «People's Republic of China»",
        post=lambda k, p, r, f: (doc(k, "origin_cert").update(country="КНР"),
                                 doc(k, "invoice").update(origin="People's Republic of China"))),
    Mut("b_rounding", "benign", "weight", "Вес округлён в накладной (+0,3 кг)",
        post=lambda k, p, r, f: doc(k, "waybill").update(gross_kg=round(doc(k, "waybill")["gross_kg"] + 0.3, 1))),
    Mut("b_48", "benign", "dates", "Поле :48: = 30 дней, подано на 25-й день",
        pre=lambda p, r: (p.update(presentation_days=30),
                          _shift_dates(p, p["ship"], p["ship"] + timedelta(days=25)),
                          p.update(expiry=max(p["expiry"], p["ship"] + timedelta(days=30))))),
    Mut("b_typo", "benign", "seller", "Опечатка в имени продавца (ISBP: не меняет смысл)",
        pre=lambda p, r: p.update(seller_inv=p["seller"].replace("Machinery", "Machinary").replace("Electronics",
                                  "Electronic").replace("Industry", "Industries").replace("Tube", "Tubes"))),
    Mut("b_near_miss", "benign", "seller", "Похожее, но не санкционное имя (Northwind Hydraulics)",
        pre=_set_seller_everywhere(NEAR_MISS)),
]
MUT = {m.id: m for m in MUTATIONS}


# ---------- генератор ----------


class Generator:
    def __init__(self, seed: int, ref: Reference):
        self.rng = random.Random(seed)
        self.ref = ref
        # архив прошлых пакетов: накладные и инвойсы каждого продавца
        self.archive_wb = [str(self.rng.randint(10**7, 10**8 - 1)) for _ in range(20)]
        self.archive_inv = {s: f"INV-{self.rng.randint(1000, 9999)}" for s in SELLERS}
        for i, no in enumerate(self.archive_wb):
            ref.remember(ref.waybill_key(no), f"UZ-2026-0{300 + i}")
        for i, (s, no) in enumerate(self.archive_inv.items()):
            ref.remember(ref.invoice_key(s, no), f"UZ-2026-0{350 + i}")

    def make(self, pkg_id: str, muts: list[str] = ()) -> tuple[dict, set[str], set[str]]:
        p = make_params(self.rng, pkg_id)
        p["_archive_wb"] = self.rng.choice(self.archive_wb)
        p["_archive_inv"] = self.archive_inv
        ms = [MUT[m] for m in muts]
        for m in ms:
            if m.pre:
                m.pre(p, self.rng)
        pkg = build(p)
        for m in ms:
            if m.post:
                m.post(pkg, p, self.rng, self.ref)
        if p["register"]:
            self.ref.ekontrakt[p["idn"]] = {"contract_no": p["contract_no"], "seller": p["seller"]}
        expect = set().union(*(m.expect for m in ms)) if ms else set()
        maybe = set().union(*(m.maybe for m in ms)) if ms else set()
        pkg["_truth"] = {"mutations": list(muts), "expect": sorted(expect), "maybe": sorted(maybe)}
        return pkg, expect, maybe

    def random(self, pkg_id: str) -> tuple[dict, set[str], set[str]]:
        """0–2 ошибки и 0–3 допустимых отличия из разных групп."""
        rng = self.rng
        n_err = rng.choices([0, 1, 2], [0.35, 0.45, 0.2])[0]
        n_ben = rng.randint(0, 3)
        chosen, groups = [], set()
        for kind, n in (("error", n_err), ("benign", n_ben)):
            pool = [m for m in MUTATIONS if m.kind == kind]
            rng.shuffle(pool)
            for m in pool:
                if len([c for c in chosen if MUT[c].kind == kind]) >= n:
                    break
                if m.group not in groups:
                    chosen.append(m.id)
                    groups.add(m.group)
        return self.make_valid(pkg_id, chosen, drop=True)

    def make_valid(self, pkg_id: str, muts: list[str], drop: bool = False):
        """when() зависит от товара, который ещё не выбран: подбираем параметры заранее.
        drop=True — убрать неподходящие мутации; иначе перебирать параметры, пока все не подойдут."""
        rng = self.rng
        for _ in range(200):
            seed = rng.random()
            p = make_params(random.Random(seed), pkg_id)
            ok_ = [c for c in muts if MUT[c].when(p)]
            if drop or len(ok_) == len(muts):
                self.rng = random.Random(seed)
                out = self.make(pkg_id, ok_)
                self.rng = random.Random(rng.random())
                return out
        raise ValueError(f"Нет подходящих параметров для {muts}")
