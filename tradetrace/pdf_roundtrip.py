"""Проверка извлечения: один пакет двумя путями — JSON напрямую и JSON → PDF → извлечение.

    uv run python -m tradetrace.pdf_roundtrip --n 300 --per-mutation 10

Любое отличие между путями — ошибка извлечения: потерянное поле, неверное число, сдвиг колонки.
Аккредитив в PDF не превращается (он приходит текстом MT700, это отдельный тест).
"""
from __future__ import annotations

import argparse
import time
from collections import Counter

from .engine import check
from .generator import MUTATIONS, Generator
from .normalize import parse_number
from .pdf_extract import extract_pdf
from .pdfgen import render_package
from .reference import Reference

FIRED = {"warn", "bad", "flag", "error"}


def via_pdf(pkg: dict) -> dict:
    files = render_package(pkg)
    docs = [d for d in pkg["docs"] if d["type"] == "lc"] + [extract_pdf(b, n) for n, b in files.items()]
    return {**pkg, "docs": docs}


def _same(a, b) -> bool:
    a = a["v"] if isinstance(a, dict) and "v" in a else a
    b = b["v"] if isinstance(b, dict) and "v" in b else b
    if isinstance(b, (int, float)) and not isinstance(b, bool) and isinstance(a, str):
        a = parse_number(a)  # в пакете «45 500,00» строкой, извлечено числом
        return a is not None and abs(a - b) < 0.005
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        nb = parse_number(b)
        return nb is not None and abs(nb - a) < 0.005
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(
            all(_same(x[k], y.get(k)) for k in x if x[k] is not None) for x, y in zip(a, b))
    return str(a).strip() == str(b).strip()


def field_diffs(orig: dict, ext: dict) -> list[str]:
    by_id = {d["id"]: d for d in ext["docs"]}
    out = []
    for d in orig["docs"]:
        if d["type"] == "lc":
            continue
        e = by_id.get(d["id"])
        if not e:
            out.append(f"{d['id']}: документ не извлечён")
            continue
        if e["type"] != d["type"]:
            out.append(f"{d['id']}: тип {e['type']} вместо {d['type']}")
        for k, v in d["fields"].items():
            if v is None or v == "":
                continue
            if k not in e["fields"]:
                out.append(f"{d['id']}.{k}: потеряно (было {v!r})")
            elif not _same(v, e["fields"][k]):
                out.append(f"{d['id']}.{k}: {v!r} → {e['fields'][k].get('v')!r}")
    return out


def compare(pkg: dict, ref: Reference, stats: Counter, examples: list):
    a = check(pkg, ref)
    ext = via_pdf(pkg)
    b = check(ext, ref)
    fa = {f["rule"]: f["status"] for f in a["findings"]}
    fb = {f["rule"]: f["status"] for f in b["findings"]}
    diffs = field_diffs(pkg, ext)
    stats["packages"] += 1
    stats["fields_bad"] += len(diffs)
    if a["verdict"] != b["verdict"]:
        stats["verdict_diff"] += 1
    changed = {r for r in fa if fa[r] != fb.get(r)}
    if changed:
        stats["rule_diff"] += 1
    extra = {r for r in fb if fb[r] in FIRED} - {r for r in fa if fa[r] in FIRED}
    if extra:
        stats["new_alarms_from_pdf"] += 1
    if (diffs or changed) and len(examples) < 8:
        examples.append({"pkg": pkg["package_id"], "muts": pkg["_truth"]["mutations"], "fields": diffs[:4],
                         "rules": {r: (fa[r], fb.get(r)) for r in changed}})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--per-mutation", type=int, default=10)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    ref = Reference.load()
    gen = Generator(a.seed, ref)
    stats, examples = Counter(), []
    t0 = time.perf_counter()
    for m in MUTATIONS:
        for i in range(a.per_mutation):
            compare(gen.make_valid(f"RT-{m.id}-{i}", [m.id])[0], ref, stats, examples)
    for i in range(a.n):
        compare(gen.random(f"RT-rand-{i}")[0], ref, stats, examples)
    dt = time.perf_counter() - t0
    print(f"Пакетов: {stats['packages']} ({dt / stats['packages'] * 1000:.0f} мс на пакет с генерацией и чтением PDF)")
    print(f"  неверно извлечённых полей:                 {stats['fields_bad']}")
    print(f"  пакетов, где PDF изменил статус правила:    {stats['rule_diff']}")
    print(f"  пакетов, где PDF изменил вердикт:           {stats['verdict_diff']}")
    print(f"  пакетов с новыми тревогами только из-за PDF: {stats['new_alarms_from_pdf']}")
    for ex in examples:
        print("  ПРИМЕР", ex)


if __name__ == "__main__":
    main()
