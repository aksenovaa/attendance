"""Гейт: не-api вставка допустима только для дня из манифеста; d-1 — лишь для ночного out."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from attendance.writeback import api

TZ = ZoneInfo("Europe/Moscow")


def _ins(eid, day, source, code=0):
    return SimpleNamespace(
        employee_id=eid,
        code=code,
        source=source,
        event_time=datetime(2026, 12, day, 8, 0, tzinfo=TZ),
    )


def test_gate_blocks_uncovered_day(monkeypatch):
    monkeypatch.setattr(api, "_verified_days", lambda m: {("Тест", 5)})
    monkeypatch.setattr(api, "_names", lambda: {1: "Тест"})
    assert api._insert_allowed(_ins(1, 5, "scan"), "2026-12", []) is True
    assert api._insert_allowed(_ins(1, 7, "scan"), "2026-12", []) is False
    assert api._insert_allowed(_ins(1, 6, "scan", code=1), "2026-12", []) is True
    assert api._insert_allowed(_ins(1, 6, "scan", code=0), "2026-12", []) is False
    assert api._insert_allowed(_ins(1, 7, "api"), "2026-12", []) is True


def test_gate_fallback_without_days(monkeypatch):
    monkeypatch.setattr(api, "_verified_days", lambda m: set())
    assert (
        api._insert_allowed(_ins(1, 7, "paper_adj"), "2026-11", ["paper_adj"]) is True
    )
    assert api._insert_allowed(_ins(1, 7, "paper_adj"), "2026-11", []) is False
    assert api._insert_allowed(_ins(1, 7, "scan"), "2026-11", []) is True
