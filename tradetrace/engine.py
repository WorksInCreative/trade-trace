"""Прогон правил по пакету и вердикт."""
from __future__ import annotations

import time

from . import rules as _rules  # noqa: F401  регистрирует правила
from .core import BAD, CLASSES, ERROR, FLAG, OK, RANK, RULES, SKIP, TRANSPORT_TYPES, WARN, Package, Result
from .normalize import ddmm, parse_date, parse_number
from . import llm
from .reference import Reference

CONF_MIN = 0.8  # ниже — поле считается ненадёжным, по нему нельзя ставить bad/flag

# Версия набора правил и редакции норм: в каждом ответе, чтобы на вопрос аудитора «по какой редакции?» был ответ.
RULES_VERSION = "2026.12.06"
NORMS = [
    {"name": "UCP 600", "edition": "ICC Publication No. 600, ред. 2007"},
    {"name": "ISBP 821", "edition": "ICC, ред. 2023"},
    {"name": "MT700 / MT734", "edition": "SWIFT Standards MT, ноябрь 2025 [сверить]"},
    {"name": "Валютный контроль РУз", "edition": "Закон «О валютном регулировании» (ЗРУ-573, 2019) [сверить редакцию]"},
    {"name": "Индикаторы TBML", "edition": "FATF/Egmont, Trade-Based Money Laundering: Risk Indicators, 2021"},
]

# Балл риска: каждая сработавшая находка добавляет вес, веса складываются как вероятности
# (1 − Π(1 − w)), поэтому балл не выходит за 100 и одна тяжёлая находка весит больше трёх мелких.
RISK_W = {FLAG: 0.45, BAD: 0.25, WARN: 0.08, ERROR: 0.05}
RISK_CLS = {"C": 1.2, "D": 1.5, "X": 0.5}  # признаки отмывания и санкции тяжелее, самопроверка легче

VERDICTS = {
    "escalate": "Передать в комплаенс (клиенту не сообщать)",
    "return": "Вернуть на исправление",
    "hold": "Приостановить: нарушение валютного контроля",
    "review": "Проверить вручную",
    "pay": "Можно платить",
}

DOC_NAMES = {
    "contract": "Контракт", "lc": "Аккредитив", "invoice": "Инвойс", "packing": "Упак. лист",
    "rail_waybill": "Накладная СМГС", "road_cmr": "CMR", "bill_of_lading": "Коносамент",
    "origin_cert": "Сертификат происхождения", "customs": "ГТД",
}


CORE_DOCS = {"lc": ["lc", "invoice"], "fx_control": ["contract", "invoice"]}


def _finding(rule, res: Result) -> dict:
    status, msg = res.status, res.msg
    conf = min((v.conf for v in res.src), default=1.0)
    if status in (BAD, FLAG) and conf < CONF_MIN:
        status = WARN
        msg += f" (уверенность распознавания {conf:.2f} — сверьте поле на скане, прежде чем возвращать)"
    return {
        "rule": rule.id, "title": rule.title, "status": status, "engine": rule.engine, "cls": rule.cls,
        "ref": rule.ref, "docs": res.docs or list(rule.docs), "msg": msg,
        "src": [{"path": v.path, "value": v.v if not isinstance(v.v, list) else None, "conf": v.conf, "loc": v.src}
                for v in res.src],
        "conf": round(conf, 3), **({"extra": res.extra} if res.extra else {}),
    }


def verdict(findings: list[dict]) -> str:
    st = {f["status"] for f in findings}
    if FLAG in st:
        return "escalate"
    bad_cls = {f["cls"] for f in findings if f["status"] == BAD}
    if bad_cls - {"B"}:
        return "return"
    if bad_cls:
        return "hold"
    if WARN in st or ERROR in st:
        return "review"
    return "pay"


def check(data: dict, ref: Reference) -> dict:
    t0 = time.perf_counter()
    p = Package(data)
    findings = []
    for r in RULES:
        try:
            res = r.fn(p, ref) or Result(SKIP, "")
        except Exception as e:  # правило не должно ронять весь пакет
            res = Result(ERROR, f"Ошибка правила: {type(e).__name__}: {e}")
        findings.append(_finding(r, res))
    _ai_notes(p, findings)
    findings.sort(key=lambda f: (-RANK[f["status"]], f["rule"]))
    v = verdict(findings)
    core = CORE_DOCS.get(data.get("mode", "lc"), CORE_DOCS["lc"])
    missing = [DOC_NAMES[t] for t in core if not p.all(t)]
    if missing and v == "pay":
        v = "review"  # без основных документов «платить» сказать нельзя: правилам нечего было проверять
    counts = {k: sum(f["status"] == k for f in findings) for k in (FLAG, BAD, WARN, OK, SKIP, ERROR)}
    price = next((f.get("extra") for f in findings if f["rule"] == "R13" and f.get("extra")), None)
    return {
        "package_id": p.id, "verdict": v, "verdict_text": VERDICTS[v], "counts": counts, "missing_core": missing,
        "risk": risk(findings), "notice": notice(p, findings, v),
        "findings": findings, "price": price, "timeline": timeline(p, findings),
        "docs": [{"id": d.id, "type": d.type, "name": DOC_NAMES.get(d.type, d.type)} for d in p.docs],
        "classes": CLASSES, "rules_version": RULES_VERSION, "norms": NORMS,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


def risk(findings: list[dict]) -> dict:
    """Балл 0–100 с разбивкой: сколько баллов дала каждая находка. Вердикт не меняет — это ориентир для очереди."""
    left, parts = 1.0, []
    for f in findings:
        w = RISK_W.get(f["status"])
        if not w:
            continue
        w = min(w * RISK_CLS.get(f["cls"], 1.0), 0.9)
        parts.append({"rule": f["rule"], "title": f["title"], "status": f["status"], "points": round(left * w * 100)})
        left *= 1 - w
    score = round((1 - left) * 100)
    level = "high" if score >= 50 else "medium" if score >= 20 else "low"
    return {"score": score, "level": level, "level_text": {"high": "высокий", "medium": "средний", "low": "низкий"}[level],
            "parts": sorted(parts, key=lambda x: -x["points"])}


def notice(p: Package, findings: list[dict], v: str) -> dict | None:
    """Уведомление об отказе по UCP 600 ст. 16(c): одно сообщение со всеми расхождениями сразу.

    Второго шанса нет: расхождение, не названное в уведомлении, банк потом заявить не может (ст. 16(f)).
    При escalate уведомление не готовим: клиенту нельзя сообщать о передаче в комплаенс.
    """
    if v != "return":
        return None
    lc = p.one("lc")
    items = [f for f in findings if f["status"] == BAD and f["cls"] in ("A", "X")]
    if not items:
        return None
    lines = [
        f"Аккредитив {lc.v('no', '—') if lc else '—'} · пакет {p.id} · документы представлены {ddmm(parse_date(p.presented)) if parse_date(p.presented) else '—'}",
        "",
        "Банк отказывается выполнить обязательство по аккредитиву (UCP 600 ст. 16(c)(i)).",
        "Расхождения (ст. 16(c)(ii)):",
        *[f"{i}. {f['msg']} [{f['ref']}]" for i, f in enumerate(items, 1)],
        "",
        "Документы удерживаются банком до получения дальнейших указаний от предъявителя (ст. 16(c)(iii)(a)).",
        "Уведомление направляется не позднее пятого банковского дня после дня представления (ст. 16(d)).",
    ]
    return {"rule": "UCP 600 ст. 16(c)", "swift": "MT734", "count": len(items),
            "deadline_note": "не позднее 5 банковских дней после представления (ст. 14(b), 16(d))",
            "text": "\n".join(lines)}


def _ai_notes(p: Package, findings: list[dict]):
    """Локальная модель поясняет спорное описание товара. Статус находки не меняется: решает правило и человек."""
    if not llm.enabled():
        return
    lc, inv = p.one("lc"), p.one("invoice")
    for f in findings:
        if f["rule"] == "R03" and f["status"] == WARN and lc and inv:
            inv_text = " ; ".join(str(x.get("goods", "")) for x in (inv.v("lines") or []))
            f["ai_note"] = llm.compare_goods(str(lc.v("goods")), inv_text)


def timeline(p: Package, findings: list[dict]) -> list[dict]:
    st = {f["rule"]: f["status"] for f in findings}
    lc, k, inv = p.one("lc"), p.one("contract"), p.one("invoice")
    ev = []

    def add(d, text, kind=""):
        d = parse_date(d)
        if d:
            ev.append({"date": d.isoformat(), "label": ddmm(d), "text": text, "kind": kind})

    if k:
        add(k.v("date"), f"Контракт {k.v('no', '')} (ИДН {k.v('idn', '—')})")
    if lc:
        add(lc.v("issued"), f"Открыт аккредитив {lc.v('no', '')} на {lc.v('currency', '')} {lc.v('amount', '')}")
        add(lc.v("latest_ship"), "Крайний срок отгрузки :44C:", "limit")
        add(lc.v("expiry"), "Аккредитив истекает :31D:", "limit")
    ships = []
    for w in p.all(*TRANSPORT_TYPES):
        d = w.v("stamp_date") or w.v("issue_date")
        ships.append(parse_date(d))
        add(d, f"Отгрузка по накладной {w.v('no', '')}", "bad" if st.get("R07") == BAD else "ok")
    if inv:
        add(inv.v("date"), f"Инвойс {inv.v('no', '')} на {inv.v('currency', '')} {inv.v('total', '')}")
    ships = [s for s in ships if s]
    if lc and ships:
        from datetime import timedelta
        days = parse_number(lc.v("presentation_days")) or 21
        add(max(ships) + timedelta(days=int(days)), f"Крайний срок подачи ({int(days)} дн.)", "limit")
    add(p.presented, "Документы поданы в банк", "bad" if st.get("R09") == BAD else "ok")
    for e in p.ledger:
        kind = {"payment": "Платёж", "customs": "ГТД оформлена"}.get(e.get("kind"), e.get("kind"))
        add(e.get("date"), f"{kind}: {e.get('currency', '')} {e.get('amount')} (ИДН {e.get('idn')})")
    return sorted(ev, key=lambda x: x["date"])
