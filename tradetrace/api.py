"""HTTP API для сайта.

    uv run uvicorn tradetrace.api:app --reload --port 8000

GET  /api/scenarios            список демо-сценариев
GET  /api/scenarios/{id}       пакет + результат проверки + текст MT700
POST /api/check                JSON пакета → результат
POST /api/parse/mt700          текст MT700 → документ lc
POST /api/check/files          PDF документов + mt700.txt (+ ledger.json) → пакет + результат
GET  /api/scenarios/{id}/doc/{doc_id}.pdf | .png   документ сценария (png — для подсветки поля по bbox)
GET  /api/rules                правила с нормами
GET  /api/metric?n=300&seed=42 метрика на синтетике
"""
from __future__ import annotations

from pathlib import Path

import json

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .core import CLASSES, RULES
from .demo import SCENARIOS, demo_reference
from .engine import check
from .extract import parse_mt700, render_mt700
from .pdf_extract import package_from_files
from .pdfgen import render as render_pdf
from . import metric as _metric

app = FastAPI(title="IZ Trade Trace", version="0.1")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
REF = demo_reference()
ROOT = Path(__file__).resolve().parent.parent


@app.get("/api/health")
def health():
    return {"ok": True, "rules": len(RULES)}


@app.get("/api/scenarios")
def scenarios():
    return [{"id": i, "name": n, "sub": s} for i, n, s, _ in SCENARIOS]


@app.get("/api/scenarios/{sid}")
def scenario(sid: str):
    for i, n, s, make in SCENARIOS:
        if i == sid:
            pkg, _ = make()
            lc = next(d for d in pkg["docs"] if d["type"] == "lc")
            return {"id": i, "name": n, "package": pkg, "result": check(pkg, REF), "mt700": render_mt700(lc["fields"])}
    raise HTTPException(404, f"Нет сценария {sid}")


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
    return {"package": pkg, "result": check(pkg, REF)}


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
    import io
    import pypdfium2
    pdf = pypdfium2.PdfDocument(render_pdf(_scenario_doc(sid, doc_id)))
    buf = io.BytesIO()
    pdf[0].render(scale=min(max(scale, 0.5), 3)).to_pil().save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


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
