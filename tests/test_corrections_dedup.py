"""dedup: dry-run ничего не удаляет; confirm оставляет MAX(id) и пишет tombstone."""

from attendance import corrections_ops as ops
from attendance.intake import Correction, add_one
from attendance.store.db import connect


def test_dedup(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "LEDGER", tmp_path / "led.jsonl")
    con = connect(tmp_path / "t.sqlite")
    for _ in range(3):
        add_one(
            con,
            "2026-12",
            Correction(
                990002,
                1,
                "set",
                "08:00",
                "20:00",
                None,
                "synth_paper:990002",
                "high",
                "",
            ),
        )
    add_one(
        con,
        "2026-12",
        Correction(
            990001, 1, "set", "08:00", "20:00", None, "synth_paper:990001", "high", ""
        ),
    )
    groups = ops.find_duplicates(con, "2026-12")
    assert len(groups) == 1 and groups[0]["n"] == 3
    assert ops.dedup(con, "2026-12") == 0
    assert con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 4
    assert ops.dedup(con, "2026-12", confirm=True) == 2
    assert con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 2
    assert ops.find_duplicates(con, "2026-12") == []
    assert (tmp_path / "led.jsonl").read_text(encoding="utf-8").count('"dedup"') == 2
