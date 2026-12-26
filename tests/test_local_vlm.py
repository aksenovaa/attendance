"""local_vlm: схема, cap confidence high->medium, source local_ocr; битый ответ -> ошибка."""

import io
import json

import pytest

from attendance.ocr import local_vlm as lv


def _mock(monkeypatch, content: str):
    payload = json.dumps({"message": {"content": content}}).encode()
    monkeypatch.setattr(
        lv.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(payload)
    )


def test_cap_and_source(tmp_path, monkeypatch):
    img = tmp_path / "s.jpg"
    img.write_bytes(b"x")
    canned = {
        "cells": [
            {"employee_raw": "Тест", "day": 1, "hours": "12", "confidence": "high"}
        ]
    }
    _mock(monkeypatch, json.dumps(canned))
    d = lv.recognize(img, "paper", "2026-12")
    assert d["cells"][0]["confidence"] == "medium"
    assert d["source"]["kind"] == "local_ocr"
    assert d["month"] == "2026-12"


def test_no_cells_raises(tmp_path, monkeypatch):
    img = tmp_path / "s.jpg"
    img.write_bytes(b"x")
    _mock(monkeypatch, json.dumps({"foo": 1}))
    with pytest.raises(SystemExit):
        lv.recognize(img, "paper", "2026-12")
