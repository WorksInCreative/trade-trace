"""Правила сверки. Только детерминированный код: один пакет → всегда один ответ.

Каждое правило возвращает ok / warn / bad / flag / skip и ссылки на поля (Val),
по которым принято решение. flag — признак отмывания или санкций: пакет уходит
в комплаенс, клиенту об этом не сообщают.
"""
from __future__ import annotations

from datetime import date, timedelta

from .core import (TRANSPORT_TYPES, Package, Result, bad, flag, ok, rule, skip, warn)
from .normalize import (NATURE_WORDS, company_similarity, ddmm, goods_tokens, hs_digits,
                        is_countable, norm_country, norm_currency, norm_docno, norm_unit, parse_date,
                        parse_number, words_to_number, similarity)
from .reference import Reference, _place_key

# ---------- общие помощники ----------

UNIT_RU = {"pcs": "шт.", "kg": "кг", "t": "т", "sets": "компл."}


def money(x: float | None) -> str:
    if x is None:
        return "?"
    s = f"{x:,.2f}".replace(",", " ").replace(".", ",")
    return s[:-3] if s.endswith(",00") else s


def num(doc, name):
    """→ (число, Val) или (None, None)."""
    if doc is None:
        return None, None
    v = doc.get(name)
    return (parse_number(v.v), v) if v else (None, None)


def dt(doc, name):
    if doc is None:
        return None, None
    v = doc.get(name)
    return (parse_date(v.v), v) if v else (None, None)


def lines(inv) -> list[dict]:
    ls = inv.v("lines") or []
    return ls if isinstance(ls, list) else []


def invoice_qty(inv) -> float | None:
    ls = lines(inv)
    if ls:
        q = [parse_number(x.get("qty")) for x in ls]
        return sum(q) if all(v is not None for v in q) else None
    return num(inv, "qty")[0]


def invoice_unit(inv) -> str:
    ls = lines(inv)
    return norm_unit(ls[0].get("unit")) if ls else norm_unit(inv.v("unit"))


def tolerance(lc) -> tuple[float, float]:
    """:39A: «05/05» или [5, 5] → (+5, -5) в процентах."""
    t = lc.v("tolerance")
    if t is None:
        return 0.0, 0.0
    if isinstance(t, str):
        parts = [parse_number(x) or 0 for x in t.split("/")]
        parts += [0] * (2 - len(parts))
        return float(parts[0]), float(parts[1])
    return float(t[0]), float(t[1])


def ship_date(w):
    """UCP 600 ст. 24(a)(ii): дата штемпеля станции приёма, иначе дата выдачи."""
    d, v = dt(w, "stamp_date")
    if d:
        return d, v
    return dt(w, "issue_date")


def need(*docs) -> Result | None:
    missing = [n for n, d in docs if d is None]
    return skip("Нет документа: " + ", ".join(missing)) if missing else None


def worst(results: list[Result], ok_msg: str = "", *src) -> Result:
    order = {"ok": 0, "warn": 1, "bad": 2, "flag": 3}
    problems = [r for r in results if r.status != "ok"]
    if not problems:
        return ok(ok_msg, *src)
    top = max(problems, key=lambda r: order.get(r.status, 0))
    msg = "; ".join(r.msg for r in problems)
    return Result(top.status, msg, [v for r in problems for v in r.src])


# ---------- A. Аккредитив ----------


@rule("R01", "Сумма инвойса в пределах аккредитива", "UCP 600 ст. 18(b), 30(a); MT700 :32B: :39A:", "A",
      ("invoice", "lc"))
def r01(p: Package, ref: Reference):
    inv, lc = p.one("invoice"), p.one("lc")
    if r := need(("инвойс", inv), ("аккредитив", lc)):
        return r
    total, tv = num(inv, "total")
    amount, av = num(lc, "amount")
    if total is None or amount is None:
        return skip("Нет суммы")
    plus = tolerance(lc)[0]
    limit = amount * (1 + plus / 100)
    cur = norm_currency(lc.v("currency")) or ""
    tol = f" (+{plus:g}% по :39A:)" if plus else ""
    if total <= limit + 0.005:
        return ok(f"{cur} {money(total)} ≤ {money(limit)}{tol}", tv, av)
    return bad(f"Инвойс {cur} {money(total)} больше суммы аккредитива {money(limit)}{tol}. "
               "Банк может принять такой инвойс (ст. 18(b)), но не оплатит сверх суммы", tv, av)


@rule("R23", "Количество в пределах аккредитива", "UCP 600 ст. 30(a), 30(b); MT700 :45A:", "A", ("invoice", "lc"))
def r23(p, ref):
    inv, lc = p.one("invoice"), p.one("lc")
    if r := need(("инвойс", inv), ("аккредитив", lc)):
        return r
    want, wv = num(lc, "qty")
    got = invoice_qty(inv)
    if want is None or got is None:
        return skip("В аккредитиве не указано количество")
    unit = norm_unit(lc.v("qty_unit"))
    if lc.v("qty_about"):
        tol, why = 10, "«about» — ±10%, ст. 30(a)"
    elif not is_countable(unit):
        tol, why = 5, "товар не в штуках — ±5%, ст. 30(b)"
    else:
        tol, why = 0, "штучный товар без «about» — допуска нет"
    if abs(got - want) <= want * tol / 100 + 1e-9:
        return ok(f"{got:g} {unit} при {want:g} по :45A: ({why})", wv, inv.get("lines"))
    return bad(f"Отгружено {got:g} {unit}, в аккредитиве {want:g} ({why})", wv, inv.get("lines"))


@rule("R02", "Валюта инвойса = валюта аккредитива", "UCP 600 ст. 18(a)(iii); MT700 :32B:", "A", ("invoice", "lc"))
def r02(p, ref):
    inv, lc = p.one("invoice"), p.one("lc")
    if r := need(("инвойс", inv), ("аккредитив", lc)):
        return r
    a, b = norm_currency(inv.v("currency")), norm_currency(lc.v("currency"))
    if a and a == b:
        return ok(a, inv.get("currency"), lc.get("currency"))
    return bad(f"Инвойс в {a or inv.v('currency')}, аккредитив в {b or lc.v('currency')}",
               inv.get("currency"), lc.get("currency"))


@rule("R03", "Описание товара в инвойсе соответствует аккредитиву", "UCP 600 ст. 18(c); ISBP 821", "A",
      ("invoice", "lc"), engine="ai")
def r03(p, ref):
    """Детерминированная часть: коды моделей и «слова природы товара» (запчасти, б/у, лом).
    Остальное — warn; модель ИИ может только пояснить, но не поменять статус."""
    inv, lc = p.one("invoice"), p.one("lc")
    if r := need(("инвойс", inv), ("аккредитив", lc)):
        return r
    lc_text = lc.v("goods") or ""
    inv_text = " ; ".join(str(x.get("goods", "")) for x in lines(inv)) or inv.v("goods") or ""
    lw, lm = goods_tokens(lc_text)
    iw, im = goods_tokens(inv_text)
    src = (lc.get("goods"), inv.get("lines") or inv.get("goods"))
    missing_models = lm - im
    if missing_models:
        return bad(f"Модель {', '.join(sorted(missing_models)).upper()} из :45A: нет в инвойсе: «{inv_text}»", *src)
    nature = (iw & NATURE_WORDS) - lw
    if nature:
        return bad(f"Инвойс описывает другой товар: «{inv_text}» (в :45A: «{lc_text}»)", *src)
    if not lw:
        return warn("Не удалось разобрать :45A:, сверьте вручную", *src)
    cover = len(lw & iw) / len(lw)
    extra = iw - lw
    if cover >= 0.6 and extra:
        # ISBP: инвойс может содержать больше сведений, но не описывать другой товар — решает человек
        return warn(f"В инвойсе есть понятия, которых нет в :45A:: {', '.join(sorted(extra))}. "
                    f"«{inv_text}» против «{lc_text}»", *src)
    if cover >= 0.6:
        same_lang = any(c.isascii() for c in inv_text if c.isalpha()) == any(c.isascii() for c in lc_text if c.isalpha())
        note = "" if same_lang else " (инвойс на другом языке — сверено по словарю)"
        return ok(f"Соответствует :45A: ({cover:.0%} понятий){note}", *src)
    return warn(f"Совпадает {cover:.0%} понятий: «{inv_text}» против «{lc_text}». Нужна проверка специалистом", *src)


@rule("R04", "Продавец = бенефициар, покупатель = заявитель", "UCP 600 ст. 18(a)(i-ii), 14(j)", "A", ("invoice", "lc"))
def r04(p, ref):
    inv, lc = p.one("invoice"), p.one("lc")
    if r := need(("инвойс", inv), ("аккредитив", lc)):
        return r
    out = []
    for a, b, label in (("seller", "beneficiary", "Продавец/бенефициар"), ("buyer", "applicant", "Покупатель/заявитель")):
        va, vb = inv.get(a), lc.get(b)
        if not va or not vb:
            continue
        s = company_similarity(va.v, vb.v)
        if s >= 0.92:
            out.append(ok("", va, vb))
        elif s >= 0.75:
            out.append(warn(f"{label}: «{va.v}» ≈ «{vb.v}» (сходство {s:.2f})", va, vb))
        else:
            out.append(bad(f"{label}: «{va.v}» ≠ «{vb.v}»", va, vb))
    ca, cb = inv.get("seller_country"), lc.get("beneficiary_country")
    if ca and cb and norm_country(ca.v) != norm_country(cb.v):
        out.append(bad(f"Страна бенефициара: {ca.v} в инвойсе, {cb.v} в аккредитиве (ст. 14(j))", ca, cb))
    if not out:
        return skip("Нет сторон")
    return worst(out, "Стороны совпадают (с учётом форм ООО/Ltd и транслитерации)")


@rule("R05", "Количество: инвойс = упаковочный лист", "UCP 600 ст. 14(d)", "A", ("invoice", "packing"))
def r05(p, ref):
    inv, pl = p.one("invoice"), p.one("packing")
    if r := need(("инвойс", inv), ("упаковочный лист", pl)):
        return r
    a, b = invoice_qty(inv), num(pl, "qty")[0]
    if a is None or b is None:
        return skip("Нет количества")
    if abs(a - b) < 1e-6:
        return ok(f"{a:g} {invoice_unit(inv)}", inv.get("lines"), pl.get("qty"))
    return bad(f"{a:g} в инвойсе, {b:g} в упаковочном листе", inv.get("lines"), pl.get("qty"))


@rule("R06", "Вес брутто и места: упаковочный лист = транспортный документ", "UCP 600 ст. 14(d)", "A",
      ("packing", "rail_waybill"))
def r06(p, ref):
    pl, ws = p.one("packing"), p.all(*TRANSPORT_TYPES)
    if r := need(("упаковочный лист", pl), ("транспортный документ", ws[0] if ws else None)):
        return r
    g1, gv = num(pl, "gross_kg")
    m1, mv = num(pl, "places")
    g2 = sum(num(w, "gross_kg")[0] or 0 for w in ws)
    m2 = sum(num(w, "places")[0] or 0 for w in ws)
    wsrc = [w.get("gross_kg") for w in ws] + [w.get("places") for w in ws]
    out = []
    if g1 is not None and g2:
        if abs(g1 - g2) > 1.0:  # только округление до килограмма
            out.append(bad(f"Брутто {money(g1)} кг в упак. листе, {money(g2)} кг в накладной", gv, *wsrc))
    if m1 is not None and m2 and m1 != m2:
        out.append(bad(f"Мест {m1:g} в упак. листе, {m2:g} в накладной", mv, *wsrc))
    return worst(out, f"{money(g2)} кг, {m2:g} мест", gv, mv, *wsrc)


@rule("R07", "Отгрузка не позже срока аккредитива", "MT700 :44C:; UCP 600 ст. 24(a)(ii)", "A", ("rail_waybill", "lc"))
def r07(p, ref):
    lc, ws = p.one("lc"), p.all(*TRANSPORT_TYPES)
    if r := need(("аккредитив", lc), ("транспортный документ", ws[0] if ws else None)):
        return r
    last, lv = dt(lc, "latest_ship")
    if not last:
        return skip("В аккредитиве нет :44C:")
    out = []
    for w in ws:
        d, v = ship_date(w)
        if d and d > last:
            out.append(bad(f"Отгружено {ddmm(d)}, срок :44C: {ddmm(last)}", v, lv))
        elif d:
            out.append(ok("", v, lv))
    return worst(out, f"Отгрузка до {ddmm(last)}", lv)


@rule("R08", "Пункты отправления и назначения", "MT700 :44A: :44B: (:44E: :44F:)", "A", ("rail_waybill", "lc"))
def r08(p, ref):
    lc, ws = p.one("lc"), p.all(*TRANSPORT_TYPES)
    if r := need(("аккредитив", lc), ("транспортный документ", ws[0] if ws else None)):
        return r
    out = []
    for w in ws:
        for f, label in (("from", "отправления"), ("to", "назначения")):
            a, b = lc.get(f), w.get(f)
            if not a or not b:
                continue
            pa, pb = ref.place(a.v), ref.place(b.v)
            if pa and pb:
                if pa["code"] == pb["code"]:
                    out.append(ok("", a, b))
                else:
                    out.append(bad(f"Пункт {label}: «{b.v}» ({pb['city']}) вместо «{a.v}» ({pa['city']})", a, b))
            elif similarity(_place_key(a.v), _place_key(b.v)) >= 0.85:
                out.append(ok("", a, b))
            else:
                out.append(warn(f"Пункт {label} «{b.v}» нет в справочнике, в аккредитиве «{a.v}» — сверьте", a, b))
    return worst(out, "Маршрут соответствует (станции сопоставлены по справочнику)")


@rule("R09", "Документы поданы вовремя", "UCP 600 ст. 14(c), 6(d); MT700 :48: :31D:", "A", ("lc",))
def r09(p, ref):
    lc, ws = p.one("lc"), p.all(*TRANSPORT_TYPES)
    if r := need(("аккредитив", lc)):
        return r
    pres = parse_date(p.presented)
    if not pres:
        return skip("Не указана дата подачи")
    exp, ev = dt(lc, "expiry")
    out = []
    if exp and pres > exp:
        out.append(bad(f"Подано {ddmm(pres)}, аккредитив истёк {ddmm(exp)}", ev))
    if ws:  # 21 день — только если в пакете оригинал транспортного документа
        dates = [ship_date(w) for w in ws]
        dates = [x for x in dates if x[0]]
        if dates:
            sd, sv = max(dates, key=lambda x: x[0])
            days_v = lc.get("presentation_days")
            limit = int(parse_number(days_v.v)) if days_v else 21
            basis = ":48:" if days_v else "ст. 14(c)"
            n = (pres - sd).days
            if n > limit:
                out.append(bad(f"Подано через {n} дн. после отгрузки, лимит {limit} ({basis})", sv, days_v))
            else:
                out.append(ok(f"Через {n} дн. после отгрузки, лимит {limit} ({basis})", sv))
    return worst(out, out[0].msg if out else f"Подано {ddmm(pres)}")


@rule("R10", "Сертификат происхождения согласован с инвойсом", "UCP 600 ст. 14(d), 14(f)", "A",
      ("origin_cert", "invoice"))
def r10(p, ref):
    co, inv = p.one("origin_cert"), p.one("invoice")
    if r := need(("сертификат происхождения", co), ("инвойс", inv)):
        return r
    out = []
    a, b = co.get("country"), inv.get("origin")
    if a and b:
        if norm_country(a.v) and norm_country(a.v) == norm_country(b.v):
            out.append(ok("", a, b))
        else:
            out.append(bad(f"Страна происхождения: «{a.v}» в сертификате, «{b.v}» в инвойсе", a, b))
    q, qv = num(co, "qty")
    iq = invoice_qty(inv)
    if q is not None and iq is not None and abs(q - iq) > 1e-6:
        out.append(bad(f"Количество {q:g} в сертификате, {iq:g} в инвойсе", qv, inv.get("lines")))
    return worst(out, "Страна и количество совпадают")


@rule("R16", "Перевалка", "MT700 :43T:; UCP 600 ст. 24(e)", "A", ("rail_waybill", "lc"))
def r16(p, ref):
    lc, ws = p.one("lc"), p.all(*TRANSPORT_TYPES)
    if r := need(("аккредитив", lc), ("транспортный документ", ws[0] if ws else None)):
        return r
    forbidden = str(lc.v("transship") or "").upper().startswith("NOT")
    out = []
    for w in ws:
        t = w.get("transship")
        if not t or not forbidden:
            continue
        if w.type in ("rail_waybill", "road_cmr"):
            out.append(ok(f"Перевалка в {t.v} при запрете в :43T: допустима: один сквозной ж/д документ, "
                          "ст. 24(e)(iii)", t, lc.get("transship")))
        else:
            out.append(bad(f"Перевалка в {t.v}, а :43T: NOT ALLOWED", t, lc.get("transship")))
    if out:
        return worst(out, out[0].msg, *out[0].src)
    return ok("Без перевалки или перевалка разрешена")


@rule("R17", "Документы не датированы позже подачи", "UCP 600 ст. 14(i)", "A", ("lc",))
def r17(p, ref):
    lc = p.one("lc")
    pres = parse_date(p.presented)
    if not lc or not pres:
        return skip("Нет аккредитива или даты подачи")
    required = set(lc.v("docs_required") or [])
    out = []
    for d in p.docs:
        if d.type not in required:
            continue
        for f in ("date", "issue_date", "stamp_date"):
            x, v = dt(d, f)
            if x and x > pres:
                out.append(bad(f"{d.id}: дата {ddmm(x)} позже подачи {ddmm(pres)}", v))
    return worst(out, "Даты документов не позже подачи (инвойс может быть раньше выдачи аккредитива)")


@rule("R18", "Частичные отгрузки", "MT700 :43P:; UCP 600 ст. 31", "A", ("rail_waybill", "lc"))
def r18(p, ref):
    lc, ws = p.one("lc"), p.all(*TRANSPORT_TYPES)
    if not lc or len(ws) < 2:
        return ok("Одна отгрузка")
    if str(lc.v("partial") or "").upper().startswith("NOT"):
        return bad(f"{len(ws)} транспортных документа, а :43P: NOT ALLOWED", lc.get("partial"))
    return ok(f"{len(ws)} отгрузки, частичные разрешены", lc.get("partial"))


@rule("R19", "Все требуемые документы представлены", "MT700 :46A:", "A", ("lc",))
def r19(p, ref):
    lc = p.one("lc")
    if not lc or not lc.v("docs_required"):
        return skip("Нет списка :46A:")
    present = {d.type for d in p.docs}
    missing = [t for t in lc.v("docs_required") if t not in present]
    names = {"invoice": "инвойс", "packing": "упаковочный лист", "rail_waybill": "ж/д накладная",
             "origin_cert": "сертификат происхождения", "bill_of_lading": "коносамент", "road_cmr": "CMR",
             "insurance": "страховой полис"}
    if missing:
        return bad("Не представлены: " + ", ".join(names.get(t, t) for t in missing), lc.get("docs_required"))
    return ok("Все документы по :46A: на месте", lc.get("docs_required"))


@rule("R20", "Транспортный документ — оригинал", "UCP 600 ст. 24(b)(ii)", "A", ("rail_waybill",))
def r20(p, ref):
    ws = p.all(*TRANSPORT_TYPES)
    if not ws:
        return skip("Нет транспортного документа")
    out = []
    for w in ws:
        c = w.get("copy")
        kind = str(c.v).lower() if c else "original"
        if kind in ("original", "оригинал"):
            out.append(ok(""))
        elif kind in ("duplicate", "дубликат") and w.type == "rail_waybill":
            out.append(ok("«Дубликат накладной» СМГС принимается как оригинал (ст. 24(b)(ii))", c))
        else:
            out.append(bad(f"{w.id}: представлена копия («{c.v}»), нужен оригинал", c))
    msgs = [r.msg for r in out if r.msg]
    return worst(out, msgs[0] if msgs else "Оригинал")


# ---------- B. Валютный контроль ----------


@rule("R11", "Инвойс выставлен в рамках контракта", "Валютный контроль: контракт и спецификация [сверить акт]", "B",
      ("contract", "invoice"))
def r11(p, ref):
    k, invs = p.one("contract"), p.all("invoice")
    if r := need(("контракт", k), ("инвойс", invs[0] if invs else None)):
        return r
    out = []
    kno = k.get("no")
    for inv in invs:
        cn = inv.get("contract_no")
        if cn and kno and norm_docno(cn.v) != norm_docno(kno.v):
            out.append(bad(f"{inv.id}: ссылка на контракт «{cn.v}», а контракт «{kno.v}»", cn, kno))
        a, b = norm_currency(inv.v("currency")), norm_currency(k.v("currency"))
        if a and b and a != b:
            out.append(bad(f"{inv.id}: валюта {a}, в контракте {b}", inv.get("currency"), k.get("currency")))
        kp, kpv = num(k, "unit_price")
        for ln in lines(inv):
            pr = parse_number(ln.get("price"))
            if kp is not None and pr is not None and abs(pr - kp) > 0.005:
                out.append(bad(f"{inv.id}: цена {money(pr)}, в контракте {money(kp)}", inv.get("lines"), kpv))
    ka, kav = num(k, "amount")
    if ka is not None:
        tol = parse_number(k.v("tolerance_pct")) or 0
        s = sum(num(i, "total")[0] or 0 for i in invs)
        if s > ka * (1 + tol / 100) + 0.005:
            out.append(bad(f"Сумма инвойсов {money(s)} превышает сумму контракта {money(ka)}", kav,
                           *(i.get("total") for i in invs)))
    return worst(out, "Номер, валюта и цена совпадают с контрактом")


@rule("R26", "Контракт учтён в E-kontrakt (ЕЭИСВО), ИДН сходится", "Валютный контроль: учёт контрактов [сверить акт]",
      "B", ("contract", "customs"))
def r26(p, ref):
    k = p.one("contract")
    if not k:
        return skip("Нет контракта")
    idn = k.get("idn")
    if not idn:
        return bad("В контракте нет ИДН — платёж по нему банк провести не может")
    reg = ref.ekontrakt.get(str(idn.v))
    out = []
    if not reg:
        out.append(bad(f"ИДН {idn.v} не найден в E-kontrakt (имитация реестра)", idn))
    elif reg.get("contract_no") and str(reg["contract_no"]) != str(k.v("no")):
        out.append(bad(f"По ИДН {idn.v} в E-kontrakt контракт «{reg['contract_no']}», в пакете «{k.v('no')}»", idn))
    for d in p.all("invoice", "customs"):
        v = d.get("idn")
        if v and str(v.v) != str(idn.v):
            out.append(bad(f"{d.id}: ИДН {v.v}, в контракте {idn.v}", v, idn))
    return worst(out, f"ИДН {idn.v} учтён, во всех документах один", idn)


@rule("R12", "ГТД: код ТН ВЭД и фактурная стоимость (гр. 42) = инвойс", "Таможенная декларация, гр. 33, 42 [сверить]",
      "B", ("customs", "invoice"))
def r12(p, ref):
    g, inv = p.one("customs"), p.one("invoice")
    if r := need(("ГТД", g), ("инвойс", inv)):
        return r
    out = []
    ls = lines(inv)
    ih = hs_digits(ls[0].get("hs")) if ls else hs_digits(inv.v("hs"))
    gh, ghv = hs_digits(g.v("hs10")), g.get("hs10")
    if ih and gh and gh[:6] != ih[:6]:
        out.append(bad(f"В ГТД код {gh}, в инвойсе {ih} (сравнение по 6 знакам)", ghv, inv.get("lines")))
    v42, v42v = num(g, "invoice_value_42")
    total, tv = num(inv, "total")
    if v42 is not None and total is not None and abs(v42 - total) > 1:
        out.append(bad(f"Фактурная стоимость в ГТД {money(v42)}, в инвойсе {money(total)}", v42v, tv))
    a, b = norm_currency(g.v("currency")), norm_currency(inv.v("currency"))
    if a and b and a != b:
        out.append(bad(f"Валюта ГТД {a}, инвойса {b}", g.get("currency"), inv.get("currency")))
    v45 = num(g, "customs_value_45")[0]
    note = f"; таможенная стоимость (гр. 45) {money(v45)} включает доставку — с инвойсом не сравнивается" if v45 else ""
    return worst(out, f"Код {gh or ih}, стоимость {money(total)}{note}", ghv, v42v)


@rule("R25", "Аванс закрыт поставкой в срок", "Валютный контроль: дебиторская задолженность по импорту [сверить "
      "постановление КМ 2024]", "B", ("contract", "customs"))
def r25(p, ref):
    if not p.ledger:
        return skip("Нет движения по контракту")
    today = parse_date(p.check_date)
    if not today:
        return skip("Нет даты проверки")
    out = []
    by_idn: dict[str, dict] = {}
    for e in p.ledger:
        by_idn.setdefault(str(e.get("idn")), {"pay": [], "customs": 0.0})
        if e.get("kind") == "payment":
            by_idn[str(e.get("idn"))]["pay"].append((parse_date(e["date"]), parse_number(e["amount"])))
        elif e.get("kind") == "customs":
            by_idn[str(e.get("idn"))]["customs"] += parse_number(e["amount"]) or 0
    for idn, x in by_idn.items():
        covered, oldest = x["customs"], None
        for d, a in sorted(x["pay"]):
            if covered >= a - 0.005:
                covered -= a
            else:
                oldest = d
                break
        if oldest is None:
            out.append(ok(f"ИДН {idn}: авансы закрыты ГТД"))
            continue
        days = (today - oldest).days
        left = ref.advance_days - days
        if left < 0:
            out.append(bad(f"ИДН {idn}: аванс от {ddmm(oldest)} не закрыт поставкой {days} дн. "
                           f"(срок {ref.advance_days})"))
        elif left <= 30:
            out.append(warn(f"ИДН {idn}: до истечения срока поставки по авансу от {ddmm(oldest)} {left} дн."))
        else:
            out.append(ok(f"ИДН {idn}: аванс от {ddmm(oldest)}, до срока {left} дн."))
    return worst(out, out[0].msg if out else "")


# ---------- C. Отмывание через торговлю ----------


def _band(v: float, q: dict) -> str:
    if v > q["p95"] * 1.5 or v < q["p5"] / 1.5:
        return "flag"
    if v > q["p95"] or v < q["p5"]:
        return "warn"
    return "ok"


@rule("R13", "Цена против рынка", "FATF/Egmont: индикаторы TBML (завышение/занижение цены)", "C", ("invoice",),
      engine="stat")
def r13(p, ref):
    inv, pl = p.one("invoice"), p.one("packing")
    if not inv:
        return skip("Нет инвойса")
    ls = lines(inv)
    cur = norm_currency(inv.v("currency"))
    if not ls or not cur:
        return skip("Нет строк инвойса или валюты")
    total, tv = num(inv, "total")
    net = num(pl, "net_kg")[0] if pl else None
    out, extra = [], None
    for ln in ls:
        hs6 = hs_digits(ln.get("hs"))[:6]
        q = ref.prices.get(hs6)
        price = parse_number(ln.get("price"))
        if not q or price is None:
            out.append(warn(f"Нет эталона цен для кода {hs6 or '?'} — проверка цены не выполнена"))
            continue
        usd = ref.to_usd(price, cur)
        if usd is None:
            out.append(warn(f"Нет курса {cur} — проверка цены не выполнена"))
            continue
        parts, status, sides = [], "ok", []
        unit_ok = q.get("per_unit") and (is_countable(ln.get("unit")) or norm_unit(ln.get("unit")) == q.get("unit"))
        if unit_ok:
            b = _band(usd, q["per_unit"])
            status = max(status, b, key=["ok", "warn", "flag"].index)
            if b != "ok":
                sides.append(usd > q["per_unit"]["p50"])
            parts.append(f"USD {money(usd)} за {UNIT_RU.get(norm_unit(ln.get('unit')), ln.get('unit'))} "
                         f"({money(round(usd / q['per_unit']['p50'], 1))}× медианы, диапазон p5–p95 "
                         f"{money(q['per_unit']['p5'])}–{money(q['per_unit']['p95'])})")
        per_kg = None
        if len(ls) == 1 and net and total and q.get("per_kg"):
            per_kg = ref.to_usd(total, cur) / net
            b = _band(per_kg, q["per_kg"])
            status = max(status, b, key=["ok", "warn", "flag"].index)
            if b != "ok":
                sides.append(per_kg > q["per_kg"]["p50"])
            parts.append(f"USD {money(round(per_kg, 2))}/кг нетто (p5–p95 "
                         f"{money(q['per_kg']['p5'])}–{money(q['per_kg']['p95'])})")
        extra = {"hs": hs6, "name": q.get("name"), "unit_price_usd": usd, "per_kg_usd": per_kg,
                 "per_unit": q.get("per_unit"), "per_kg": q.get("per_kg"), "n": q.get("n"), "source": q.get("source")}
        # для товара в кг «за единицу» и «за кг» — одна и та же мера, совпадение ничего не добавляет
        both = len(sides) == 2 and sides[0] == sides[1] and is_countable(ln.get("unit"))
        if status == "warn" and both:
            status = "flag"  # две независимые меры (за единицу и за кг) вне диапазона в одну сторону
            parts.append("обе меры вне диапазона в одну сторону")
        text = "; ".join(parts) + f". Эталон: {q.get('n')} сделок, источник: {q.get('source')}"
        if status == "flag":
            text += ". Документы между собой могут сходиться — это признак, а не доказательство"
        out.append({"ok": ok, "warn": warn, "flag": flag}[status](text, inv.get("lines"), tv))
    res = worst(out, out[0].msg if out else "")
    res.extra = extra
    return res


@rule("R14", "Документ не использовался в другом пакете", "FATF: повторное использование документов", "C",
      ("rail_waybill", "invoice"))
def r14(p, ref):
    out = []
    for w in p.all(*TRANSPORT_TYPES):
        v = w.get("no")
        if v:
            seen = ref.archive.get(ref.waybill_key(v.v))
            if seen and seen != p.id:
                out.append(flag(f"Накладная {v.v} уже была в пакете {seen}: одна отгрузка — два платежа?", v))
    for inv in p.all("invoice"):
        v = inv.get("no")
        if v:
            seen = ref.archive.get(ref.invoice_key(inv.v("seller"), v.v))
            if seen and seen != p.id:
                out.append(flag(f"Инвойс {v.v} того же продавца уже был в пакете {seen}", v))
    return worst(out, "Номера накладной и инвойса ранее не встречались")


@rule("R22", "Услуги без отгрузки", "FATF: индикаторы TBML (фиктивные услуги)", "C", ("invoice",))
def r22(p, ref):
    inv = p.one("invoice")
    if not inv:
        return skip("Нет инвойса")
    text = " ".join(str(x.get("goods", "")) for x in lines(inv)).lower()
    services = any(w in text for w in ("услуг", "консалт", "консультац", "маркетинг", "service", "consult",
                                        "marketing", "advisory"))
    if services and not p.all(*TRANSPORT_TYPES):
        return warn(f"Инвойс на услуги без транспортных документов: «{text[:80]}». Нужны акты и подтверждение "
                    "реальности услуг", inv.get("lines"))
    return ok("Товарная сделка с транспортным документом")


# ---------- D. Санкции ----------


@rule("R15", "Стороны не в санкционных списках", "Санкционный комплаенс (OFAC, ЕС, ООН)", "D",
      ("contract", "invoice"))
def r15(p, ref):
    names: dict[str, object] = {}
    for d in p.docs:
        for f in ("seller", "buyer", "beneficiary", "applicant", "exporter", "carrier"):
            v = d.get(f)
            if v and str(v.v).strip():
                names.setdefault(str(v.v), v)
    if not names:
        return skip("Нет сторон")
    out = []
    for name, v in names.items():
        e, s = ref.screen(name)
        if e and s >= 0.92:
            out.append(flag(f"«{name}» совпадает с «{e['name']}» ({e['list']}, сходство {s:.2f})", v))
        elif e and s >= 0.82:
            out.append(warn(f"«{name}» похоже на «{e['name']}» ({e['list']}, сходство {s:.2f}) — проверить", v))
    return worst(out, f"Проверено сторон: {len(names)}, совпадений нет")


# ---------- X. Самопроверка документа и распознавания ----------


@rule("X01", "Строки инвойса складываются в итог", "Арифметика документа", "X", ("invoice",))
def x01(p, ref):
    inv = p.one("invoice")
    if not inv or not lines(inv):
        return skip("Нет строк")
    total, tv = num(inv, "total")
    out, s = [], 0.0
    for i, ln in enumerate(lines(inv), 1):
        q, pr, am = (parse_number(ln.get(k)) for k in ("qty", "price", "amount"))
        if None in (q, pr, am):
            continue
        s += am
        if abs(q * pr - am) > 0.01 + 1e-9 * am:
            out.append(warn(f"Строка {i}: {q:g} × {money(pr)} = {money(q * pr)}, указано {money(am)}",
                            inv.get("lines")))
    if total is not None and abs(s - total) > 0.01:
        out.append(warn(f"Сумма строк {money(s)} ≠ итог {money(total)}", tv))
    return worst(out, "Арифметика сходится")


@rule("X02", "Сумма прописью = сумма цифрами", "Самопроверка распознавания", "X", ("invoice",))
def x02(p, ref):
    inv = p.one("invoice")
    w = inv.get("total_words") if inv else None
    total, tv = num(inv, "total")
    if not w or total is None:
        return skip("Нет суммы прописью")
    n = words_to_number(w.v)
    if n is None:
        return warn(f"Не удалось прочитать сумму прописью: «{w.v}»", w)
    if abs(n - total) > 0.005:
        return warn(f"Прописью {money(n)}, цифрами {money(total)}: ошибка в документе или в распознавании", w, tv)
    return ok(f"Прописью {money(n)} = цифрами", w, tv)


@rule("X03", "Брутто не меньше нетто", "Самопроверка документа", "X", ("packing",))
def x03(p, ref):
    pl = p.one("packing")
    g, gv = num(pl, "gross_kg")
    n, nv = num(pl, "net_kg")
    if g is None or n is None:
        return skip("Нет веса")
    if g + 1e-9 < n:
        return bad(f"Брутто {money(g)} кг меньше нетто {money(n)} кг — физически невозможно", gv, nv)
    return ok(f"Брутто {money(g)} ≥ нетто {money(n)} кг", gv, nv)
