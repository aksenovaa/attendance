"""save с двумя source в одном файле: повторное применение не плодит дублей."""

from pathlib import Path

from attendance.intake import Correction, save
from attendance.store.db import connect


def test_save_replaces_each_source(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    items = [
        Correction(
            990001, 1, "set", "08:00", "20:00", None, "synth_paper:990001", "high", ""
        ),
        Correction(
            990002, 1, "set", "08:00", "20:00", None, "synth_paper:990002", "high", ""
        ),
    ]
    for _ in range(3):
        save(con, "2026-12", items, items[0].source)
    counts = {
        r["source"]: r["n"]
        for r in con.execute(
            "SELECT source, COUNT(*) n FROM corrections WHERE month='2026-12' GROUP BY source"
        )
    }
    assert counts == {"synth_paper:990001": 1, "synth_paper:990002": 1}
