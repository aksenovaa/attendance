"""Tombstone-ledger: delete/undo/last_tombstone (кросс-процессно)."""

from attendance import corrections_ops as ops
from attendance.intake import Correction, add_one
from attendance.store.db import connect


def test_delete_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "LEDGER", tmp_path / "led.jsonl")
    con = connect(tmp_path / "t.sqlite")
    cid = add_one(
        con,
        "2026-10",
        Correction(1, 1, "set", "08:00", "20:00", None, "ui:t", "high", ""),
    )
    assert ops.delete_correction(con, cid) is not None
    assert ops.last_tombstone()["kind"] == "correction"
    nid = ops.undo_correction(con)
    assert nid and nid != cid
    assert ops.last_tombstone() is None
