"""freeze_golden: dry-run не пишет; confirm замораживает оба набора."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "freeze_golden.py"


def _setup(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "data/raw/2030-01").mkdir(parents=True)
    (tmp_path / "out/2030-01.Полный табель.csv").write_text("x", encoding="utf-8")
    (tmp_path / "data/raw/2030-01/api_inouts.json").write_text("[]", encoding="utf-8")


def test_dry_run(tmp_path: Path) -> None:
    _setup(tmp_path)
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--month", "2030-01"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0
    assert not (tmp_path / "data/golden").exists()


def test_confirm(tmp_path: Path) -> None:
    _setup(tmp_path)
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--month", "2030-01", "--confirm"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0
    assert (tmp_path / "data/golden/01.2030.Полный табель.csv").exists()
    assert (tmp_path / "data/golden/raw-2030-01/api_inouts.json").exists()
