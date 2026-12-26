"""Локальное распознавание сканов через Ollama (вариант A). Черновик: confidence cap medium."""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.request
from pathlib import Path

HOST = os.environ.get(
    "OLLAMA_HOST", "http://127.0.0.1:11434"
)  # WSL mirrored -> localhost Windows
MODEL = os.environ.get("OLLAMA_MODEL", "qwen4:35b-a3b-q4_K_M")
TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "600"))

_PAPER = (
    '{"version":1,"month":"YYYY-MM","source":{"kind":"paper","id":"<file>"},'
    '"cells":[{"employee_raw":"...","day":1,"hours":"12","confidence":"high|medium|low"}],'
    '"notes":[],"low_confidence":[]}'
)
_SCAN = (
    '{"version":1,"month":"YYYY-MM","source":{"kind":"scan","id":"<file>"},'
    '"entries":[{"employee_raw":"...","day":1,"cin":null,"cout":null,"hours":null,'
    '"dayoff":false,"vacation":false,"confidence":"...","note":""}],"low_confidence":[]}'
)


def _prompt(kind: str, month: str, fname: str) -> str:
    schema = _PAPER if kind == "paper" else _SCAN
    return (
        f"Ты оцифровываешь скан табеля за {month} ({fname}). Верни ТОЛЬКО JSON без пояснений "
        f"по схеме: {schema}. Не считай отработанное и итоги; не выдумывай — не читается → low "
        "+ candidates; имя как на листе; одна ячейка = одна запись."
    )


def recognize(image: Path, kind: str, month: str) -> dict:
    b64 = base64.b64encode(image.read_bytes()).decode()
    body = json.dumps(
        {
            "model": MODEL,
            "stream": True,
            "options": {"temperature": 0, "num_ctx": 32768},
            "messages": [
                {
                    "role": "user",
                    "content": _prompt(kind, month, image.name),
                    "images": [b64],
                }
            ],
        }
    ).encode()
    req = urllib.request.Request(
        HOST.rstrip("/") + "/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        parts: list[str] = []
        for raw in r:
            raw = raw.strip()
            if not raw:
                continue
            obj = json.loads(raw)
            parts.append(obj.get("message", {}).get("content", ""))
            if obj.get("done"):
                break
    content = "".join(parts)
    content = re.sub(
        r"^```(?:json)?|```$", "", content.strip(), flags=re.MULTILINE
    ).strip()
    try:
        d = json.loads(content)
    except json.JSONDecodeError as e:
        raise SystemExit(
            f"local_ocr: JSON обрезан/битый ({e}); увеличьте num_ctx или используйте чат"
        ) from e
    items = d.get("cells") if kind == "paper" else d.get("entries")
    if not isinstance(items, list):
        raise SystemExit("local_ocr: нет cells/entries в ответе модели")
    for it in items:
        if it.get("confidence") == "high":
            it["confidence"] = "medium"  # локальное распознавание не auto-high
        if it.get("confidence") not in ("high", "medium", "low"):
            it["confidence"] = "low"
    d["source"] = {"kind": "local_ocr", "id": image.name, "model": MODEL}
    d["month"] = month
    return d
