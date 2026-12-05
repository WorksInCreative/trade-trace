"""Необязательный локальный ИИ (Ollama). Только поясняет, статус находки не меняет.

Включение: TT_LLM_MODEL=qwen2.5:7b-instruct (или другая модель из `ollama list`).
Без переменной — модуль ничего не делает, проверка остаётся полностью детерминированной.
"""
from __future__ import annotations

import json
import os
import urllib.request

URL = os.environ.get("TT_OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
MODEL = os.environ.get("TT_LLM_MODEL")

PROMPT = """Ты помогаешь специалисту банка проверять аккредитив по UCP 600 ст. 18(c).
Описание товара в аккредитиве (:45A:): {lc}
Описание товара в инвойсе: {inv}
Описывают ли они один и тот же товар (с учётом перевода и сокращений)? Ответь JSON:
{{"same_goods": true|false, "reason": "одно предложение по-русски"}}"""


def enabled() -> bool:
    return bool(MODEL)


def compare_goods(lc_text: str, inv_text: str, timeout: float = 60) -> dict | None:
    if not MODEL:
        return None
    body = json.dumps({"model": MODEL, "prompt": PROMPT.format(lc=lc_text, inv=inv_text), "format": "json",
                       "stream": False, "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(json.loads(r.read())["response"])
        return {"same_goods": bool(out.get("same_goods")), "reason": str(out.get("reason", ""))[:300],
                "model": MODEL}
    except Exception as e:  # ИИ недоступен — проверка продолжается без него
        return {"error": f"{type(e).__name__}: {e}"}
