"""API для сайта: сценарии через PDF, картинки документов, режим фальсификатора."""
import pytest
from fastapi.testclient import TestClient

from tradetrace.api import app


@pytest.fixture(scope="module")
def c():
    return TestClient(app)


@pytest.mark.parametrize("sid", ["clean", "late", "tbml", "swap", "dup", "sanctions", "advance", "lowconf", "tolerant"])
def test_scenario_same_verdict_json_and_pdf(c, sid):
    a = c.get(f"/api/scenarios/{sid}").json()["result"]
    b = c.get(f"/api/scenarios/{sid}?via=pdf").json()
    assert a["verdict"] == b["result"]["verdict"]
    assert c.get(f"/api/files/{b['files_key']}/invoice.png").headers["content-type"] == "image/png"


def test_lowconf_field_has_real_bbox(c):
    r = c.get("/api/scenarios/lowconf?via=pdf").json()["result"]
    src = next(s for f in r["findings"] if f["rule"] == "X02" for s in f["src"] if s["path"] == "invoice.total")
    assert src["conf"] < 0.8 and src["loc"]["file"] == "invoice.pdf" and len(src["loc"]["bbox"]) == 4


def test_random_package_answer_key(c):
    x = c.get("/api/random?mut=late_ship&seed=3").json()
    assert x["mut"]["kind"] == "error" and "R07" in x["key"]["caught"] and not x["key"]["missed"]
    y = c.get("/api/random?mut=b_transship&seed=3").json()
    assert y["result"]["verdict"] == "pay" and not y["key"]["extra"]
    assert c.get("/api/random?mut=nope").status_code == 404


def test_unknown_file_key_is_404(c):
    assert c.get("/api/files/nokey/invoice.png").status_code == 404
