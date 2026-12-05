"""Справочные данные для правил: станции, эталон цен, курсы, санкции, архив документов, E-kontrakt.

Архив и реестр E-kontrakt в демо живут в памяти. В банке это запросы к базе прошлых
пакетов и к ЕЭИСВО; интерфейс (is_registered / seen) при этом не меняется.
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import company_similarity, norm_company, norm_docno, translit

REF_DIR = Path(__file__).resolve().parent.parent / "reference"


def _load(name: str) -> dict:
    return json.loads((REF_DIR / name).read_text(encoding="utf-8"))


def _place_key(s: str) -> str:
    s = re.sub(r"['`’ʻ]", "", translit(s))
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", s)).strip()


@dataclass
class Reference:
    places: list[dict] = field(default_factory=list)
    prices: dict = field(default_factory=dict)
    fx: dict = field(default_factory=dict)
    sanctions: list[dict] = field(default_factory=list)
    # (тип документа, ключ) → package_id, где он уже был
    archive: dict[tuple[str, str], str] = field(default_factory=dict)
    # ИДН → {"contract_no", "seller", "amount", "currency"}
    ekontrakt: dict[str, dict] = field(default_factory=dict)
    advance_days: int = 180  # [сверить] срок поставки по авансу, постановление КМ 2024

    @classmethod
    def load(cls) -> "Reference":
        ref = cls(
            places=_load("stations.json")["places"],
            prices={k: v for k, v in _load("prices.json").items() if not k.startswith("_")},
            fx={k: v for k, v in _load("fx.json").items() if not k.startswith("_")},
            sanctions=_load("sanctions.json")["entries"],
        )
        ref.sanctions += _load_ofac(REF_DIR / "sanctions" / "sdn.csv")
        for e in ref.sanctions:
            e["_norm"] = norm_company(e["name"])
        return ref

    # --- пункты ---
    def place(self, s: str | None) -> dict | None:
        """Название станции/города → запись справочника. Ищет точное имя, затем вхождение
        («Tashkent (Chukursay)» содержит и «tashkent», и «chukursay»)."""
        if not s:
            return None
        key = _place_key(s)
        for p in self.places:
            if key in (_place_key(n) for n in p["names"]):
                return p
        for p in self.places:
            for n in p["names"]:
                nk = _place_key(n)
                if len(nk) >= 4 and re.search(rf"\b{re.escape(nk)}\b", key):
                    return p
        return None

    # --- деньги ---
    def to_usd(self, amount: float, currency: str | None) -> float | None:
        rate = self.fx.get(currency or "")
        return amount * rate if rate is not None else None

    # --- архив ---
    @staticmethod
    def waybill_key(no) -> tuple[str, str]:
        return ("transport", norm_docno(no))

    @staticmethod
    def invoice_key(seller, no) -> tuple[str, str]:
        return ("invoice", f"{norm_company(seller)}|{norm_docno(no)}")

    def remember(self, key: tuple[str, str], package_id: str):
        self.archive.setdefault(key, package_id)

    # --- санкции ---
    def screen(self, name: str | None) -> tuple[dict | None, float]:
        best, score = None, 0.0
        if not name:
            return None, 0.0
        n = norm_company(name)
        for e in self.sanctions:
            s = company_similarity(n, e["_norm"]) if e["_norm"] else 0.0
            if s > score:
                best, score = e, s
        return best, score


def _load_ofac(path: Path) -> list[dict]:
    """sdn.csv с https://sanctionslist.ofac.treas.gov (без заголовка: ent_num, SDN_Name, SDN_Type, Program, ...)."""
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for row in csv.reader(f):
            if len(row) > 3 and row[1].strip() and row[2].strip().strip('"') != "individual":
                out.append({"name": row[1].strip(), "list": "OFAC SDN", "program": row[3].strip()})
    return out
