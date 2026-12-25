"""C-bundle: html с полем заметок + meta-sidecar (tools не пакет — грузим по пути)."""

import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "review_bundle", Path(__file__).resolve().parents[1] / "tools" / "review_bundle.py"
)
assert _SPEC is not None and _SPEC.loader is not None
_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_mod)


def test_bundle(tmp_path):
    csv = tmp_path / "2026-12.Выписка_Тест.csv"
    csv.write_text(
        "Сотрудник;Дата;Отработано\nТест;01.12.2026;12:00\n", encoding="utf-8-sig"
    )
    h, m = _mod.build_bundle(csv)
    assert h.exists() and m.exists()
    assert "Заметки сотрудника" in h.read_text(encoding="utf-8")
    assert json.loads(m.read_text(encoding="utf-8"))["rows"] == 1
    assert h.name == "2026-12.Выписка_Тест.bundle.html"
    assert m.name == "2026-12.Выписка_Тест.meta.json"
