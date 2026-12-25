"""Soft-delete отпусков: tombstone + undo поверх CLI-обёрток (моки, без реального CLI)."""

from attendance import corrections_ops as ops
from attendance.store.db import connect
from attendance.ui import soft_delete as sd
from attendance.ui import write_via_cli as w
from attendance.vacations import add as vac_add_raw


def test_remove_vacation_tombstone_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "LEDGER", tmp_path / "led.jsonl")
    calls = {}
    monkeypatch.setattr(w, "vac_del", lambda con, vid: calls.setdefault("del", vid))
    monkeypatch.setattr(
        w,
        "vac_add",
        lambda con, eid, s, e, r, src: calls.setdefault("add", (eid, s, e)) or 77,
    )
    con = connect(tmp_path / "t.sqlite")
    vid = vac_add_raw(con, 1, "2026-10-01", "2026-10-05", "тест", "ui:t")
    assert sd.remove_vacation(con, vid) == vid
    assert calls["del"] == vid
    assert sd.last_tombstone()["kind"] == "vacation"
    assert "отпуск восстановлен id=77" in sd.undo_last(con)
    assert sd.last_tombstone() is None
