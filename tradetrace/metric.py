"""Метрика на синтетических пакетах: найдено / пропущено / ложные срабатывания.

    uv run python -m tradetrace.metric --n 300 --seed 42 [--json out.json] [--show-fp]

Считаем отдельно:
  * по правилам (TP/FN/FP), по классам ошибок, по типам ошибок;
  * по пакетам: чистый пакет (только допустимые отличия) не должен получить вердикт хуже «платить»;
    пакет с ошибкой не должен получить «платить»;
  * 95% доверительный интервал Вильсона — на 300 пакетах он всё ещё заметный, это нужно говорить.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from collections import Counter, defaultdict

from .core import RULES
from .engine import check
from .generator import MUT, Generator
from .reference import Reference

FIRED = {"warn", "bad", "flag", "error"}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def run(n: int, seed: int) -> dict:
    ref = Reference.load()
    gen = Generator(seed, ref)
    per_rule = defaultdict(Counter)
    per_mut = defaultdict(Counter)
    fp_examples = defaultdict(list)
    pkg_clean, pkg_err = Counter(), Counter()
    strength = defaultdict(Counter)
    times = []
    for i in range(n):
        pkg, expect, maybe = gen.random(f"SYN-{seed}-{i:04d}")
        t0 = time.perf_counter()
        res = check(pkg, ref)
        times.append((time.perf_counter() - t0) * 1000)
        st = {f["rule"]: f["status"] for f in res["findings"]}
        fired = {r for r, s in st.items() if s in FIRED}
        for r in expect:
            per_rule[r]["tp" if r in fired else "fn"] += 1
            if r in fired:
                strength[r][st[r]] += 1
        for r in fired - expect - maybe:
            per_rule[r]["fp"] += 1
            if len(fp_examples[r]) < 3:
                msg = next(f["msg"] for f in res["findings"] if f["rule"] == r)
                fp_examples[r].append({"package": pkg["package_id"], "mutations": pkg["_truth"]["mutations"],
                                       "msg": msg})
        muts = pkg["_truth"]["mutations"]
        for m in muts:
            if MUT[m].kind == "error":
                per_mut[m]["n"] += 1
                per_mut[m]["hit"] += int(MUT[m].expect <= fired)
            else:
                per_mut[m]["n"] += 1
                per_mut[m]["silent"] += int(not (fired - expect - maybe))
        has_err = any(MUT[m].kind == "error" for m in muts)
        if has_err:
            pkg_err["n"] += 1
            pkg_err["caught"] += int(res["verdict"] != "pay")
        else:
            pkg_clean["n"] += 1
            pkg_clean["pay"] += int(res["verdict"] == "pay")
    return dict(n=n, seed=seed, per_rule=per_rule, per_mut=per_mut, fp_examples=fp_examples,
                pkg_clean=pkg_clean, pkg_err=pkg_err, strength=strength,
                ms_median=statistics.median(times), ms_p95=sorted(times)[int(0.95 * len(times)) - 1])


def _pct(k, n):
    if not n:
        return "   —"
    lo, hi = wilson(k, n)
    return f"{k:>3}/{n:<3} {k / n:6.1%}  [{lo:.0%}–{hi:.0%}]"


def report(r: dict, show_fp: bool = False) -> str:
    out = [f"Пакетов: {r['n']} (seed {r['seed']}), проверка: медиана {r['ms_median']:.1f} мс, "
           f"p95 {r['ms_p95']:.1f} мс на пакет", ""]
    c, e = r["pkg_clean"], r["pkg_err"]
    out.append("ПО ПАКЕТАМ")
    out.append(f"  с ошибкой — не пропущен к оплате:     {_pct(e['caught'], e['n'])}")
    out.append(f"  без ошибок — вердикт «платить»:       {_pct(c['pay'], c['n'])}")
    out.append("")
    out.append("ПО ТИПАМ ОШИБОК (найдено всеми ожидаемыми правилами)")
    for m, x in sorted(r["per_mut"].items()):
        if MUT[m].kind == "error":
            out.append(f"  {m:<18} {MUT[m].title:<40} {_pct(x['hit'], x['n'])}")
    out.append("")
    out.append("ДОПУСТИМЫЕ ОТЛИЧИЯ (правила промолчали)")
    for m, x in sorted(r["per_mut"].items()):
        if MUT[m].kind == "benign":
            out.append(f"  {m:<18} {MUT[m].title:<52} {_pct(x['silent'], x['n'])}")
    out.append("")
    out.append("ПО ПРАВИЛАМ                                    TP   FN   FP   полнота   точность")
    titles = {x.id: x.title for x in RULES}
    for rid in sorted({x.id for x in RULES}):
        x = r["per_rule"].get(rid, Counter())
        tp, fn, fp = x["tp"], x["fn"], x["fp"]
        rec = f"{tp / (tp + fn):.0%}" if tp + fn else "—"
        prec = f"{tp / (tp + fp):.0%}" if tp + fp else "—"
        s = r["strength"].get(rid)
        st = " (" + ", ".join(f"{k}:{v}" for k, v in s.items()) + ")" if s and len(s) > 1 else ""
        out.append(f"  {rid:<4} {titles[rid][:40]:<40} {tp:>4} {fn:>4} {fp:>4}   {rec:>6}   {prec:>6}{st}")
    if show_fp and r["fp_examples"]:
        out.append("")
        out.append("ПРИМЕРЫ ЛОЖНЫХ СРАБАТЫВАНИЙ")
        for rid, exs in r["fp_examples"].items():
            for ex in exs:
                out.append(f"  {rid} {ex['package']} {ex['mutations']}: {ex['msg']}")
    out.append("")
    out.append("Данные синтетические: метрика показывает, что правила ловят известные типы ошибок и молчат на "
               "допустимых отличиях. На реальных документах банка её нужно пересчитать.")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--json")
    ap.add_argument("--show-fp", action="store_true")
    a = ap.parse_args()
    r = run(a.n, a.seed)
    print(report(r, a.show_fp))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1, default=dict)


if __name__ == "__main__":
    main()
