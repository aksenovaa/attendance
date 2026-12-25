"""Soft-delete: remove_correction через write_via_cli + tombstone в ops."""

from attendance import corrections_ops as ops
from attendance.intake import Correction, add_one
from attendance.store.db import connect
from attendance.ui import soft_delete as sd
from attendance.ui import write_via_cli as w


def _fake_remove(calls):
    def fake(con, cid):
        calls["cli"] = cid
        ops.append({"action": "delete", "kind": "correction", "row": {"id": cid}})
        return cid

    return fake


def test_remove_correction_uses_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "LEDGER", tmp_path / "led.jsonl")
    calls = {}
    monkeypatch.setattr(w, "remove_correction", _fake_remove(calls))
    con = connect(tmp_path / "t.sqlite")
    cid = add_one(
        con,
        "2026-10",
        Correction(1, 1, "set", "08:00", "20:00", None, "ui:t", "high", ""),
    )
    assert sd.remove_correction(con, cid) == cid
    assert calls["cli"] == cid
    assert ops.last_tombstone()["kind"] == "correction"


def test_undo_last_no_tombstone(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "LEDGER", tmp_path / "led.jsonl")
    con = connect(tmp_path / "t.sqlite")
    assert sd.undo_last(con) == "нет tombstone"
