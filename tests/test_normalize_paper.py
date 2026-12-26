"""normalize_paper: разнопись і->и, прочерки вон, вне-ростер вон."""

import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "normalize_paper",
    Path(__file__).resolve().parents[1] / "tools" / "normalize_paper.py",
)
assert _SPEC and _SPEC.loader
_np = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_np)


def test_norm_name():
    assert _np.norm_name("Аринаркіна О.") == "Аринаркина О."


def test_main_filters(tmp_path):
    src = tmp_path / "p.json"
    src.write_text(
        json.dumps(
            {
                "cells": [
                    {"employee_raw": "Аринаркіна О.", "day": 1, "hours": "12"},
                    {"employee_raw": "Аринаркіна О.", "day": 5, "hours": "-"},
                    {"employee_raw": "Анна", "day": 1, "hours": "8"},
                ]
            }
        ),
        encoding="utf-8",
    )
    roster = tmp_path / "r.json"
    roster.write_text(
        json.dumps(
            {"cells": [{"employee_raw": "Аринаркина О.", "day": 1, "hours": "12"}]}
        ),
        encoding="utf-8",
    )
    out = tmp_path / "o.json"
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "tools" / "normalize_paper.py"),
            "--in",
            str(src),
            "--out",
            str(out),
            "--roster",
            str(roster),
        ],
        check=True,
    )
    d = json.loads(out.read_text(encoding="utf-8"))
    assert len(d["cells"]) == 1
    assert d["cells"][0]["employee_raw"] == "Аринаркина О."
