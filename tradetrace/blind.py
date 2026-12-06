"""Слепой тест: пакеты, которые написал человек, не видевший rules.py и generator.py.

    uv run python -m tradetrace.blind             # таблица по tests/blind/*.json
    uv run python -m tradetrace.blind --verbose   # плюс сработавшие правила по каждому пакету

Формат файла — tests/blind/_template.json (это чистый демо-пакет):
    expect: "not_pay" — в пакете ошибка или схема, к оплате пропускать нельзя;
            "pay"     — изменения допустимы, система должна промолчать.
    what:   своими словами, что испорчено. Номера правил автор не знает и не пишет.

Это честная цифра для защиты, в отличие от метрики на генераторе: там ошибки придумал тот же человек, что и правила.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .demo import demo_reference
from .engine import check
from .metric import wilson

DIR = Path(__file__).resolve().parent.parent / "tests" / "blind"
FIRED = {"warn", "bad", "flag", "error"}


def load_cases(d: Path = DIR) -> list[tuple[str, dict]]:
    return [(p.name, json.loads(p.read_text())) for p in sorted(d.glob("*.json")) if not p.name.startswith("_")]


def run(cases: list[tuple[str, dict]]) -> list[dict]:
    ref = demo_reference()
    out = []
    for name, c in cases:
        res = check(c["package"], ref)
        want = c.get("expect", "not_pay")
        good = (res["verdict"] == "pay") == (want == "pay")
        out.append({"file": name, "author": c.get("author", "?"), "what": c.get("what", ""), "expect": want,
                    "verdict": res["verdict"], "good": good,
                    "fired": [f"{f['rule']}:{f['status']}" for f in res["findings"] if f["status"] in FIRED]})
    return out


def report(rows: list[dict], verbose: bool = False) -> str:
    if not rows:
        return f"В {DIR} нет пакетов. Скопируйте _template.json и испортите копию, не заглядывая в rules.py."
    lines = []
    for r in rows:
        mark = "✓" if r["good"] else "✗"
        lines.append(f"{mark} {r['file']:<28} ждали {r['expect']:<8} получили {r['verdict']:<9} {r['what'][:70]}")
        if verbose or not r["good"]:
            lines.append(f"    сработало: {', '.join(r['fired']) or '—'}")
    err = [r for r in rows if r["expect"] != "pay"]
    ok = [r for r in rows if r["expect"] == "pay"]
    lines.append("")
    if err:
        k = sum(r["good"] for r in err)
        lo, hi = wilson(k, len(err))
        lines.append(f"Ошибка не пропущена к оплате: {k}/{len(err)} ({k / len(err):.0%}), 95% ДИ {lo:.0%}–{hi:.0%}")
    if ok:
        k = sum(r["good"] for r in ok)
        lines.append(f"Допустимый пакет прошёл без ложной тревоги: {k}/{len(ok)}")
    lines.append(f"Авторы: {', '.join(sorted({r['author'] for r in rows}))}. Пакеты на демо-данных, не реальные документы.")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    print(report(run(load_cases()), ap.parse_args().verbose))


if __name__ == "__main__":
    main()
