"""Манифест: уникальные дни всех генерирующих правок (не только paper_adj/synth)."""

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


def test_manifest_covers_surfaced_scan_and_decision(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    rows = [
        (1, 3, "set", "08:00", "20:00", "paper_adj"),
        (2, 5, "set", "08:00", "20:00", "synth_paper:990001"),
        (3, 7, "recon_logout", None, "18:00", "scan"),
        (4, 9, "set", "07:00", "23:30", "decision:Андрей_28.12.2026"),
        (5, 11, "keep", None, None, "decision:x_keep"),
        (6, 13, "dayoff", None, None, "decision:y"),
        (7, 15, "set", "08:00", "20:00", "api"),
    ]
    for eid, day, action, cin, cout, src in rows:
        add_one(
            con,
            "2026-12",
            Correction(eid, day, action, cin, cout, None, src, "high", ""),
        )
    lines = _vp.generated_days_from_corrections(con, "2026-12")
    assert len(lines) == 4
    assert any(line.endswith("scan") for line in lines)
    assert any("decision:Андрей_28.12.2026" in line for line in lines)
    assert not any(
        "keep" in line or "dayoff" in line or line.endswith("api") for line in lines
    )


def test_manifest_counts_unique_days(tmp_path):
    con = connect(Path(tmp_path) / "u.sqlite")
    add_one(
        con,
        "2026-12",
        Correction(1, 3, "set", "08:00", "20:00", None, "paper_adj", "high", ""),
    )
    add_one(
        con,
        "2026-12",
        Correction(1, 3, "set", "08:00", "20:00", None, "scan", "high", ""),
    )
    assert len(_vp.generated_days_from_corrections(con, "2026-12")) == 1
