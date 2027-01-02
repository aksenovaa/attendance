"""Фильтры report: сотрудники, диапазон дат, пресеты, пустой выбор."""

from datetime import date
from unittest.mock import MagicMock

import pytest

from attendance.report.filters import (
    apply_report_filters,
    resolve_date_range,
    resolve_employees,
)


class Row:
    def __init__(self, employee_id, day):
        self.employee_id = employee_id
        self.day = day


def test_resolve_preset_current():
    frm, to = resolve_date_range("2026-12", "current", None, None)
    assert frm == date(2026, 12, 1)
    assert to <= date(2026, 12, 31)


def test_resolve_preset_last():
    frm, to = resolve_date_range("2026-12", "last", None, None)
    assert frm == date(2026, 11, 1)
    assert to == date(2026, 11, 30)


def test_resolve_preset_7d(monkeypatch):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from attendance.report import filters

    fixed = date(2026, 12, 25)

    class _D(date):
        @classmethod
        def today(cls):
            return fixed

    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 12, 0, tzinfo=tz or ZoneInfo("Europe/Moscow"))

    monkeypatch.setattr(filters, "datetime", _DT)
    frm, to = filters.resolve_date_range("2026-12", "7d", None, None)
    assert (to - frm).days == 6
    assert to == fixed


def test_resolve_custom():
    frm, to = resolve_date_range("2026-12", "custom", "2026-12-15", "2026-12-24")
    assert frm == date(2026, 12, 15) and to == date(2026, 12, 24)


def test_resolve_employees_partial_match():
    con = MagicMock()
    con.execute.return_value.fetchall.return_value = []
    names = {1: "Иванов Иван", 2: "Петров Пётр", 3: "Сидоров Сидор"}
    selected, dropped = resolve_employees(con, names, "иванов, сидор", None)
    assert selected == {1, 3}
    assert dropped == 1


def test_resolve_employees_by_id():
    con = MagicMock()
    con.execute.return_value.fetchall.return_value = []
    names = {1: "Иванов Иван", 2: "Петров Пётр"}
    selected, _ = resolve_employees(con, names, "1", None)
    assert selected == {1}


def test_apply_filters_empty_raises():
    con = MagicMock()
    con.execute.return_value.fetchall.return_value = []
    rows = [Row(1, 1)]
    names = {1: "Иванов Иван"}
    with pytest.raises(SystemExit):
        apply_report_filters(
            con, rows, names, "2026-12", "несуществующий", None, None, None, None
        )


def test_apply_filters_name_stem_extract():
    con = MagicMock()
    con.execute.return_value.fetchall.return_value = []
    rows = [Row(1, 15), Row(1, 16), Row(2, 15)]
    names = {1: "Иванов Иван", 2: "Петров Пётр"}
    _, _, meta = apply_report_filters(
        con, rows, names, "2026-12", "иванов", "2026-12-15", "2026-12-24", None, None
    )
    assert "Выписка" in meta["name_stem"]
    assert "15-24" in meta["name_stem"]
    assert meta["employees_count"] == 1


def test_apply_filters_full_month_stem():
    con = MagicMock()
    con.execute.return_value.fetchall.return_value = []
    rows = [Row(1, 1)]
    names = {1: "Иванов Иван"}
    _, _, meta = apply_report_filters(
        con, rows, names, "2026-12", None, None, None, None, None
    )
    assert meta["name_stem"] == "Полный табель"


def test_prev_month():
    from attendance.report.filters import prev_month

    assert prev_month("2026-12") == "2026-11"
    assert prev_month("2026-01") == "2025-12"


def test_preset_7d_clamped_to_month_boundary():
    """Пресет 7d обрезается границами месяца; тест не зависит от текущей даты."""
    from datetime import date

    frm, to = resolve_date_range("2026-12", "7d", None, None)
    assert frm >= date(2026, 12, 1)
    assert to <= date(2026, 12, 31)
    assert frm <= to
