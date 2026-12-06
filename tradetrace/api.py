"""HTTP API для сайта.

    uv run uvicorn tradetrace.api:app --reload --port 8000

GET  /api/scenarios            список демо-сценариев
GET  /api/scenarios/{id}       пакет + результат проверки + текст MT700
                               ?via=pdf — документы проходят путь PDF → извлечение, у полей появляются bbox
POST /api/check                JSON пакета → результат
POST /api/parse/mt700          текст MT700 → документ lc
POST /api/check/files          PDF документов + mt700.txt (+ ledger.json) → пакет + результат
GET  /api/scenarios/{id}/doc/{doc_id}.pdf | .png   документ сценария (png — для подсветки поля по bbox)
GET  /api/files/{files_key}/{doc_id}.pdf | .png    документ последней проверки (files_key — в ответе)
GET  /api/mutations            типы ошибок генератора
GET  /api/random?mut=id&seed=1 случайный пакет с этой ошибкой + ключ ответа (что должно сработать)
GET  /api/rules                правила с нормами
GET  /api/metric?n=300&seed=42 метрика на синтетике
"""
from __future__ import annotations

import json
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .core import CLASSES, RULES
from .demo import SCENARIOS, demo_reference
from .engine import check
from .extract import parse_mt700, render_mt700
from .generator import MUT, MUTATIONS, Generator
from .pdf_extract import extract_pdf, package_from_files
from .pdfgen import render as render_pdf, render_package
from .reference import Reference
from . import metric as _metric

app = FastAPI(title="IZ Trade Trace", version="0.2")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
REF = demo_reference()
ROOT = Path(__file__).resolve().parent.parent


@app.get("/api/health")
def health():
    return {"ok": True, "rules": len(RULES)}


@app.get("/api/scenarios")
def scenarios():
    return [{"id": i, "name": n, "sub": s} for i, n, s, _ in SCENARIOS]


def _via_pdf(pkg: dict) -> tuple[dict, dict[str, bytes]]:
    """Пакет → PDF → извлечение. Уверенность, заданная в сценарии (имитация плохого OCR), переносится на
    извлечённое поле: место на странице настоящее, а conf — из сценария."""
    files = render_package(pkg)
    orig = {d["id"]: d for d in pkg["docs"]}
    docs = [d for d in pkg["docs"] if d["type"] == "lc"] + [extract_pdf(b, n) for n, b in files.items()]
    for d in docs:
        for k, v in (orig.get(d["id"]) or {}).get("fields", {}).items():
            got = d["fields"].get(k)
            if isinstance(v, dict) and "conf" in v and isinstance(got, dict):
                d["fields"][k] = {**got, "v": v["v"], "conf": v["conf"]}
    return {**pkg, "docs": docs}, files


# PDF последних проверенных пакетов: сайт показывает страницу и рисует рамку поля по bbox.
FILES: OrderedDict[str, dict[str, bytes]] = OrderedDict()


def _keep(files: dict[str, bytes], key: str | None = None) -> str:
    key = key or uuid.uuid4().hex[:12]
    FILES[key] = {Path(n).stem: b for n, b in files.items()}
    FILES.move_to_end(key)
    while len(FILES) > 64:
        FILES.popitem(last=False)
    return key


def _answer(pkg: dict, ref, key: str | None, **extra) -> dict:
    lc = next((d for d in pkg["docs"] if d["type"] == "lc"), None)
    return {**extra, "files_key": key, "package": pkg, "result": check(pkg, ref),
            "mt700": render_mt700(lc["fields"]) if lc else None}


@app.get("/api/scenarios/{sid}")
def scenario(sid: str, via: str = "json"):
    for i, n, s, make in SCENARIOS:
        if i == sid:
            pkg, _ = make()
            key = None
            if via == "pdf":
                pkg, files = _via_pdf(pkg)
                key = _keep(files, f"s-{sid}")
            return _answer(pkg, REF, key, id=i, name=n)
    raise HTTPException(404, f"Нет сценария {sid}")


@app.get("/api/mutations")
def mutations():
    """Типы ошибок и допустимых отличий генератора — для «режима фальсификатора»."""
    return [{"id": m.id, "kind": m.kind, "group": m.group, "title": m.title} for m in MUTATIONS]


@app.get("/api/random")
def random_package(mut: str, seed: int = 1):
    """Пакет со случайными данными и одной внедрённой ошибкой (или допустимым отличием) + ключ ответа.

    Проверка идёт по пути PDF → извлечение, как с настоящими документами. expect — какие правила
    обязаны сработать, maybe — могут; для допустимого отличия expect пуст и пакет должен пройти.
    """
    if mut not in MUT:
        raise HTTPException(404, f"Нет типа ошибки {mut}")
    ref = Reference.load()  # свой справочник: архив генератора не смешивается с демо
    pkg, expect, maybe = Generator(seed, ref).make_valid(f"RND-{seed}", [mut])
    pkg, files = _via_pdf(pkg)
    out = _answer(pkg, ref, _keep(files), mut={"id": mut, "kind": MUT[mut].kind, "title": MUT[mut].title})
    fired = {f["rule"] for f in out["result"]["findings"] if f["status"] in ("warn", "bad", "flag", "error")}
    out["key"] = {"expect": sorted(expect), "maybe": sorted(maybe), "fired": sorted(fired),
                  "caught": sorted(expect & fired), "missed": sorted(expect - fired),
                  "extra": sorted(fired - expect - maybe)}
    return out


@app.post("/api/check")
def check_package(pkg: dict = Body(...)):
    if not isinstance(pkg.get("docs"), list):
        raise HTTPException(422, "Ожидается {package_id, presented, docs: [{type, fields}], ledger?}")
    return check(pkg, REF)


@app.post("/api/check/files")
async def check_files(files: list[UploadFile] = File(...), presented: str = Form(None), ledger: str = Form(None)):
    """PDF с текстовым слоем + MT700 в .txt. Сканы без текста отклоняются с понятной ошибкой."""
    pdfs, mt700 = {}, None
    for f in files:
        data = await f.read()
        if f.filename.lower().endswith(".pdf"):
            pdfs[f.filename] = data
        else:
            mt700 = data.decode("utf-8", errors="replace")
    try:
        pkg = package_from_files(pdfs, mt700, presented=presented, ledger=json.loads(ledger) if ledger else [])
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _answer(pkg, REF, _keep(pdfs))


def _page_png(pdf_bytes: bytes, scale: float) -> Response:
    import io
    import pypdfium2
    pdf = pypdfium2.PdfDocument(pdf_bytes)
    buf = io.BytesIO()
    pdf[0].render(scale=min(max(scale, 0.5), 3)).to_pil().save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


def _file(key: str, doc_id: str) -> bytes:
    b = FILES.get(key, {}).get(doc_id)
    if b is None:
        raise HTTPException(404, f"Нет документа {doc_id} (пакет {key} мог устареть — проверьте его ещё раз)")
    return b


@app.get("/api/files/{key}/{doc_id}.pdf")
def file_pdf(key: str, doc_id: str):
    return Response(_file(key, doc_id), media_type="application/pdf")


@app.get("/api/files/{key}/{doc_id}.png")
def file_png(key: str, doc_id: str, scale: float = 1.5):
    """Страница документа последней проверки. Рамка поля: bbox / page_size в процентах."""
    return _page_png(_file(key, doc_id), scale)


def _scenario_doc(sid: str, doc_id: str) -> dict:
    for i, _, _, make in SCENARIOS:
        if i == sid:
            pkg, _ = make()
            for d in pkg["docs"]:
                if d["id"] == doc_id and d["type"] != "lc":
                    return d
    raise HTTPException(404, f"Нет документа {doc_id} в сценарии {sid}")


@app.get("/api/scenarios/{sid}/doc/{doc_id}.pdf")
def scenario_pdf(sid: str, doc_id: str):
    return Response(render_pdf(_scenario_doc(sid, doc_id)), media_type="application/pdf")


@app.get("/api/scenarios/{sid}/doc/{doc_id}.png")
def scenario_png(sid: str, doc_id: str, scale: float = 1.5):
    """Картинка страницы. bbox из src умножить на scale — получится место поля на картинке."""
    return _page_png(render_pdf(_scenario_doc(sid, doc_id)), scale)


@app.post("/api/parse/mt700")
def parse(text: str = Body(..., media_type="text/plain")):
    return parse_mt700(text)


@app.get("/api/rules")
def rules():
    return {"classes": CLASSES, "rules": [{"id": r.id, "title": r.title, "ref": r.ref, "engine": r.engine,
                                            "cls": r.cls, "docs": r.docs} for r in RULES]}


@app.get("/api/metric")
def metric(n: int = 300, seed: int = 42):
    r = _metric.run(min(n, 2000), seed)
    return {"text": _metric.report(r), "pkg_clean": r["pkg_clean"], "pkg_err": r["pkg_err"],
            "per_rule": r["per_rule"], "per_mut": r["per_mut"]}


@app.get("/")
def index():
    web = ROOT / "web" / "index.html"
    return FileResponse(web if web.exists() else ROOT / "maket.html")


if (ROOT / "web").exists():
    app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
