"""Каждая ошибка → ровно ожидаемые правила; каждое допустимое отличие → тишина."""
import pytest

from tradetrace.engine import check
from tradetrace.generator import MUT, MUTATIONS, Generator
from tradetrace.normalize import (company_similarity, norm_country, norm_docno, parse_date, parse_number,
                                  words_to_number)
from tradetrace.reference import Reference

FIRED = {"warn", "bad", "flag", "error"}


def fired(res):
    return {f["rule"] for f in res["findings"] if f["status"] in FIRED}


@pytest.fixture()
def gen():
    ref = Reference.load()
    return Generator(7, ref), ref


def test_clean_package_pays(gen):
    g, ref = gen
    for i in range(30):
        pkg, _, _ = g.make(f"T{i}")
        res = check(pkg, ref)
        assert res["verdict"] == "pay", (i, [(f["rule"], f["msg"]) for f in res["findings"] if f["status"] in FIRED])


@pytest.mark.parametrize("m", [m.id for m in MUTATIONS])
def test_each_mutation_alone(gen, m):
    g, ref = gen
    for i in range(15):
        pkg, expect, maybe = g.make_valid(f"T-{m}-{i}", [m])
        got = fired(check(pkg, ref))
        if MUT[m].kind == "benign":
            assert not (got - maybe), (m, got)
        elif m.startswith("t_") or m in ("underprice",):
            assert not (got - expect - maybe), (m, got)  # тонкие ошибки могут быть пропущены, но не ложные
        else:
            assert expect <= got and not (got - expect - maybe), (m, expect, got)


def test_numbers():
    assert parse_number("45 500,00") == 45500
    assert parse_number("45,500.00") == 45500
    assert parse_number("45.500,00") == 45500
    assert parse_number("USD46000,00") == 46000
    assert parse_number("2 450,5") == 2450.5


def test_dates():
    assert str(parse_date("22.09.2026")) == "2026-09-22"
    assert str(parse_date("260925")) == "2026-09-25"
    assert str(parse_date("25 SEP 2026")) == "2026-09-25"
    assert str(parse_date("22 сентября 2026 г.")) == "2026-09-22"


def test_words():
    assert words_to_number("SAY US DOLLARS FORTY FIVE THOUSAND FIVE HUNDRED ONLY") == 45500
    assert words_to_number("US DOLLARS ONE HUNDRED AND TWENTY AND CENTS FIFTY ONLY") == 120.5
    assert words_to_number("Сорок пять тысяч пятьсот долларов США 00 центов") == 45500
    assert words_to_number("five hundred and twenty dollars and fifty cents") == 520.5


def test_names_and_codes():
    assert company_similarity("Xi'an Hydro Machinery Co., Ltd.", "XI'AN HYDRO MACHINERY COMPANY LIMITED") == 1
    assert company_similarity("ООО «Тошкент Насос Сервис»", "OOO «Toshkent Nasos Servis»") == 1
    assert norm_docno("СМГС № 024081577") == norm_docno("SMGS 24081577") == "24081577"
    assert norm_country("КНР") == norm_country("People's Republic of China") == "CN"


def test_low_confidence_never_returns(gen):
    """Значение с низкой уверенностью распознавания не может дать «вернуть» — только «проверить»."""
    g, ref = gen
    pkg, _, _ = g.make("LOWCONF")
    inv = next(d for d in pkg["docs"] if d["type"] == "invoice")["fields"]
    inv["total"] = {"v": inv["total"] * 10, "conf": 0.55, "src": {"file": "invoice.pdf", "page": 1}}
    res = check(pkg, ref)
    r01 = next(f for f in res["findings"] if f["rule"] == "R01")
    assert r01["status"] == "warn" and res["verdict"] == "review"


def test_services_without_shipment():
    ref = Reference.load()
    pkg = {"package_id": "S", "docs": [{"type": "invoice", "fields": {
        "no": "1", "currency": "USD", "total": 90000,
        "lines": [{"goods": "Консультационные услуги по маркетингу", "qty": 1, "price": 90000, "amount": 90000}]}}]}
    assert "R22" in fired(check(pkg, ref))


def test_sea_transship_forbidden():
    ref = Reference.load()
    pkg = {"package_id": "B", "docs": [
        {"type": "lc", "fields": {"transship": "NOT ALLOWED"}},
        {"type": "bill_of_lading", "fields": {"no": "MSKU1", "transship": "Jebel Ali"}}]}
    r16 = next(f for f in check(pkg, ref)["findings"] if f["rule"] == "R16")
    assert r16["status"] == "bad"


def test_partial_input_does_not_crash():
    res = check({"package_id": "E", "docs": [{"type": "invoice", "fields": {"total": "мусор"}}]}, Reference.load())
    assert not [f for f in res["findings"] if f["status"] == "error"]


def test_mt700_roundtrip(gen):
    """Аккредитив → текст MT700 → разбор → тот же вердикт. Включая ABOUT, :39A: и :48:."""
    from tradetrace.extract import parse_mt700, render_mt700
    g, ref = gen
    for muts in ([], ["b_about"], ["b_48"], ["late_ship"]):
        pkg, expect, _ = g.make_valid("MT", muts)
        before = check(pkg, ref)
        i = next(i for i, d in enumerate(pkg["docs"]) if d["type"] == "lc")
        lc = parse_mt700(render_mt700(pkg["docs"][i]["fields"]))
        lc["fields"]["applicant_country"], lc["fields"]["beneficiary_country"] = "UZ", "CN"
        pkg["docs"][i] = lc
        after = check(pkg, ref)
        assert after["verdict"] == before["verdict"] and fired(after) == fired(before), (muts, fired(after))


def test_empty_package_is_never_paid():
    ref = Reference.load()
    assert check({"package_id": "E", "docs": []}, ref)["verdict"] == "review"
    only_inv = {"package_id": "I", "docs": [{"type": "invoice", "fields": {"total": 100, "currency": "USD"}}]}
    assert check(only_inv, ref)["verdict"] == "review"


def test_pdf_roundtrip_demo_and_mutations(gen):
    """JSON → PDF → извлечение → те же поля и тот же вердикт; битый файл — понятная ошибка."""
    from tradetrace.pdf_roundtrip import field_diffs, via_pdf
    g, ref = gen
    for m in ["", "b_numbers", "b_dates", "b_buyer_cyr", "b_invoice_ru", "goods_swap", "partial", "words"]:
        pkg, _, _ = g.make_valid(f"PDF-{m}", [m] if m else [])
        ext = via_pdf(pkg)
        assert not field_diffs(pkg, ext), (m, field_diffs(pkg, ext))
        a, b = check(pkg, ref), check(ext, ref)
        assert a["verdict"] == b["verdict"] and fired(a) == fired(b), (m, fired(a), fired(b))


def test_broken_pdf_is_clear_error():
    from tradetrace.pdf_extract import extract_pdf
    with pytest.raises(ValueError, match="повреждён"):
        extract_pdf(b"%PDF-1.4\n%%EOF", "broken.pdf")


def _demo(sid):
    from tradetrace.demo import SCENARIOS, demo_reference
    make = next(m for i, _, _, m in SCENARIOS if i == sid)
    return check(make()[0], demo_reference())


def test_risk_score_bounds_and_order():
    clean, late, sanc = _demo("clean"), _demo("late"), _demo("sanctions")
    assert clean["risk"]["score"] == 0 and clean["risk"]["parts"] == []
    assert 0 < late["risk"]["score"] < sanc["risk"]["score"] <= 100
    assert sanc["risk"]["level"] == "high"


def test_refusal_notice_lists_every_discrepancy_once():
    res = _demo("swap")
    n = res["notice"]
    assert res["verdict"] == "return" and n["swift"] == "MT734"
    bad_a = [f for f in res["findings"] if f["status"] == "bad" and f["cls"] in ("A", "X")]
    assert n["count"] == len(bad_a) >= 2
    for f in bad_a:
        assert n["text"].count(f["msg"]) == 1


def test_no_notice_when_escalated_or_paid():
    # при передаче в комплаенс клиенту ничего не сообщаем
    assert _demo("sanctions")["notice"] is None
    assert _demo("clean")["notice"] is None


def test_rules_version_in_every_answer():
    res = _demo("clean")
    assert res["rules_version"] and any(n["name"] == "UCP 600" for n in res["norms"])
