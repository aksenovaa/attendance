"""Soft-delete: tombstone в ledger, удаление, undo восстанавливает."""

from attendance.intake import Correction, add_one
from attendance.store.db import connect
from attendance.ui import soft_delete as sd


def test_soft_delete_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "LEDGER", tmp_path / "led.jsonl")
    con = connect(tmp_path / "t.sqlite")
    cid = add_one(
        con,
        "2026-10",
        Correction(1, 1, "set", "08:00", "20:00", None, "ui:t", "high", ""),
    )
    assert sd.remove_correction(con, cid) == cid
    assert (
        con.execute("SELECT COUNT(*) FROM corrections WHERE id=?", (cid,)).fetchone()[0]
        == 0
    )
    assert sd.LAST and sd.LAST["kind"] == "correction"
    msg = sd.undo_last(con)
    assert "восстановлена" in msg
    assert (
        con.execute(
            "SELECT COUNT(*) FROM corrections WHERE month='2026-10'"
        ).fetchone()[0]
        == 1
    )
    assert (tmp_path / "led.jsonl").exists()
    assert sd.LAST is None
