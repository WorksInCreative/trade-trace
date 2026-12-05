"""Эталон цен из UN Comtrade → reference/prices.json.

Comtrade даёт агрегаты (страна-экспортёр × страна-импортёр × месяц), а не отдельные сделки.
Поэтому берём месячные данные по многим парам стран за 2–3 года: каждая строка — одна «точка цены»,
перцентили считаем по ним. Это грубый ориентир, и в интерфейсе он так и подписан.

1) Скачать CSV на https://comtradeplus.un.org (Trade data → Goods, Monthly, HS, коды 841360 и т.д.,
   Reporters: All, Partners: All, Flow: Export) или через API c бесплатным ключом
   (https://comtradedeveloper.un.org, заголовок Ocp-Apim-Subscription-Key).
2) uv run python tools/build_prices.py data/comtrade_841360.csv [ещё.csv ...]

Нужные колонки (названия как в выгрузке Comtrade Plus): cmdCode, primaryValue, qty, qtyUnitAbbr, netWgt.
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "reference" / "prices.json"
MIN_N = 20


def pct(xs: list[float]) -> dict | None:
    if len(xs) < MIN_N:
        return None
    q = statistics.quantiles(sorted(xs), n=20, method="inclusive")  # шаг 5%
    return {"p5": round(q[0], 2), "p25": round(q[4], 2), "p50": round(q[9], 2), "p75": round(q[14], 2),
            "p95": round(q[18], 2)}


def main(paths: list[str]):
    per_unit, per_kg, names = defaultdict(list), defaultdict(list), {}
    for path in paths:
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                hs = (row.get("cmdCode") or "").strip()[:6]
                try:
                    value = float(row.get("primaryValue") or 0)
                    qty = float(row.get("qty") or 0)
                    kg = float(row.get("netWgt") or 0)
                except ValueError:
                    continue
                if value < 1000:  # мелкие партии сильно шумят
                    continue
                if qty > 0 and (row.get("qtyUnitAbbr") or "").lower() in ("u", "n", "pcs", "number of items"):
                    per_unit[hs].append(value / qty)
                if kg > 0:
                    per_kg[hs].append(value / kg)
                names.setdefault(hs, row.get("cmdDesc", "")[:80])
    data = json.loads(OUT.read_text(encoding="utf-8"))
    for hs in sorted(set(per_unit) | set(per_kg)):
        pu, pk = pct(per_unit[hs]), pct(per_kg[hs])
        if not pu and not pk:
            print(f"{hs}: мало точек ({len(per_unit[hs])} шт., {len(per_kg[hs])} кг) — пропущен")
            continue
        data[hs] = {"name": names.get(hs) or data.get(hs, {}).get("name", hs), "per_unit": pu, "per_kg": pk,
                    "n": max(len(per_unit[hs]), len(per_kg[hs])), "source": "UN Comtrade (" +
                    ", ".join(Path(p).name for p in paths) + ")"}
        print(f"{hs}: {data[hs]['n']} точек, за шт. {pu}, за кг {pk}")
    data["_note"] = "Перцентили цены по UN Comtrade; коды без данных Comtrade остаются синтетическими."
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
