"""Модель пакета документов и реестр правил.

Поле документа можно передать как значение (`"amount": 45500`) или как объект
с происхождением (`"amount": {"v": 45500, "conf": 0.97, "src": {...}}`).
Правила читают поля только через Doc.get/Doc.v, поэтому оба вида равноправны.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

OK, WARN, BAD, FLAG, SKIP, ERROR = "ok", "warn", "bad", "flag", "skip", "error"
# flag — признак отмывания/санкций: в комплаенс, клиенту не сообщать.
RANK = {SKIP: -1, OK: 0, WARN: 1, BAD: 2, FLAG: 3, ERROR: 1}

# Классы из разбора: A — аккредитив (UCP 600), B — валютный контроль РУз,
# C — признаки отмывания через торговлю, D — санкции, X — самопроверка извлечения.
CLASSES = {
    "A": "Расхождения по аккредитиву (UCP 600 / ISBP 821)",
    "B": "Валютный контроль Узбекистана",
    "C": "Признаки отмывания через торговлю (FATF)",
    "D": "Санкции",
    "X": "Самопроверка документа и распознавания",
}


@dataclass
class Val:
    v: Any
    path: str
    conf: float = 1.0
    src: dict | None = None


class Doc:
    def __init__(self, d: dict):
        self.type: str = d["type"]
        self.id: str = d.get("id") or self.type
        self.fields: dict = d.get("fields", {})

    def get(self, name: str) -> Val | None:
        raw = self.fields.get(name)
        if raw is None:
            return None
        if isinstance(raw, dict) and "v" in raw:
            if raw["v"] is None:
                return None
            return Val(raw["v"], f"{self.id}.{name}", float(raw.get("conf", 1.0)), raw.get("src"))
        return Val(raw, f"{self.id}.{name}")

    def v(self, name: str, default: Any = None) -> Any:
        x = self.get(name)
        return default if x is None else x.v


class Package:
    def __init__(self, d: dict):
        self.raw = d
        self.id: str = d.get("package_id", "?")
        self.docs = [Doc(x) for x in d.get("docs", [])]
        self.presented: str | None = d.get("presented")
        self.check_date: str | None = d.get("check_date") or self.presented
        self.ledger: list[dict] = d.get("ledger", [])

    def all(self, *types: str) -> list[Doc]:
        return [x for x in self.docs if x.type in types]

    def one(self, *types: str) -> Doc | None:
        found = self.all(*types)
        return found[0] if found else None


TRANSPORT_TYPES = ("rail_waybill", "road_cmr", "bill_of_lading", "air_waybill")


@dataclass
class Result:
    status: str
    msg: str = ""
    src: list[Val] = field(default_factory=list)
    docs: list[str] | None = None  # переопределяет пару документов правила
    extra: dict | None = None  # данные для интерфейса (шкала цены и т.п.)


@dataclass
class Rule:
    id: str
    title: str
    ref: str
    engine: str  # rule | stat | ai
    cls: str
    docs: tuple[str, ...]
    fn: Callable[..., Result | list[Result] | None]


RULES: list[Rule] = []


def rule(id: str, title: str, ref: str, cls: str, docs: Iterable[str], engine: str = "rule"):
    def deco(fn):
        RULES.append(Rule(id, title, ref, engine, cls, tuple(docs), fn))
        return fn
    return deco


def _src(vals) -> list[Val]:
    return [v for v in vals if isinstance(v, Val)]


def ok(msg: str = "", *src) -> Result:
    return Result(OK, msg, _src(src))


def warn(msg: str, *src) -> Result:
    return Result(WARN, msg, _src(src))


def bad(msg: str, *src) -> Result:
    return Result(BAD, msg, _src(src))


def flag(msg: str, *src) -> Result:
    return Result(FLAG, msg, _src(src))


def skip(msg: str) -> Result:
    return Result(SKIP, msg)
