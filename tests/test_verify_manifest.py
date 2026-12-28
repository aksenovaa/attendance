"""C: список генерируемых дней берётся из corrections, а не из пустого CSV сверки."""

import importlib.util
from pathlib import Path

from attendance.intake import Correction, add_one
from attendance.store.db import connect

_SPEC = importlib.util.spec_from_file_location(
    "verify_paper", Path(__file__).resolve().parents[1] / "tools" / "verify_paper.py"
)
assert _SPEC and _SPEC.loader
_vp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_vp)


def test_generated_days_from_corrections(tmp_path):
    con = connect(tmp_path / "t.sqlite")
    add_one(
        con,
        "2026-12",
        Correction(1, 3, "set", "08:00", "20:00", None, "paper_adj", "high", ""),
    )
    add_one(
        con,
        "2026-12",
        Correction(
            2, 5, "set", "08:00", "20:00", None, "synth_paper:990001", "high", ""
        ),
    )
    add_one(
        con,
        "2026-12",
        Correction(3, 7, "set", "08:00", "20:00", None, "scan", "high", ""),
    )
    lines = _vp.generated_days_from_corrections(con, "2026-12")
    assert len(lines) == 2
    assert any(line.endswith("paper_adj") for line in lines)
    assert not any(line.endswith("scan") for line in lines)
